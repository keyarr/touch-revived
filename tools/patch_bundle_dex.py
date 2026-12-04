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
MAIL_COPY_FILE = "com/adobe/ttpixel/extension/mail/FnCopyFile.smali"
MAIL_SAVE_FILE = "com/adobe/ttpixel/extension/mail/FnSaveFile.smali"
MAIL_SEND_MAIL = "com/adobe/ttpixel/extension/mail/FnSendMail.smali"
RESOLVE_CONTENT_URI = "com/adobe/ttpixel/extension/utils/FnResolveImageContentURI.smali"
SURFACE_CHANGED_MARKER = "->getRootWindowInsets()"
SCREEN_ORIENTATION_SENSOR_LANDSCAPE = 0x6
APP_DESCRIPTOR_SHELL_ENTRY = "shell/assets/META-INF/AIR/application.xml"
API_LEVEL = "34"
CUTOUT_MODES = ("shortEdges", "never")
ORIENTATION_MODES = ("auto", "sensor-landscape", "preserve")


def bundle_uses_landscape_aspect_ratio(payload: dict[str, bytes]) -> bool:
    """Return True when the bundled AIR descriptor locks the app to landscape."""
    data = payload.get(APP_DESCRIPTOR_SHELL_ENTRY)
    if data is None:
        return False
    return "<aspectRatio>landscape</aspectRatio>" in data.decode("utf-8", errors="ignore")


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


