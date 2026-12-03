#!/usr/bin/env python3
"""Apply AIR Android display and navigation fixes to the DEX patch carried by the bundle.

The shipped bundle patches the AIR runtime DEX with a bsdiff delta. This tool regenerates that
delta so the generated PS Touch APK enters fullscreen on Android builds that report a zero top
display frame, uses the display cutout's short edges, applies edge-to-edge and WindowInsetsController
immersive bars on API 30+, keeps HideSystemUI on WindowInsetsController for API 30+, neutralizes
clearFullScreen() so FLAG_FULLSCREEN is not stripped, keeps the canvas aligned with touch input
when Android's navigation bar is visible, only registers window panning from
``onApplyWindowInsets`` when an IME is actually visible, and lets the 1.7.7 canvas follow device
rotation.

PS Touch 1.7.7 locks Android to one fixed orientation at startup, both through its ANE bridge
(``FnSetRequestedOrientation``, called via ``TTNEUtils.requestedOrientation``) and, when the
extension is unavailable, through AIR's own ``OrientationManager`` (the ``aspectRatio`` metadata).
On a phone either path pins the app to a single landscape position, so rotating the device does
nothing. Both paths are rewritten to request ``SCREEN_ORIENTATION_SENSOR_LANDSCAPE``, which keeps
the landscape-only UI intact and lets Android rotate it between both landscape directions.
Because these are DEX changes, the SWF bytes and their AIR license stay valid.

Background: AIR's ``AIRWindowSurfaceView.surfaceChanged()`` treats every same-orientation height
shrink as a soft keyboard resize, and ``AndroidActivityWrapper$4.onApplyWindowInsets()`` registers
window panning using ``Math.max(ime.bottom, navBar.bottom)`` even when only the navigation bar is
present. Both paths are gated on the IME inset so navigation bar changes do not trigger keyboard
panning. Below API 30 the previous ``surfaceChanged()`` behaviour is kept.

The canonical copy of this transformation lives in the PS Touch Revived repository at
``experiments/ttpixel-arm64-test/patch-android-insets.py``; keep both in sync.

Requires baksmali/smali and bsdiff4:

    python3 tools/patch_bundle_dex.py bundle.at64 --source source.apk \
        --baksmali "$AIR_SDK/lib/android/lib/baksmali.jar" \
        --smali "$AIR_SDK/lib/android/lib/smali.jar"
"""

import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

import bsdiff4
from encrypt_bundle import decrypt_bytes, encrypt_bytes

SURFACE_VIEW = "com/adobe/air/AIRWindowSurfaceView.smali"
FULLSCREEN_RUNNABLE = "com/adobe/air/AIRWindowSurfaceView$4.smali"
AIR_RUNTIME_CHECK = "com/harman/services/AIRRuntimeCheck.smali"
ACTIVITY_WRAPPER = "com/adobe/air/AndroidActivityWrapper.smali"
ACTIVITY_WRAPPER_INSETS = "com/adobe/air/AndroidActivityWrapper$4.smali"
ORIENTATION_BRIDGE = "com/adobe/ttpixel/extension/utils/FnSetRequestedOrientation.smali"
ORIENTATION_MANAGER = "com/adobe/air/OrientationManager.smali"
SURFACE_CHANGED_MARKER = "->getRootWindowInsets()"
SCREEN_ORIENTATION_SENSOR_LANDSCAPE = 0x6
API_LEVEL = "34"
CUTOUT_MODES = ("shortEdges", "never")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve_jar(argument: pathlib.Path | None, env_var: str, rel_path: str) -> pathlib.Path:
    if argument and argument.is_file():
        return argument
    base = os.environ.get(env_var)
    if base:
        candidate = pathlib.Path(base) / rel_path
        if candidate.is_file():
            return candidate
    raise SystemExit(f"Could not locate {rel_path}. Pass it explicitly or set {env_var}.")