def _patch_mail_temp_dir_smali(smali_text: str, class_name: str) -> str:
    """Use Activity.getCacheDir() instead of getExternalFilesDir(null) for mail temp files."""
    method = re.search(
        r"(?ms)^\.method public call\(Lcom/adobe/fre/FREContext;\[Lcom/adobe/fre/FREObject;\)"
        r"Lcom/adobe/fre/FREObject;\n"
        r"(?P<body>.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit(f"{class_name}.call() not found")

    body = method.group("body")
    old_call = "    invoke-virtual {p1, v1}, Landroid/app/Activity;->getExternalFilesDir(Ljava/lang/String;)Ljava/io/File;\n"
    new_call = "    invoke-virtual {p1}, Landroid/app/Activity;->getCacheDir()Ljava/io/File;\n"
    if new_call in body and old_call not in body:
        return smali_text
    if old_call not in body:
        raise SystemExit(f"{class_name}.call() has an unexpected storage directory lookup")

    patched_body = body.replace(old_call, new_call, 1)
    patched = (
        ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
        + patched_body
        + ".end method"
    )
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_mail_copy_file_smali(smali_text: str) -> str:
    """Write copied share temp files into cacheDir so CameraUIProvider can serve them."""
    return _patch_mail_temp_dir_smali(smali_text, "FnCopyFile")


def patch_mail_save_file_smali(smali_text: str) -> str:
    """Write saved share temp files into cacheDir so CameraUIProvider can serve them."""
    return _patch_mail_temp_dir_smali(smali_text, "FnSaveFile")


def patch_mail_send_mail_smali(smali_text: str) -> str:
    """Share files via CameraUIProvider content:// URIs with ClipData and read grant flags."""
    method = re.search(
        r"(?ms)^\.method public call\(Lcom/adobe/fre/FREContext;\[Lcom/adobe/fre/FREObject;\)"
        r"Lcom/adobe/fre/FREObject;\n"
        r"(?P<body>.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("FnSendMail.call() not found")

    body = method.group("body")
    if (
        "Lcom/adobe/air/CameraUIProvider;->getUriForFile(" in body
        and "Landroid/content/Intent;->setClipData(" in body
    ):
        return smali_text

    if (
        "Landroid/net/Uri;->fromFile(Ljava/io/File;)Landroid/net/Uri;" not in body
        or "Landroid/content/Intent;->createChooser(Landroid/content/Intent;Ljava/lang/CharSequence;)Landroid/content/Intent;" not in body
    ):
        raise SystemExit("FnSendMail.call() has an unexpected implementation")

    patched = """.method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;
    .registers 16

    check-cast p1, Lcom/adobe/ttpixel/extension/TTPixelExtensionContextEmail;

    const/4 v0, 0x0

    const/4 v1, 0x0

    :try_start_4
    aget-object v2, p2, v1

    invoke-virtual {v2}, Lcom/adobe/fre/FREObject;->getAsString()Ljava/lang/String;

    move-result-object v2

    const/4 v3, 0x1

    aget-object v4, p2, v3

    invoke-virtual {v4}, Lcom/adobe/fre/FREObject;->getAsString()Ljava/lang/String;

    move-result-object v4

    const/4 v5, 0x2

    aget-object v5, p2, v5

    invoke-virtual {v5}, Lcom/adobe/fre/FREObject;->getAsString()Ljava/lang/String;

    move-result-object v5

    const/4 v6, 0x3

    aget-object p2, p2, v6

    check-cast p2, Lcom/adobe/fre/FREArray;

    invoke-virtual {p2}, Lcom/adobe/fre/FREArray;->getLength()J

    move-result-wide v10

    const-wide/16 v8, 0x0

    cmp-long v6, v10, v8

    if-lez v6, :cond_done_false

    invoke-virtual {p1}, Lcom/adobe/ttpixel/extension/TTPixelExtensionContextEmail;->getActivity()Landroid/app/Activity;

    move-result-object v6

    new-instance v7, Ljava/lang/StringBuilder;

    invoke-direct {v7}, Ljava/lang/StringBuilder;-><init>()V

    invoke-virtual {v6}, Landroid/app/Activity;->getPackageName()Ljava/lang/String;

    move-result-object v8

    invoke-virtual {v7, v8}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    const-string v8, ".provider"

    invoke-virtual {v7, v8}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v7}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v7

    new-instance v8, Ljava/util/ArrayList;

    invoke-direct {v8}, Ljava/util/ArrayList;-><init>()V

    new-instance v9, Ljava/util/ArrayList;

    invoke-direct {v9}, Ljava/util/ArrayList;-><init>()V

    long-to-int p0, v10

    move v10, v1

    :goto_loop
    if-ge v10, p0, :cond_loop_end

    int-to-long v11, v10

    invoke-virtual {p2, v11, v12}, Lcom/adobe/fre/FREArray;->getObjectAt(J)Lcom/adobe/fre/FREObject;

    move-result-object v11

    invoke-virtual {v11}, Lcom/adobe/fre/FREObject;->getAsString()Ljava/lang/String;

    move-result-object v11

    new-instance v12, Ljava/io/File;

    invoke-direct {v12, v11}, Ljava/io/File;-><init>(Ljava/lang/String;)V

    invoke-virtual {v12}, Ljava/io/File;->exists()Z

    move-result v11

    if-eqz v11, :cond_loop_next

    invoke-static {v6, v7, v12}, Lcom/adobe/air/CameraUIProvider;->getUriForFile(Landroid/content/Context;Ljava/lang/String;Ljava/io/File;)Landroid/net/Uri;

    move-result-object v11

    invoke-virtual {v8, v11}, Ljava/util/ArrayList;->add(Ljava/lang/Object;)Z

    invoke-static {v12}, Landroid/net/Uri;->fromFile(Ljava/io/File;)Landroid/net/Uri;

    move-result-object v11

    invoke-virtual {v9, v11}, Ljava/util/ArrayList;->add(Ljava/lang/Object;)Z

    :cond_loop_next
    add-int/lit8 v10, v10, 0x1

    goto :goto_loop

    :cond_loop_end
    invoke-virtual {v8}, Ljava/util/ArrayList;->size()I

    move-result p2

    if-lez p2, :cond_done_false

    if-ne p2, v3, :cond_multi_flag

    move p2, v3

    goto :goto_intent

    :cond_multi_flag
    move p2, v1

    :goto_intent
    new-instance v7, Landroid/content/Intent;

    if-eqz p2, :cond_send_multi

    const-string v10, "android.intent.action.SEND"

    goto :goto_init_intent

    :cond_send_multi
    const-string v10, "android.intent.action.SEND_MULTIPLE"

    :goto_init_intent
    invoke-direct {v7, v10}, Landroid/content/Intent;-><init>(Ljava/lang/String;)V

    invoke-virtual {v7, v5}, Landroid/content/Intent;->setType(Ljava/lang/String;)Landroid/content/Intent;

    const-string v5, "android.intent.extra.TEXT"

    invoke-virtual {v7, v5, v4}, Landroid/content/Intent;->putExtra(Ljava/lang/String;Ljava/lang/String;)Landroid/content/Intent;

    const-string v4, "android.intent.extra.SUBJECT"

    invoke-virtual {v7, v4, v2}, Landroid/content/Intent;->putExtra(Ljava/lang/String;Ljava/lang/String;)Landroid/content/Intent;

    const-string v2, "android.intent.extra.STREAM"

    if-eqz p2, :cond_put_multi

    invoke-virtual {v8, v1}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;

    move-result-object p2

    check-cast p2, Landroid/os/Parcelable;

    invoke-virtual {v7, v2, p2}, Landroid/content/Intent;->putExtra(Ljava/lang/String;Landroid/os/Parcelable;)Landroid/content/Intent;

    goto :goto_clip

    :cond_put_multi
    invoke-virtual {v7, v2, v8}, Landroid/content/Intent;->putParcelableArrayListExtra(Ljava/lang/String;Ljava/util/ArrayList;)Landroid/content/Intent;

    :goto_clip
    invoke-virtual {v6}, Landroid/app/Activity;->getContentResolver()Landroid/content/ContentResolver;

    move-result-object v2

    const-string v4, ""

    invoke-virtual {v8, v1}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;

    move-result-object v5

    check-cast v5, Landroid/net/Uri;

    invoke-static {v2, v4, v5}, Landroid/content/ClipData;->newUri(Landroid/content/ContentResolver;Ljava/lang/CharSequence;Landroid/net/Uri;)Landroid/content/ClipData;

    move-result-object v2

    invoke-virtual {v8}, Ljava/util/ArrayList;->size()I

    move-result v4

    move v5, v3

    :goto_clip_loop
    if-ge v5, v4, :cond_clip_done

    invoke-virtual {v8, v5}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;

    move-result-object v10

    check-cast v10, Landroid/net/Uri;

    new-instance v11, Landroid/content/ClipData$Item;

    invoke-direct {v11, v10}, Landroid/content/ClipData$Item;-><init>(Landroid/net/Uri;)V

    invoke-virtual {v2, v11}, Landroid/content/ClipData;->addItem(Landroid/content/ClipData$Item;)V

    add-int/lit8 v5, v5, 0x1

    goto :goto_clip_loop

    :cond_clip_done
    invoke-virtual {v7, v2}, Landroid/content/Intent;->setClipData(Landroid/content/ClipData;)V

    invoke-virtual {v7, v3}, Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;

    iget-object p2, p1, Lcom/adobe/ttpixel/extension/TTPixelExtensionContextEmail;->files:Ljava/util/List;

    invoke-interface {p2, v9}, Ljava/util/List;->addAll(Ljava/util/Collection;)Z

    invoke-static {v7, v0}, Landroid/content/Intent;->createChooser(Landroid/content/Intent;Ljava/lang/CharSequence;)Landroid/content/Intent;

    move-result-object p2

    invoke-virtual {p2, v3}, Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;

    invoke-virtual {v6, p2}, Landroid/app/Activity;->startActivity(Landroid/content/Intent;)V

    invoke-static {v3}, Ljava/lang/Boolean;->valueOf(Z)Ljava/lang/Boolean;

    move-result-object p1
    :try_end_done
    .catch Ljava/lang/Exception; {:try_start_4 .. :try_end_done} :catch_ex

    goto :goto_wrap_ret

    :catch_ex
    move-exception p1

    invoke-virtual {p1}, Ljava/lang/Exception;->printStackTrace()V

    :cond_done_false
    invoke-static {v1}, Ljava/lang/Boolean;->valueOf(Z)Ljava/lang/Boolean;

    move-result-object p1

    :goto_wrap_ret
    :try_start_ret
    invoke-virtual {p1}, Ljava/lang/Boolean;->booleanValue()Z

    move-result p1

    invoke-static {p1}, Lcom/adobe/fre/FREObject;->newObject(Z)Lcom/adobe/fre/FREObject;

    move-result-object v0
    :try_end_ret
    .catch Lcom/adobe/fre/FREWrongThreadException; {:try_start_ret .. :try_end_ret} :catch_thread

    goto :goto_out

    :catch_thread
    move-exception p1

    invoke-virtual {p1}, Lcom/adobe/fre/FREWrongThreadException;->printStackTrace()V

    :goto_out
    return-object v0
.end method"""
    return smali_text[:method.start()] + patched + smali_text[method.end():]


def patch_resolve_image_content_uri_smali(smali_text: str) -> str:
    """Resolve content:// URIs to cache files with .psdx extension preservation and file:// helper."""
    if "Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;" not in smali_text:
        raise SystemExit("FnResolveImageContentURI class header not found")
    if '"ttpixel-import-"' not in smali_text:
        raise SystemExit("FnResolveImageContentURI.smali has an unexpected implementation")
    if (
        "resolveContentUriToFileUri(" in smali_text
        and "resolveContentUriToPath(" in smali_text
        and "resolveExtension(" in smali_text
        and "isPsdxFile(" in smali_text
        and "new-instance v4, Ljava/io/FileOutputStream;" in smali_text
    ):
        return smali_text

    ctor_end = re.search(
        r"(?ms)^.*?\.method public constructor <init>\(\)V.*?^\.end method",
        smali_text,
    )
    if not ctor_end:
        raise SystemExit("FnResolveImageContentURI.<init>() not found")

    header_and_ctor = smali_text[:ctor_end.end()]
    methods = """


.method private static isPsdxFile(Ljava/io/File;)Z
    .registers 6

    const/4 v0, 0x0

    const/4 v1, 0x0

    :try_start_2
    new-instance v2, Ljava/io/FileInputStream;

    invoke-direct {v2, p0}, Ljava/io/FileInputStream;-><init>(Ljava/io/File;)V
    :try_end_7
    .catch Ljava/lang/Exception; {:try_start_2 .. :try_end_7} :catch_ex
    .catchall {:try_start_2 .. :try_end_7} :catchall_fin

    const/4 p0, 0x4

    :try_start_8
    new-array v1, p0, [B

    invoke-virtual {v2, v1}, Ljava/io/FileInputStream;->read([B)I

    move-result v3

    if-ne v3, p0, :cond_close

    aget-byte p0, v1, v0

    const/16 v3, 0x52

    if-ne p0, v3, :cond_close

    const/4 p0, 0x1

    aget-byte v3, v1, p0

    const/16 v4, 0x45

    if-ne v3, v4, :cond_close

    const/4 v3, 0x2

    aget-byte v3, v1, v3

    const/16 v4, 0x4d

    if-ne v3, v4, :cond_close

    const/4 v3, 0x3

    aget-byte v1, v1, v3
    :try_end_27
    .catch Ljava/lang/Exception; {:try_start_8 .. :try_end_27} :catch_ex_open
    .catchall {:try_start_8 .. :try_end_27} :catchall_fin_open

    const/16 v3, 0x58

    if-ne v1, v3, :cond_close

    move v0, p0

    :cond_close
    :try_start_close
    invoke-virtual {v2}, Ljava/io/FileInputStream;->close()V
    :try_end_close
    .catch Ljava/lang/Exception; {:try_start_close .. :try_end_close} :catch_close

    :catch_close
    return v0

    :catchall_fin_open
    move-exception p0

    move-object v1, v2

    goto :goto_fin

    :catch_ex_open
    move-object v1, v2

    goto :goto_ex

    :catchall_fin
    move-exception p0

    :goto_fin
    if-eqz v1, :cond_throw

    :try_start_fin
    invoke-virtual {v1}, Ljava/io/FileInputStream;->close()V
    :try_end_fin
    .catch Ljava/lang/Exception; {:try_start_fin .. :try_end_fin} :catch_fin_close

    :catch_fin_close
    :cond_throw
    throw p0

    :catch_ex
    :goto_ex
    if-eqz v1, :cond_ret_false

    :try_start_ex
    invoke-virtual {v1}, Ljava/io/FileInputStream;->close()V
    :try_end_ex
    .catch Ljava/lang/Exception; {:try_start_ex .. :try_end_ex} :catch_ret_false

    :catch_ret_false
    :cond_ret_false
    return v0
.end method

.method public static resolveContentUriToFileUri(Landroid/app/Activity;Ljava/lang/String;)Ljava/lang/String;
    .registers 4

    if-eqz p0, :cond_ret_orig

    if-eqz p1, :cond_ret_orig

    const-string v0, "content://"

    invoke-virtual {p1, v0}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z

    move-result v0

    if-eqz v0, :cond_ret_orig

    invoke-static {p0, p1}, Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->resolveContentUriToPath(Landroid/app/Activity;Ljava/lang/String;)Ljava/lang/String;

    move-result-object v0

    if-nez v0, :cond_make_uri

    :cond_ret_orig
    return-object p1

    :cond_make_uri
    new-instance v1, Ljava/io/File;

    invoke-direct {v1, v0}, Ljava/io/File;-><init>(Ljava/lang/String;)V

    invoke-static {v1}, Landroid/net/Uri;->fromFile(Ljava/io/File;)Landroid/net/Uri;

    move-result-object v0

    invoke-virtual {v0}, Landroid/net/Uri;->toString()Ljava/lang/String;

    move-result-object v0

    return-object v0
.end method

.method public static resolveContentUriToPath(Landroid/app/Activity;Ljava/lang/String;)Ljava/lang/String;
    .registers 10

    const/4 v0, 0x0

    if-eqz p0, :cond_ret_null

    if-nez p1, :cond_init

    goto/16 :cond_ret_null

    :cond_init
    const/4 v1, 0x0

    const/4 v2, 0x0

    const/4 v3, 0x0

    :try_start_0
    invoke-static {p1}, Landroid/net/Uri;->parse(Ljava/lang/String;)Landroid/net/Uri;

    move-result-object v4

    invoke-virtual {p0}, Landroid/app/Activity;->getContentResolver()Landroid/content/ContentResolver;

    move-result-object v5

    invoke-virtual {v5, v4}, Landroid/content/ContentResolver;->getType(Landroid/net/Uri;)Ljava/lang/String;

    move-result-object v6

    invoke-static {v5, v4, v6}, Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->resolveExtension(Landroid/content/ContentResolver;Landroid/net/Uri;Ljava/lang/String;)Ljava/lang/String;

    move-result-object v6

    const-string v7, "ttpixel-import-"

    invoke-virtual {p0}, Landroid/app/Activity;->getCacheDir()Ljava/io/File;

    move-result-object p0

    invoke-static {v7, v6, p0}, Ljava/io/File;->createTempFile(Ljava/lang/String;Ljava/lang/String;Ljava/io/File;)Ljava/io/File;

    move-result-object v1

    invoke-virtual {v5, v4}, Landroid/content/ContentResolver;->openInputStream(Landroid/net/Uri;)Ljava/io/InputStream;

    move-result-object v2

    if-nez v2, :cond_open_out

    invoke-virtual {v1}, Ljava/io/File;->delete()Z

    return-object v0

    :cond_open_out
    new-instance v4, Ljava/io/FileOutputStream;

    invoke-direct {v4, v1}, Ljava/io/FileOutputStream;-><init>(Ljava/io/File;)V

    move-object v3, v4

    const/high16 v4, 0x10000

    new-array v4, v4, [B

    :goto_copy
    invoke-virtual {v2, v4}, Ljava/io/InputStream;->read([B)I

    move-result v5

    const/4 v6, -0x1

    if-eq v5, v6, :cond_copy_done

    const/4 v6, 0x0

    invoke-virtual {v3, v4, v6, v5}, Ljava/io/FileOutputStream;->write([BII)V

    goto :goto_copy

    :cond_copy_done
    invoke-virtual {v3}, Ljava/io/FileOutputStream;->close()V

    const/4 v3, 0x0

    invoke-virtual {v2}, Ljava/io/InputStream;->close()V

    const/4 v2, 0x0

    invoke-virtual {v1}, Ljava/io/File;->getName()Ljava/lang/String;

    move-result-object v4

    const-string v5, ".psdx"

    invoke-virtual {v4, v5}, Ljava/lang/String;->endsWith(Ljava/lang/String;)Z

    move-result v4

    if-nez v4, :cond_psdx_done

    invoke-static {v1}, Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->isPsdxFile(Ljava/io/File;)Z

    move-result v4

    if-eqz v4, :cond_psdx_done

    new-instance v4, Ljava/io/File;

    invoke-virtual {v1}, Ljava/io/File;->getParentFile()Ljava/io/File;

    move-result-object v6

    new-instance v7, Ljava/lang/StringBuilder;

    invoke-direct {v7}, Ljava/lang/StringBuilder;-><init>()V

    invoke-virtual {v1}, Ljava/io/File;->getName()Ljava/lang/String;

    move-result-object p0

    invoke-virtual {v7, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v7, v5}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v7}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v5

    invoke-direct {v4, v6, v5}, Ljava/io/File;-><init>(Ljava/io/File;Ljava/lang/String;)V

    invoke-virtual {v1, v4}, Ljava/io/File;->renameTo(Ljava/io/File;)Z

    move-result v5

    if-eqz v5, :cond_psdx_done

    move-object v1, v4

    :cond_psdx_done
    invoke-virtual {v1}, Ljava/io/File;->getAbsolutePath()Ljava/lang/String;

    move-result-object v4
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_ex

    return-object v4

    :catch_ex
    if-eqz v3, :cond_close_in

    :try_start_c1
    invoke-virtual {v3}, Ljava/io/FileOutputStream;->close()V
    :try_end_c1
    .catch Ljava/lang/Exception; {:try_start_c1 .. :try_end_c1} :cond_close_in

    :cond_close_in
    if-eqz v2, :cond_del_tmp

    :try_start_c2
    invoke-virtual {v2}, Ljava/io/InputStream;->close()V
    :try_end_c2
    .catch Ljava/lang/Exception; {:try_start_c2 .. :try_end_c2} :cond_del_tmp

    :cond_del_tmp
    if-eqz v1, :cond_ret_null

    :try_start_del
    invoke-virtual {v1}, Ljava/io/File;->delete()Z
    :try_end_del
    .catch Ljava/lang/Exception; {:try_start_del .. :try_end_del} :catch_ret_null

    :catch_ret_null
    :cond_ret_null
    return-object v0
.end method

.method private static resolveExtension(Landroid/content/ContentResolver;Landroid/net/Uri;Ljava/lang/String;)Ljava/lang/String;
    .registers 12

    const-string v0, ".psdx"

    if-eqz p2, :cond_b

    const-string v1, "application/vnd.adobe.pstouch"

    invoke-virtual {v1, p2}, Ljava/lang/String;->equalsIgnoreCase(Ljava/lang/String;)Z

    move-result v1

    if-eqz v1, :cond_b

    return-object v0

    :cond_b
    const/4 v1, 0x0

    const/4 v2, 0x0

    :try_start_d
    move-object v3, p0

    move-object v4, p1

    const-string v5, "_display_name"

    filled-new-array {v5}, [Ljava/lang/String;

    move-result-object v5

    move-object v6, v2

    move-object v7, v2

    move-object v8, v2

    invoke-virtual/range {v3 .. v8}, Landroid/content/ContentResolver;->query(Landroid/net/Uri;[Ljava/lang/String;Ljava/lang/String;[Ljava/lang/String;Ljava/lang/String;)Landroid/database/Cursor;

    move-result-object v2

    if-eqz v2, :cond_39

    invoke-interface {v2}, Landroid/database/Cursor;->moveToFirst()Z

    move-result p0

    if-eqz p0, :cond_39

    invoke-interface {v2, v1}, Landroid/database/Cursor;->getString(I)Ljava/lang/String;

    move-result-object p0

    if-eqz p0, :cond_39

    sget-object p1, Ljava/util/Locale;->US:Ljava/util/Locale;

    invoke-virtual {p0, p1}, Ljava/lang/String;->toLowerCase(Ljava/util/Locale;)Ljava/lang/String;

    move-result-object p0

    invoke-virtual {p0, v0}, Ljava/lang/String;->endsWith(Ljava/lang/String;)Z

    move-result p0
    :try_end_2f
    .catch Ljava/lang/Exception; {:try_start_d .. :try_end_2f} :catch_41
    .catchall {:try_start_d .. :try_end_2f} :catchall_3a

    if-eqz p0, :cond_39

    :try_start_31
    invoke-interface {v2}, Landroid/database/Cursor;->close()V
    :try_end_34
    .catch Ljava/lang/Exception; {:try_start_31 .. :try_end_34} :catch_35

    :catch_35
    return-object v0

    :cond_39
    if-eqz v2, :cond_44

    :goto_3b
    :try_start_3b
    invoke-interface {v2}, Landroid/database/Cursor;->close()V
    :try_end_3e
    .catch Ljava/lang/Exception; {:try_start_3b .. :try_end_3e} :catch_44

    goto :goto_44

    :catchall_3a
    move-exception p0

    if-eqz v2, :cond_40

    :try_start_3d
    invoke-interface {v2}, Landroid/database/Cursor;->close()V
    :try_end_40
    .catch Ljava/lang/Exception; {:try_start_3d .. :try_end_40} :catch_40

    :catch_40
    :cond_40
    throw p0

    :catch_41
    if-eqz v2, :cond_44

    goto :goto_3b

    :catch_44
    :cond_44
    :goto_44
    invoke-static {}, Landroid/webkit/MimeTypeMap;->getSingleton()Landroid/webkit/MimeTypeMap;

    move-result-object p0

    invoke-virtual {p0, p2}, Landroid/webkit/MimeTypeMap;->getExtensionFromMimeType(Ljava/lang/String;)Ljava/lang/String;

    move-result-object p0

    if-eqz p0, :cond_62

    invoke-virtual {p0}, Ljava/lang/String;->isEmpty()Z

    move-result p1

    if-nez p1, :cond_62

    new-instance p1, Ljava/lang/StringBuilder;

    const-string p2, "."

    invoke-direct {p1, p2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {p1, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {p1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    return-object p0

    :cond_62
    const-string p0, ".img"

    return-object p0
.end method


# virtual methods
.method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;
    .registers 6

    const/4 v0, 0x0

    if-eqz p2, :cond_ret_null

    :try_start_0
    array-length v1, p2

    if-eqz v1, :cond_ret_null

    invoke-virtual {p1}, Lcom/adobe/fre/FREContext;->getActivity()Landroid/app/Activity;

    move-result-object v1

    if-nez v1, :cond_ok

    return-object v0

    :cond_ok
    const/4 v2, 0x0

    aget-object p2, p2, v2

    invoke-virtual {p2}, Lcom/adobe/fre/FREObject;->getAsString()Ljava/lang/String;

    move-result-object p2

    invoke-static {v1, p2}, Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->resolveContentUriToPath(Landroid/app/Activity;Ljava/lang/String;)Ljava/lang/String;

    move-result-object p2

    if-nez p2, :cond_wrap

    return-object v0

    :cond_wrap
    invoke-static {p2}, Lcom/adobe/fre/FREObject;->newObject(Ljava/lang/String;)Lcom/adobe/fre/FREObject;

    move-result-object p2
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    return-object p2

    :catch_0
    :cond_ret_null
    return-object v0
.end method"""
    return header_and_ctor + methods


def patch_send_invoke_content_uri_smali(smali_text: str) -> str:
    """Resolve content:// invoke data to a cache file:// URI before AIR dispatches InvokeEvent."""
    if "Lcom/adobe/air/AndroidActivityWrapper;" not in smali_text:
        raise SystemExit("AndroidActivityWrapper class header not found")
    method = re.search(
        r"(?ms)^\.method public SendInvokeEvent\(\)V\n"
        r"(?P<body>.*?)"
        r"^\.end method$",
        smali_text,
    )
    if not method:
        raise SystemExit("AndroidActivityWrapper.SendInvokeEvent() not found")

    body = method.group("body")
    if "Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->resolveContentUriToFileUri(" in body:
        return smali_text

    target = re.search(
        r"(?ms)"
        r"    if-eqz v1, :(?P<null_lbl>\w+)\s+"
        r"const/4 v2, 0x1\s+"
        r"goto :(?P<done_lbl>\w+)",
        body,
    )
    if not target:
        raise SystemExit("SendInvokeEvent() dispatch check not found")

    injection = (
        "    iget-object v2, p0, Lcom/adobe/air/AndroidActivityWrapper;->m_activity:Landroid/app/Activity;\n\n"
        "    invoke-static {v2, v1}, Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->"
        "resolveContentUriToFileUri(Landroid/app/Activity;Ljava/lang/String;)Ljava/lang/String;\n\n"
        "    move-result-object v1\n\n"
    )
    patched_body = body[:target.start()] + injection + body[target.start():]
    patched_method = ".method public SendInvokeEvent()V\n" + patched_body + ".end method"
    return smali_text[:method.start()] + patched_method + smali_text[method.end():]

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
        "--orientation-mode",
        choices=ORIENTATION_MODES,
        default="auto",
        help="auto (default) applies sensor-landscape only when application.xml has <aspectRatio>landscape</aspectRatio>",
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
    if args.orientation_mode == "sensor-landscape":
        apply_sensor_landscape = True
    elif args.orientation_mode == "preserve":
        apply_sensor_landscape = False
    else:
        apply_sensor_landscape = bundle_uses_landscape_aspect_ratio(payload)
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
        fixed_activity_wrapper = patch_send_invoke_content_uri_smali(fixed_activity_wrapper)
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
        orientation_manager = tree / ORIENTATION_MANAGER
        if not orientation_manager.is_file():
            raise SystemExit(f"{ORIENTATION_MANAGER} not found in {dex_patch['entry']}")
        original_orientation_manager = orientation_manager.read_text()
        if apply_sensor_landscape:
            fixed_orientation_bridge = patch_requested_orientation_smali(original_orientation_bridge)
            fixed_orientation_manager = patch_orientation_manager_smali(original_orientation_manager)
        else:
            sensor_landscape_marker = f"const/4 p2, 0x{SCREEN_ORIENTATION_SENSOR_LANDSCAPE:x}"
            if sensor_landscape_marker in original_orientation_bridge or sensor_landscape_marker in original_orientation_manager:
                shell_dex_file = work / f"shell-{dex_patch['entry']}"
                shell_dex_file.write_bytes(shell_dex)
                shell_tree = work / "smali-shell"
                disassemble(baksmali, shell_dex_file, shell_tree)
                shell_bridge = shell_tree / ORIENTATION_BRIDGE
                shell_manager = shell_tree / ORIENTATION_MANAGER
                if not shell_bridge.is_file() or not shell_manager.is_file():
                    raise SystemExit("orientation classes not found in shell DEX")
                fixed_orientation_bridge = shell_bridge.read_text()
                fixed_orientation_manager = shell_manager.read_text()
            else:
                fixed_orientation_bridge = original_orientation_bridge
                fixed_orientation_manager = original_orientation_manager
        orientation_bridge.write_text(fixed_orientation_bridge)
        orientation_manager.write_text(fixed_orientation_manager)
        mail_copy_file = tree / MAIL_COPY_FILE
        if not mail_copy_file.is_file():
            raise SystemExit(f"{MAIL_COPY_FILE} not found in {dex_patch['entry']}")
        original_mail_copy_file = mail_copy_file.read_text()
        fixed_mail_copy_file = patch_mail_copy_file_smali(original_mail_copy_file)
        mail_copy_file.write_text(fixed_mail_copy_file)
        mail_save_file = tree / MAIL_SAVE_FILE
        if not mail_save_file.is_file():
            raise SystemExit(f"{MAIL_SAVE_FILE} not found in {dex_patch['entry']}")
        original_mail_save_file = mail_save_file.read_text()
        fixed_mail_save_file = patch_mail_save_file_smali(original_mail_save_file)
        mail_save_file.write_text(fixed_mail_save_file)
        mail_send_mail = tree / MAIL_SEND_MAIL
        if not mail_send_mail.is_file():
            raise SystemExit(f"{MAIL_SEND_MAIL} not found in {dex_patch['entry']}")
        original_mail_send_mail = mail_send_mail.read_text()
        fixed_mail_send_mail = patch_mail_send_mail_smali(original_mail_send_mail)
        mail_send_mail.write_text(fixed_mail_send_mail)
        resolve_content_uri = tree / RESOLVE_CONTENT_URI
        if not resolve_content_uri.is_file():
            raise SystemExit(f"{RESOLVE_CONTENT_URI} not found in {dex_patch['entry']}")
        original_resolve_content_uri = resolve_content_uri.read_text()
        fixed_resolve_content_uri = patch_resolve_image_content_uri_smali(original_resolve_content_uri)
        resolve_content_uri.write_text(fixed_resolve_content_uri)

        if (
            fixed_surface == original_text
            and fixed_fullscreen == original_fullscreen
            and fixed_runtime_check == original_runtime_check
            and fixed_activity_wrapper == original_activity_wrapper
            and fixed_activity_insets == original_activity_insets
            and fixed_orientation_bridge == original_orientation_bridge
            and fixed_orientation_manager == original_orientation_manager
            and fixed_mail_copy_file == original_mail_copy_file
            and fixed_mail_save_file == original_mail_save_file
            and fixed_mail_send_mail == original_mail_send_mail
            and fixed_resolve_content_uri == original_resolve_content_uri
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
            if patch_send_invoke_content_uri_smali((check_tree / ACTIVITY_WRAPPER).read_text()) != (check_tree / ACTIVITY_WRAPPER).read_text():
                raise SystemExit("re-assembled DEX still needs the SendInvokeEvent content:// fix")
            if patch_window_insets_panning_smali((check_tree / ACTIVITY_WRAPPER_INSETS).read_text()) != (check_tree / ACTIVITY_WRAPPER_INSETS).read_text():
                raise SystemExit("re-assembled DEX still needs the window insets panning fix")
            if apply_sensor_landscape:
                if patch_requested_orientation_smali((check_tree / ORIENTATION_BRIDGE).read_text()) != (check_tree / ORIENTATION_BRIDGE).read_text():
                    raise SystemExit("re-assembled DEX still needs the orientation bridge fix")
                if patch_orientation_manager_smali((check_tree / ORIENTATION_MANAGER).read_text()) != (check_tree / ORIENTATION_MANAGER).read_text():
                    raise SystemExit("re-assembled DEX still needs the orientation manager fix")
            else:
                sensor_landscape_marker = f"const/4 p2, 0x{SCREEN_ORIENTATION_SENSOR_LANDSCAPE:x}"
                if sensor_landscape_marker in (check_tree / ORIENTATION_BRIDGE).read_text():
                    raise SystemExit("re-assembled DEX still forces sensor-landscape in orientation bridge")
                if sensor_landscape_marker in (check_tree / ORIENTATION_MANAGER).read_text():
                    raise SystemExit("re-assembled DEX still forces sensor-landscape in orientation manager")
            if patch_mail_copy_file_smali((check_tree / MAIL_COPY_FILE).read_text()) != (check_tree / MAIL_COPY_FILE).read_text():
                raise SystemExit("re-assembled DEX still needs the FnCopyFile fix")
            if patch_mail_save_file_smali((check_tree / MAIL_SAVE_FILE).read_text()) != (check_tree / MAIL_SAVE_FILE).read_text():
                raise SystemExit("re-assembled DEX still needs the FnSaveFile fix")
            if patch_mail_send_mail_smali((check_tree / MAIL_SEND_MAIL).read_text()) != (check_tree / MAIL_SEND_MAIL).read_text():
                raise SystemExit("re-assembled DEX still needs the FnSendMail fix")
            if patch_resolve_image_content_uri_smali((check_tree / RESOLVE_CONTENT_URI).read_text()) != (check_tree / RESOLVE_CONTENT_URI).read_text():
                raise SystemExit("re-assembled DEX still needs the FnResolveImageContentURI fix")
            intended = {
                SURFACE_VIEW,
                FULLSCREEN_RUNNABLE,
                AIR_RUNTIME_CHECK,
                ACTIVITY_WRAPPER,
                ACTIVITY_WRAPPER_INSETS,
                ORIENTATION_BRIDGE,
                ORIENTATION_MANAGER,
                MAIL_COPY_FILE,
                MAIL_SAVE_FILE,
                MAIL_SEND_MAIL,
                RESOLVE_CONTENT_URI,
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
    orientation_note = (
        " and sensor-landscape orientation fixes"
        if apply_sensor_landscape
        else " fixes (portrait orientation preserved)"
    )
    print(f"  surfaceChanged, fullscreen, cutout mode, edge-to-edge, HideSystemUI, clearFullScreen, window-insets panning{orientation_note}: applied in AIR DEX")


if __name__ == "__main__":
    sys.exit(main())