def patch_surface_changed_smali(smali_text: str) -> str:
    """Only treat a height shrink as a soft keyboard resize when the IME is visible."""
    if SURFACE_CHANGED_MARKER in smali_text:
        return smali_text

    method = re.search(
        r"\.method public surfaceChanged\(Landroid/view/SurfaceHolder;III\)V\n"
        r"    \.registers (\d+)\n"
        r"(.*?)"
        r"\.end method",
        smali_text,
        re.S,
    )
    if not method:
        raise SystemExit("surfaceChanged() not found in AIRWindowSurfaceView")

    registers = int(method.group(1))
    body = method.group(2)

    shrink = re.search(
        r"iget (?P<height>v\d+), p0, Lcom/adobe/air/AIRWindowSurfaceView;->mHt:I\s+"
        r"if-ge p4, (?P=height), :(?P<normal>\w+)\s+"
        r"if-nez p4, :(?P<zero>\w+)\s+"
        r"goto(?:/16)? :(\w+)\s+"
        r":(?P=zero)\s+"
        r"sub-int/2addr (?P=height), p4",
        body,
    )
    if not shrink:
        raise SystemExit("soft keyboard shrink branch not found in surfaceChanged()")

    pan_return = re.search(
        r"iput-boolean \w+, p0, "
        r"Lcom/adobe/air/AIRWindowSurfaceView;->mSurfaceChangedForSoftKeyboard:Z\s+return-void",
        body[shrink.end():],
    )
    if not pan_return:
        raise SystemExit("panning block not found in surfaceChanged()")

    first_local = registers - 5  # this + SurfaceHolder + three ints
    scratch, inset_type = f"v{first_local}", f"v{first_local + 1}"
    if first_local + 1 > 255:
        raise SystemExit("surfaceChanged() has no spare registers for the guard")

    guard = (
        f"\n    sget {scratch}, Landroid/os/Build$VERSION;->SDK_INT:I\n"
        f"\n    const/16 {inset_type}, 0x1e\n"
        f"\n    if-ge {scratch}, {inset_type}, :pscc_use_insets\n"
        f"\n    goto/16 :pscc_ime_present\n"
        f"\n    :pscc_use_insets\n"
        f"    invoke-virtual {{p0}}, Landroid/view/View;->getRootWindowInsets()Landroid/view/WindowInsets;\n"
        f"\n    move-result-object {scratch}\n"
        f"\n    if-eqz {scratch}, :pscc_ime_absent\n"
        f"\n    const/16 {inset_type}, 0x8\n"
        f"\n    invoke-virtual {{{scratch}, {inset_type}}}, Landroid/view/WindowInsets;->getInsets(I)Landroid/graphics/Insets;\n"
        f"\n    move-result-object {scratch}\n"
        f"\n    iget {scratch}, {scratch}, Landroid/graphics/Insets;->bottom:I\n"
        f"\n    if-gtz {scratch}, :pscc_ime_present\n"
        f"\n    goto/16 :pscc_ime_absent\n"
        f"\n    :pscc_ime_present"
    )
    bypass = f"\n    :pscc_ime_absent\n    goto/16 :{shrink.group('normal')}\n"

    matched = body[shrink.start():shrink.end()]
    label = "\n    :" + shrink.group("zero")
    label_end = matched.index(label) + len(label)
    head, tail = matched[:label_end], matched[label_end:]
    patched_body = body[:shrink.start()] + head + guard + tail + body[shrink.end():]

    pan_end = shrink.start() + len(head) + len(guard) + len(tail) + pan_return.end()
    patched_body = patched_body[:pan_end] + bypass + patched_body[pan_end:]

    patched = (
        ".method public surfaceChanged(Landroid/view/SurfaceHolder;III)V\n"
        f"    .registers {registers + 2}\n" + patched_body + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_fullscreen_smali(smali_text: str) -> str:
    """Always set FLAG_FULLSCREEN when AIR's fullscreen runnable executes."""
    method = re.search(r"(?ms)^\.method public run\(\)V\n.*?^\.end method$", smali_text)
    if not method:
        raise SystemExit("AIRWindowSurfaceView$4.run() not found")
    body = method.group()
    manufacturer_check = re.search(
        r"(?ms)^    sget-object v1, Landroid/os/Build;->MANUFACTURER:Ljava/lang/String;\n"
        r".*?^    :cond_56\n    const/16 v1, 0x400\n",
        body,
    )
    if not manufacturer_check:
        if "Landroid/view/Window;->setFlags(II)V" in body and "Landroid/os/Build;->MANUFACTURER" not in body:
            return smali_text
        raise SystemExit("AIR fullscreen manufacturer/status-bar guard not found")

    patched_body = body[:manufacturer_check.start()] + "    const/16 v1, 0x400\n" + body[manufacturer_check.end():]
    return smali_text[:method.start()] + patched_body + smali_text[method.end():]


def patch_cutout_mode_smali(smali_text: str, mode: str = "shortEdges") -> str:
    """Force one of AIR's supported cutout modes without changing its signed descriptor."""
    if mode not in CUTOUT_MODES:
        raise SystemExit(f"unknown cutout mode: {mode}")
    method = re.search(
        r"(?ms)^\.method public static displayCutoutMode\(\)Ljava/lang/String;\n.*?^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("AIRRuntimeCheck.displayCutoutMode() not found")
    body = method.group()
    original_getter = "m_displayCutoutMode" in body
    already_patched = any(f'const-string v0, "{known}"' in body for known in CUTOUT_MODES)
    if not original_getter and not already_patched:
        raise SystemExit("AIR display cutout mode getter has an unexpected implementation")
    patched_body = (
        ".method public static displayCutoutMode()Ljava/lang/String;\n"
        "    .registers 1\n\n"
        f'    const-string v0, "{mode}"\n\n'
        "    return-object v0\n"
        ".end method"
    )
    return smali_text[:method.start()] + patched_body + smali_text[method.end():]


def patch_window_insets_panning_smali(smali_text: str) -> str:
    """Only register window panning from onApplyWindowInsets when the IME inset is positive."""
    method = re.search(
        r"(?ms)^\.method public onApplyWindowInsets\(Landroid/view/View;Landroid/view/WindowInsets;\)Landroid/view/WindowInsets;\n"
        r"(.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("AndroidActivityWrapper$4.onApplyWindowInsets() not found")

    body = method.group(1)
    nav_type_call = "Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$3()I"
    math_max_call = "Ljava/lang/Math;->max(II)I"

    already_patched = re.search(
        r"(?ms)"
        r"    invoke-static \{\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\$2\(\)I\s+"
        r"move-result p1\s+"
        r"invoke-static \{p2, p1\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\(Landroid/view/WindowInsets;I\)Landroid/graphics/Insets;\s+"
        r"move-result-object p1\s+"
        r"invoke-static \{p1\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\$3\(Landroid/graphics/Insets;\)I\s+"
        r"move-result p1\s+"
        r"if-lez p1, :(?P<lbl>\w+)\s+"
        r"new-instance v0, Lcom/adobe/air/PanEventData;.*?"
        r"invoke-static \{v1, v0, p1\}, Lcom/adobe/air/Entrypoints;->registerPanningCallback\(ILcom/adobe/air/PanEventData;Landroid/os/Handler;\)Z\s+"
        r":(?P=lbl)\s+"
        r"return-object p2",
        body,
    )
    if (
        already_patched
        and nav_type_call not in body
        and math_max_call not in body
    ):
        return smali_text

    insets_block = re.search(
        r"(?ms)"
        r"    invoke-static \{\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\$2\(\)I\s+"
        r"move-result p1\s+"
        r"invoke-static \{p2, p1\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\(Landroid/view/WindowInsets;I\)Landroid/graphics/Insets;\s+"
        r"move-result-object p1\s+"
        r"(?:\.line \d+\s+)?"
        r"invoke-static \{\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\$3\(\)I\s+"
        r"move-result v0\s+"
        r"invoke-static \{p2, v0\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\(Landroid/view/WindowInsets;I\)Landroid/graphics/Insets;\s+"
        r"move-result-object v0\s+"
        r"(?:\.line \d+\s+)?"
        r"invoke-static \{p1\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\$3\(Landroid/graphics/Insets;\)I\s+"
        r"move-result p1\s+"
        r"invoke-static \{v0\}, Lcom/adobe/air/AIRFileUtils\$\$ExternalSyntheticApiModelOutline0;->m\$3\(Landroid/graphics/Insets;\)I\s+"
        r"move-result v0\s+"
        r"invoke-static \{p1, v0\}, Ljava/lang/Math;->max\(II\)I\s+"
        r"move-result p1\s+"
        r"(?:\.line \d+\s+)?"
        r"(?P<pan>new-instance v0, Lcom/adobe/air/PanEventData;.*?"
        r"invoke-static \{v1, v0, p1\}, Lcom/adobe/air/Entrypoints;->registerPanningCallback\(ILcom/adobe/air/PanEventData;Landroid/os/Handler;\)Z)\s+"
        r"return-object p2",
        body,
    )
    if not insets_block:
        raise SystemExit("onApplyWindowInsets() has an unexpected implementation")

    ime_only = (
        "    invoke-static {}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$2()I\n\n"
        "    move-result p1\n\n"
        "    invoke-static {p2, p1}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m(Landroid/view/WindowInsets;I)Landroid/graphics/Insets;\n\n"
        "    move-result-object p1\n\n"
        "    invoke-static {p1}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$3(Landroid/graphics/Insets;)I\n\n"
        "    move-result p1\n\n"
        "    if-lez p1, :pscc_no_ime_pan\n\n"
        f"    {insets_block.group('pan')}\n\n"
        "    :pscc_no_ime_pan\n"
        "    return-object p2"
    )
    patched_body = body[:insets_block.start()] + ime_only + body[insets_block.end():]
    patched = (
        ".method public onApplyWindowInsets(Landroid/view/View;Landroid/view/WindowInsets;)Landroid/view/WindowInsets;\n"
        + patched_body
        + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_edge_to_edge_smali(smali_text: str) -> str:
    """Apply FLAG_FULLSCREEN, setDecorFitsSystemWindows(false), and WindowInsetsController hide on API 30+."""
    method = re.search(
        r"(?ms)^\.method public onAttachedToWindow\(\)V\n"
        r"    \.registers (\d+)\n"
        r"(.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("AndroidActivityWrapper.onAttachedToWindow() not found")

    registers = int(method.group(1))
    if registers < 5:
        raise SystemExit("AndroidActivityWrapper.onAttachedToWindow() has too few registers")

    body = method.group(2)

    already_patched = re.search(
        r"(?ms)"
        r"    invoke-virtual \{v0, v1\}, Landroid/view/Window;->setAttributes\(Landroid/view/WindowManager\$LayoutParams;\)V\s+"
        r"const/16 v1, 0x400\s+"
        r"invoke-virtual \{v0, v1, v1\}, Landroid/view/Window;->setFlags\(II\)V\s+"
        r"sget v1, Landroid/os/Build\$VERSION;->SDK_INT:I\s+"
        r"const/16 v2, 0x1e\s+"
        r"if-lt v1, v2, :(?P<lbl>\w+)\s+"
        r"const/4 v1, 0x0\s+"
        r"invoke-virtual \{v0, v1\}, Landroid/view/Window;->setDecorFitsSystemWindows\(Z\)V\s+"
        r"invoke-virtual \{v0\}, Landroid/view/Window;->getInsetsController\(\)Landroid/view/WindowInsetsController;\s+"
        r"move-result-object v1\s+"
        r"if-eqz v1, :(?P=lbl)\s+"
        r"const/4 v2, 0x2\s+"
        r"invoke-interface \{v1, v2\}, Landroid/view/WindowInsetsController;->setSystemBarsBehavior\(I\)V\s+"
        r"invoke-static \{\}, Landroid/view/WindowInsets\$Type;->statusBars\(\)I\s+"
        r"move-result v2\s+"
        r"invoke-static \{\}, Landroid/view/WindowInsets\$Type;->navigationBars\(\)I\s+"
        r"move-result v3\s+"
        r"or-int/2addr v2, v3\s+"
        r"invoke-interface \{v1, v2\}, Landroid/view/WindowInsetsController;->hide\(I\)V\s+"
        r":(?P=lbl)\s+"
        r"(?::\w+\s+)?"
        r"return-void",
        body,
    )
    if already_patched:
        return smali_text

    anchor = re.search(
        r"(?ms)"
        r"(?P<set_attrs>    invoke-virtual \{v0, v1\}, Landroid/view/Window;->setAttributes\(Landroid/view/WindowManager\$LayoutParams;\)V\s+)"
        r"(?P<end_lbl>:\w+\s+return-void)",
        body,
    )
    if not anchor or "displayCutoutMode()Ljava/lang/String;" not in body:
        raise SystemExit("AndroidActivityWrapper.onAttachedToWindow() cutout tail not found")

    edge_to_edge = (
        "    const/16 v1, 0x400\n\n"
        "    invoke-virtual {v0, v1, v1}, Landroid/view/Window;->setFlags(II)V\n\n"
        "    sget v1, Landroid/os/Build$VERSION;->SDK_INT:I\n\n"
        "    const/16 v2, 0x1e\n\n"
        "    if-lt v1, v2, :pscc_fs_done\n\n"
        "    const/4 v1, 0x0\n\n"
        "    invoke-virtual {v0, v1}, Landroid/view/Window;->setDecorFitsSystemWindows(Z)V\n\n"
        "    invoke-virtual {v0}, Landroid/view/Window;->getInsetsController()Landroid/view/WindowInsetsController;\n\n"
        "    move-result-object v1\n\n"
        "    if-eqz v1, :pscc_fs_done\n\n"
        "    const/4 v2, 0x2\n\n"
        "    invoke-interface {v1, v2}, Landroid/view/WindowInsetsController;->setSystemBarsBehavior(I)V\n\n"
        "    invoke-static {}, Landroid/view/WindowInsets$Type;->statusBars()I\n\n"
        "    move-result v2\n\n"
        "    invoke-static {}, Landroid/view/WindowInsets$Type;->navigationBars()I\n\n"
        "    move-result v3\n\n"
        "    or-int/2addr v2, v3\n\n"
        "    invoke-interface {v1, v2}, Landroid/view/WindowInsetsController;->hide(I)V\n\n"
        "    :pscc_fs_done\n"
        "    "
    )
    patched_body = (
        body[:anchor.start("end_lbl")]
        + edge_to_edge
        + body[anchor.start("end_lbl"):]
    )
    patched = (
        ".method public onAttachedToWindow()V\n"
        f"    .registers {registers}\n"
        + patched_body
        + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_hide_system_ui_smali(smali_text: str) -> str:
    """Use WindowInsetsController on API 30+ in HideSystemUI(), keeping legacy fallback below 30."""
    method = re.search(
        r"(?ms)^\.method private HideSystemUI\(\)V\n"
        r"    \.registers (\d+)\n"
        r"(.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("AIRWindowSurfaceView.HideSystemUI() not found")

    registers = int(method.group(1))
    body = method.group(2)

    already_patched = re.search(
        r"(?ms)"
        r"    sget v0, Landroid/os/Build\$VERSION;->SDK_INT:I\s+"
        r"const/16 v1, 0x1e\s+"
        r"if-lt v0, v1, :(?P<lbl>\w+)\s+"
        r"invoke-virtual \{p0\}, Landroid/view/View;->getWindowInsetsController\(\)Landroid/view/WindowInsetsController;\s+"
        r"move-result-object v0\s+"
        r"if-eqz v0, :(?P=lbl)\s+"
        r"const/4 v1, 0x2\s+"
        r"invoke-interface \{v0, v1\}, Landroid/view/WindowInsetsController;->setSystemBarsBehavior\(I\)V\s+"
        r"invoke-static \{\}, Landroid/view/WindowInsets\$Type;->statusBars\(\)I\s+"
        r"move-result v1\s+"
        r"invoke-static \{\}, Landroid/view/WindowInsets\$Type;->navigationBars\(\)I\s+"
        r"move-result v2\s+"
        r"or-int/2addr v1, v2\s+"
        r"invoke-interface \{v0, v1\}, Landroid/view/WindowInsetsController;->hide\(I\)V\s+"
        r"return-void\s+"
        r":(?P=lbl)\s+"
        r"const/16 v0, 0x1707\s+"
        r"(?:\.line \d+\s+)?"
        r"invoke-virtual \{p0, v0\}, Landroid/view/View;->setSystemUiVisibility\(I\)V\s+"
        r"return-void",
        body,
    )
    if already_patched and registers >= 4:
        return smali_text
    if "WindowInsetsController" in body:
        raise SystemExit("AIRWindowSurfaceView.HideSystemUI() has an unexpected WindowInsetsController implementation")

    legacy_tail = re.search(
        r"(?ms)"
        r"    const/16 v0, 0x1707\s+"
        r"(?:\.line \d+\s+)?"
        r"invoke-virtual \{p0, v0\}, Landroid/view/View;->setSystemUiVisibility\(I\)V\s+"
        r"return-void",
        body,
    )
    if not legacy_tail:
        raise SystemExit("AIRWindowSurfaceView.HideSystemUI() legacy setSystemUiVisibility(0x1707) not found")

    insets_guard = (
        "    sget v0, Landroid/os/Build$VERSION;->SDK_INT:I\n\n"
        "    const/16 v1, 0x1e\n\n"
        "    if-lt v0, v1, :pscc_legacy_ui\n\n"
        "    invoke-virtual {p0}, Landroid/view/View;->getWindowInsetsController()Landroid/view/WindowInsetsController;\n\n"
        "    move-result-object v0\n\n"
        "    if-eqz v0, :pscc_legacy_ui\n\n"
        "    const/4 v1, 0x2\n\n"
        "    invoke-interface {v0, v1}, Landroid/view/WindowInsetsController;->setSystemBarsBehavior(I)V\n\n"
        "    invoke-static {}, Landroid/view/WindowInsets$Type;->statusBars()I\n\n"
        "    move-result v1\n\n"
        "    invoke-static {}, Landroid/view/WindowInsets$Type;->navigationBars()I\n\n"
        "    move-result v2\n\n"
        "    or-int/2addr v1, v2\n\n"
        "    invoke-interface {v0, v1}, Landroid/view/WindowInsetsController;->hide(I)V\n\n"
        "    return-void\n\n"
        "    :pscc_legacy_ui\n"
    )
    patched_body = body[:legacy_tail.start()] + insets_guard + body[legacy_tail.start():]
    patched = (
        ".method private HideSystemUI()V\n"
        f"    .registers {max(registers, 4)}\n"
        + patched_body
        + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_clear_fullscreen_smali(smali_text: str) -> str:
    """Make clearFullScreen() a no-op so AIRWindowSurfaceView$5 cannot clear FLAG_FULLSCREEN.

    Reversible workaround: both embedded PS Touch versions declare <fullScreen>true</fullScreen>,
    so windowed mode is never used. To revert, remove patch_clear_fullscreen_smali() from main()
    and regenerate the bundle.
    """
    method = re.search(
        r"(?ms)^\.method public clearFullScreen\(\)V\n"
        r"(.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("AIRWindowSurfaceView.clearFullScreen() not found")

    body = method.group(1)
    if re.fullmatch(r"\s*\.registers 1\s+return-void\s*", body):
        return smali_text

    if (
        "Lcom/adobe/air/AIRWindowSurfaceView$5;" not in body
        or "Landroid/app/Activity;->runOnUiThread(Ljava/lang/Runnable;)V" not in body
    ):
        raise SystemExit("AIRWindowSurfaceView.clearFullScreen() has an unexpected implementation")

    patched = (
        ".method public clearFullScreen()V\n"
        "    .registers 1\n\n"
        "    return-void\n"
        ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_requested_orientation_smali(smali_text: str) -> str:
    """Request sensor landscape instead of the fixed orientation chosen by the PS Touch SWF."""
    method = re.search(
        r"(?ms)^\.method public call\(Lcom/adobe/fre/FREContext;\[Lcom/adobe/fre/FREObject;\)"
        r"Lcom/adobe/fre/FREObject;\n"
        r"(.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("FnSetRequestedOrientation.call() not found")

    body = method.group(1)
    if "Lcom/adobe/fre/FREObject;->getAsInt()I" not in body:
        if f"const/4 p2, 0x{SCREEN_ORIENTATION_SENSOR_LANDSCAPE:x}" in body:
            return smali_text
        raise SystemExit("FnSetRequestedOrientation.call() has an unexpected implementation")

    argument = re.search(
        r"    const/4 (?P<register>v\d+), 0x0\n\n"
        r"    aget-object p2, p2, (?P=register)\n\n"
        r"    invoke-virtual \{p2\}, Lcom/adobe/fre/FREObject;->getAsInt\(\)I\n\n"
        r"    move-result p2\n",
        body,
    )
    if not argument:
        raise SystemExit("FnSetRequestedOrientation.call() argument read not found")

    patched_body = (
        body[:argument.start()]
        + f"    const/4 p2, 0x{SCREEN_ORIENTATION_SENSOR_LANDSCAPE:x}\n"
        + body[argument.end():]
    )
    patched = (
        ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
        + patched_body
        + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_orientation_manager_smali(smali_text: str) -> str:
    """Make every AIR orientation request sensor landscape instead of a fixed orientation."""
    method = re.search(
        r"(?ms)^\.method public setRequestedOrientationByReflection\(Landroid/app/Activity;I\)V\n"
        r"    \.registers \d+\n"
        r"(?P<body>.*?)^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("OrientationManager.setRequestedOrientationByReflection() not found")

    body = method.group("body")
    if f"const/4 p2, 0x{SCREEN_ORIENTATION_SENSOR_LANDSCAPE:x}" in body:
        return smali_text
    if 'const-string v0, "android.app.Activity"' not in body:
        raise SystemExit(
            "OrientationManager.setRequestedOrientationByReflection() has an unexpected implementation"
        )

    patched_body = (
        f"    const/4 p2, 0x{SCREEN_ORIENTATION_SENSOR_LANDSCAPE:x}\n"
        + body
    )
    patched = (
        ".method public setRequestedOrientationByReflection(Landroid/app/Activity;I)V\n"
        + method.group(0)
        .split("\n", 1)[1]
        .split("\n", 1)[0]
        + "\n"
        + patched_body
        + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def disassemble(baksmali: pathlib.Path, dex: pathlib.Path, out: pathlib.Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["java", "-jar", str(baksmali), "disassemble", str(dex), "-o", str(out)],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def assemble(smali: pathlib.Path, source: pathlib.Path, out: pathlib.Path) -> None:
    subprocess.run(
        ["java", "-jar", str(smali), "assemble", "-a", API_LEVEL, str(source), "-o", str(out)],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=pathlib.Path, help="input ZIP or encrypted AT64 bundle")
    parser.add_argument("--baksmali", type=pathlib.Path, default=None)
    parser.add_argument("--smali", type=pathlib.Path, default=None)
    parser.add_argument("--output", type=pathlib.Path, default=None, help="defaults to rewriting the bundle")
    parser.add_argument("--source", type=pathlib.Path, help="source APK required for AT64 input/output")
    parser.add_argument(
        "--cutout-mode",
        choices=CUTOUT_MODES,
        default="shortEdges",
        help="cutout mode written into AIRRuntimeCheck; shortEdges (default) draws under the cutout, never avoids it",
    )
    parser.add_argument(
        "--emit-delta",
        type=pathlib.Path,
        default=None,
        help="write only the shell DEX bsdiff delta; do not rebuild the bundle",
    )
    args = parser.parse_args()

    baksmali = resolve_jar(args.baksmali, "AIR_SDK", "lib/android/lib/baksmali.jar")
    smali = resolve_jar(args.smali, "AIR_SDK", "lib/android/lib/smali.jar")

    raw_bundle = args.bundle.read_bytes()
    encrypted = raw_bundle.startswith(b"AT64")
    if encrypted:
        if not args.source:
            raise SystemExit("--source is required for AT64 bundles")
        raw_bundle = decrypt_bytes(args.source, raw_bundle)
    import io
    with zipfile.ZipFile(io.BytesIO(raw_bundle)) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    manifest_entry, manifest_raw = next((info, data) for info, data in entries if info.filename == "manifest.json")
    manifest = json.loads(manifest_raw)
    if len(manifest["dexPatches"]) != 1:
        raise SystemExit(f"expected one DEX patch, found {len(manifest['dexPatches'])}")
    dex_patch = manifest["dexPatches"][0]
    patch_name = dex_patch["patch"]
    shell_name = f"shell/{dex_patch['entry']}"

    payload = dict((info.filename, data) for info, data in entries)
    shell_dex = payload[shell_name]
    if sha256(shell_dex) != dex_patch["inputSha256"]:
        raise SystemExit(f"{shell_name} does not match the manifest input hash")
    current_dex = bsdiff4.patch(shell_dex, payload[patch_name])
    if sha256(current_dex) != dex_patch["outputSha256"]:
        raise SystemExit(f"{patch_name} does not reproduce the manifest output hash")

    with tempfile.TemporaryDirectory(prefix="touchrevived-dex-") as temporary:
        work = pathlib.Path(temporary)
        current = work / dex_patch["entry"]
        current.write_bytes(current_dex)
        tree = work / "smali"
        disassemble(baksmali, current, tree)

        surface_view = tree / SURFACE_VIEW
        if not surface_view.is_file():
            raise SystemExit(f"{SURFACE_VIEW} not found in {dex_patch['entry']}")
        original_text = surface_view.read_text()
        fixed_surface = patch_surface_changed_smali(original_text)
        fixed_surface = patch_hide_system_ui_smali(fixed_surface)
        fixed_surface = patch_clear_fullscreen_smali(fixed_surface)
        surface_view.write_text(fixed_surface)
        fullscreen_view = tree / FULLSCREEN_RUNNABLE
        if not fullscreen_view.is_file():
            raise SystemExit(f"{FULLSCREEN_RUNNABLE} not found in {dex_patch['entry']}")
        original_fullscreen = fullscreen_view.read_text()
        fixed_fullscreen = patch_fullscreen_smali(original_fullscreen)
        fullscreen_view.write_text(fixed_fullscreen)
        runtime_check = tree / AIR_RUNTIME_CHECK
        if not runtime_check.is_file():
            raise SystemExit(f"{AIR_RUNTIME_CHECK} not found in {dex_patch['entry']}")
        original_runtime_check = runtime_check.read_text()
        fixed_runtime_check = patch_cutout_mode_smali(original_runtime_check, args.cutout_mode)
        runtime_check.write_text(fixed_runtime_check)
        activity_wrapper = tree / ACTIVITY_WRAPPER
        if not activity_wrapper.is_file():
            raise SystemExit(f"{ACTIVITY_WRAPPER} not found in {dex_patch['entry']}")
        original_activity_wrapper = activity_wrapper.read_text()
        fixed_activity_wrapper = patch_edge_to_edge_smali(original_activity_wrapper)
        activity_wrapper.write_text(fixed_activity_wrapper)
        activity_insets = tree / ACTIVITY_WRAPPER_INSETS
        if not activity_insets.is_file():
            raise SystemExit(f"{ACTIVITY_WRAPPER_INSETS} not found in {dex_patch['entry']}")
        original_activity_insets = activity_insets.read_text()
        fixed_activity_insets = patch_window_insets_panning_smali(original_activity_insets)
        activity_insets.write_text(fixed_activity_insets)
        orientation_bridge = tree / ORIENTATION_BRIDGE
        if not orientation_bridge.is_file():
            raise SystemExit(f"{ORIENTATION_BRIDGE} not found in {dex_patch['entry']}")
        original_orientation_bridge = orientation_bridge.read_text()
        fixed_orientation_bridge = patch_requested_orientation_smali(original_orientation_bridge)
        orientation_bridge.write_text(fixed_orientation_bridge)
        orientation_manager = tree / ORIENTATION_MANAGER
        if not orientation_manager.is_file():
            raise SystemExit(f"{ORIENTATION_MANAGER} not found in {dex_patch['entry']}")
        original_orientation_manager = orientation_manager.read_text()
        fixed_orientation_manager = patch_orientation_manager_smali(original_orientation_manager)
        orientation_manager.write_text(fixed_orientation_manager)

        if (
            fixed_surface == original_text
            and fixed_fullscreen == original_fullscreen
            and fixed_runtime_check == original_runtime_check
            and fixed_activity_wrapper == original_activity_wrapper
            and fixed_activity_insets == original_activity_insets
            and fixed_orientation_bridge == original_orientation_bridge
            and fixed_orientation_manager == original_orientation_manager
        ):
            fixed_bytes = current_dex
            delta = payload[patch_name]
        else:
            fixed_dex = work / f"fixed-{dex_patch['entry']}"
            assemble(smali, tree, fixed_dex)

            # Reassembly must preserve every class outside the five intended AIR classes.
            check_tree = work / "smali-check"
            disassemble(baksmali, fixed_dex, check_tree)
            check_surface_view = (check_tree / SURFACE_VIEW).read_text()
            if patch_surface_changed_smali(check_surface_view) != check_surface_view:
                raise SystemExit("re-assembled DEX still needs the insets fix")
            if patch_hide_system_ui_smali(check_surface_view) != check_surface_view:
                raise SystemExit("re-assembled DEX still needs the HideSystemUI fix")
            if patch_clear_fullscreen_smali(check_surface_view) != check_surface_view:
                raise SystemExit("re-assembled DEX still needs the clearFullScreen fix")
            if patch_fullscreen_smali((check_tree / FULLSCREEN_RUNNABLE).read_text()) != (check_tree / FULLSCREEN_RUNNABLE).read_text():
                raise SystemExit("re-assembled DEX still needs the fullscreen fix")
            if patch_cutout_mode_smali((check_tree / AIR_RUNTIME_CHECK).read_text(), args.cutout_mode) != (check_tree / AIR_RUNTIME_CHECK).read_text():
                raise SystemExit("re-assembled DEX still needs the cutout mode fix")
            if patch_edge_to_edge_smali((check_tree / ACTIVITY_WRAPPER).read_text()) != (check_tree / ACTIVITY_WRAPPER).read_text():
                raise SystemExit("re-assembled DEX still needs the edge-to-edge fix")
            if patch_window_insets_panning_smali((check_tree / ACTIVITY_WRAPPER_INSETS).read_text()) != (check_tree / ACTIVITY_WRAPPER_INSETS).read_text():
                raise SystemExit("re-assembled DEX still needs the window insets panning fix")
            if patch_requested_orientation_smali((check_tree / ORIENTATION_BRIDGE).read_text()) != (check_tree / ORIENTATION_BRIDGE).read_text():
                raise SystemExit("re-assembled DEX still needs the orientation bridge fix")
            if patch_orientation_manager_smali((check_tree / ORIENTATION_MANAGER).read_text()) != (check_tree / ORIENTATION_MANAGER).read_text():
                raise SystemExit("re-assembled DEX still needs the orientation manager fix")
            intended = {
                SURFACE_VIEW,
                FULLSCREEN_RUNNABLE,
                AIR_RUNTIME_CHECK,
                ACTIVITY_WRAPPER,
                ACTIVITY_WRAPPER_INSETS,
                ORIENTATION_BRIDGE,
                ORIENTATION_MANAGER,
            }
            changed = [
                path.relative_to(tree).as_posix()
                for path in tree.rglob("*.smali")
                if path.relative_to(tree).as_posix() not in intended
                and (check_tree / path.relative_to(tree)).read_bytes() != path.read_bytes()
            ]
            if changed:
                raise SystemExit(f"re-assembly changed unrelated classes: {sorted(changed)[:5]}")

            fixed_bytes = fixed_dex.read_bytes()
            delta = bsdiff4.diff(shell_dex, fixed_bytes)
            if bsdiff4.patch(shell_dex, delta) != fixed_bytes:
                raise SystemExit("regenerated delta does not reproduce the patched DEX")

    if args.emit_delta is not None:
        args.emit_delta.write_bytes(delta)
        print(f"delta written to {args.emit_delta}")
        print(f"  input:  {sha256(shell_dex)}")
        print(f"  output: {sha256(fixed_bytes)}")
        print(f"  delta:  {sha256(delta)} ({len(delta)} bytes)")
        return

    if fixed_bytes == current_dex:
        if args.output is None:
            print("bundle already carries the surfaceChanged, fullscreen, cutout, edge-to-edge, HideSystemUI, clearFullScreen, window-insets panning and orientation fixes; nothing to do")
            return
        args.output.write_bytes(args.bundle.read_bytes())
        print(f"bundle already patched; copied unchanged to {args.output}")
        return

    dex_patch["outputSha256"] = sha256(fixed_bytes)
    updated_manifest = json.dumps(manifest, indent=2).encode()
    output = args.output or args.bundle

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for info, data in entries:
            if info.filename == "manifest.json":
                data = updated_manifest
            elif info.filename == patch_name:
                data = delta
            archive.writestr(info.filename, data)
    result = buffer.getvalue()
    if output.suffix.lower() in {".at64", ".enc"} or (encrypted and args.output is None):
        if not args.source:
            raise SystemExit("--source is required to encrypt AT64 output")
        output.write_bytes(encrypt_bytes(args.source, result))
    else:
        output.write_bytes(result)

    print(f"patched {output}")
    print(f"  {dex_patch['entry']}: {sha256(current_dex)} -> {sha256(fixed_bytes)}")
    print(f"  {patch_name}: {len(payload[patch_name])} -> {len(delta)} bytes")
    print(f"  manifest output hash updated")
    print(f"  surfaceChanged, fullscreen, cutout mode, edge-to-edge, HideSystemUI, clearFullScreen, window-insets panning and sensor-landscape orientation fixes: applied in AIR DEX")


if __name__ == "__main__":
    sys.exit(main())
