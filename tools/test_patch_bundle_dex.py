import io
import pathlib
import re
import sys
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from encrypt_bundle import decrypt_bytes
from patch_bundle_dex import (
    APP_DESCRIPTOR_SHELL_ENTRY,
    bundle_uses_landscape_aspect_ratio,
    patch_clear_fullscreen_smali,
    patch_cutout_mode_smali,
    patch_edge_to_edge_smali,
    patch_fullscreen_smali,
    patch_hide_system_ui_smali,
    patch_mail_copy_file_smali,
    patch_mail_save_file_smali,
    patch_mail_send_mail_smali,
    patch_orientation_manager_smali,
    patch_requested_orientation_smali,
    patch_resolve_image_content_uri_smali,
    patch_send_invoke_content_uri_smali,
    patch_surface_changed_smali,
    patch_window_insets_panning_smali,
)


WINDOW_INSETS_SNIPPET = """\
.class Lcom/adobe/air/AndroidActivityWrapper$4;
.super Ljava/lang/Object;
.source "AndroidActivityWrapper.java"

# interfaces
.implements Landroid/view/View$OnApplyWindowInsetsListener;


.method constructor <init>(Lcom/adobe/air/AndroidActivityWrapper;)V
    .registers 2

    iput-object p1, p0, Lcom/adobe/air/AndroidActivityWrapper$4;->this$0:Lcom/adobe/air/AndroidActivityWrapper;

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method


.method public onApplyWindowInsets(Landroid/view/View;Landroid/view/WindowInsets;)Landroid/view/WindowInsets;
    .registers 6

    .line 1187
    invoke-static {}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$2()I

    move-result p1

    invoke-static {p2, p1}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m(Landroid/view/WindowInsets;I)Landroid/graphics/Insets;

    move-result-object p1

    .line 1188
    invoke-static {}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$3()I

    move-result v0

    invoke-static {p2, v0}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m(Landroid/view/WindowInsets;I)Landroid/graphics/Insets;

    move-result-object v0

    .line 1189
    invoke-static {p1}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$3(Landroid/graphics/Insets;)I

    move-result p1

    invoke-static {v0}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$3(Landroid/graphics/Insets;)I

    move-result v0

    invoke-static {p1, v0}, Ljava/lang/Math;->max(II)I

    move-result p1

    .line 1192
    new-instance v0, Lcom/adobe/air/PanEventData;

    iget-object v1, p0, Lcom/adobe/air/AndroidActivityWrapper$4;->this$0:Lcom/adobe/air/AndroidActivityWrapper;

    invoke-static {v1}, Lcom/adobe/air/AndroidActivityWrapper;->access$600(Lcom/adobe/air/AndroidActivityWrapper;)Lcom/adobe/air/AIRWindowSurfaceView;

    move-result-object v1

    iget-object v2, p0, Lcom/adobe/air/AndroidActivityWrapper$4;->this$0:Lcom/adobe/air/AndroidActivityWrapper;

    invoke-static {v2}, Lcom/adobe/air/AndroidActivityWrapper;->access$600(Lcom/adobe/air/AndroidActivityWrapper;)Lcom/adobe/air/AIRWindowSurfaceView;

    move-result-object v2

    invoke-virtual {v2}, Lcom/adobe/air/AIRWindowSurfaceView;->currentOrientation()I

    move-result v2

    invoke-direct {v0, v1, v2, p1}, Lcom/adobe/air/PanEventData;-><init>(Lcom/adobe/air/AIRWindowSurfaceView;II)V

    const/4 p1, 0x0

    const/4 v1, 0x0

    invoke-static {v1, v0, p1}, Lcom/adobe/air/Entrypoints;->registerPanningCallback(ILcom/adobe/air/PanEventData;Landroid/os/Handler;)Z

    return-object p2
.end method
"""

FULLSCREEN_SNIPPET = """\
.class Lcom/adobe/air/AIRWindowSurfaceView$4;
.super Ljava/lang/Object;

.method public run()V
    .registers 4

    sget-object v1, Landroid/os/Build;->MANUFACTURER:Ljava/lang/String;

    const-string v2, "samsung"

    invoke-virtual {v1, v2}, Ljava/lang/String;->equalsIgnoreCase(Ljava/lang/String;)Z

    move-result v1

    if-eqz v1, :cond_56

    :cond_56
    const/16 v1, 0x400

    invoke-virtual {v0, v1, v1}, Landroid/view/Window;->setFlags(II)V

    return-void
.end method
"""

CUTOUT_SNIPPET = """\
.class public Lcom/harman/services/AIRRuntimeCheck;
.super Ljava/lang/Object;

.method public static displayCutoutMode()Ljava/lang/String;
    .registers 1

    sget-object v0, Lcom/harman/services/AIRRuntimeCheck;->m_displayCutoutMode:Ljava/lang/String;

    return-object v0
.end method
"""

SURFACE_CHANGED_SNIPPET = """\
.class public Lcom/adobe/air/AIRWindowSurfaceView;
.super Landroid/view/SurfaceView;

.method public surfaceChanged(Landroid/view/SurfaceHolder;III)V
    .registers 12

    iget v0, p0, Lcom/adobe/air/AIRWindowSurfaceView;->mHt:I

    if-ge p4, v0, :cond_normal

    if-nez p4, :cond_zero

    goto/16 :cond_normal

    :cond_zero
    sub-int/2addr v0, p4

    const/4 v1, 0x1

    iput-boolean v1, p0, Lcom/adobe/air/AIRWindowSurfaceView;->mSurfaceChangedForSoftKeyboard:Z

    return-void

    :cond_normal
    return-void
.end method
"""

ON_ATTACHED_TO_WINDOW_SNIPPET = """\
.class public Lcom/adobe/air/AndroidActivityWrapper;
.super Ljava/lang/Object;

.method public onAttachedToWindow()V
    .registers 8

    .line 2591
    invoke-static {}, Lcom/harman/services/AIRRuntimeCheck;->runtimeStartupChecks()V

    .line 2593
    iget-object v0, p0, Lcom/adobe/air/AndroidActivityWrapper;->m_activity:Landroid/app/Activity;

    if-eqz v0, :cond_c

    invoke-virtual {v0}, Landroid/app/Activity;->getWindow()Landroid/view/Window;

    move-result-object v0

    goto :goto_d

    :cond_c
    const/4 v0, 0x0

    .line 2594
    :goto_d
    invoke-static {}, Lcom/harman/services/AIRRuntimeCheck;->orientationAnimation()Ljava/lang/String;

    move-result-object v1

    .line 2595
    sget v2, Landroid/os/Build$VERSION;->SDK_INT:I

    const/16 v3, 0x1c

    const/4 v4, 0x2

    if-le v2, v3, :cond_2d

    if-eqz v0, :cond_2d

    if-eqz v1, :cond_2d

    const-string v2, "none"

    .line 2597
    invoke-virtual {v1, v2}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-eqz v1, :cond_2d

    .line 2600
    invoke-virtual {v0}, Landroid/view/Window;->getAttributes()Landroid/view/WindowManager$LayoutParams;

    move-result-object v1

    .line 2601
    iput v4, v1, Landroid/view/WindowManager$LayoutParams;->rotationAnimation:I

    .line 2602
    invoke-virtual {v0, v1}, Landroid/view/Window;->setAttributes(Landroid/view/WindowManager$LayoutParams;)V

    .line 2604
    :cond_2d
    invoke-static {}, Lcom/harman/services/AIRRuntimeCheck;->displayCutoutMode()Ljava/lang/String;

    move-result-object v1

    .line 2605
    sget v2, Landroid/os/Build$VERSION;->SDK_INT:I

    if-le v2, v3, :cond_79

    if-eqz v0, :cond_79

    if-eqz v1, :cond_79

    .line 2621
    :pswitch_6f
    invoke-virtual {v0}, Landroid/view/Window;->getAttributes()Landroid/view/WindowManager$LayoutParams;

    move-result-object v1

    .line 2622
    invoke-static {v1, v4}, Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m(Landroid/view/WindowManager$LayoutParams;I)V

    .line 2623
    invoke-virtual {v0, v1}, Landroid/view/Window;->setAttributes(Landroid/view/WindowManager$LayoutParams;)V

    :cond_79
    return-void

    :sswitch_data_7a
    .sparse-switch
        -0x54506df1 -> :sswitch_5d
        0x63dca8c -> :sswitch_52
        0x5be1433a -> :sswitch_47
    .end sparse-switch

    :pswitch_data_88
    .packed-switch 0x0
        :pswitch_6e
        :pswitch_6f
        :pswitch_6c
    .end packed-switch
.end method
"""

HIDE_SYSTEM_UI_SNIPPET = """\
.class public Lcom/adobe/air/AIRWindowSurfaceView;
.super Landroid/view/SurfaceView;

.method private HideSystemUI()V
    .registers 2

    .line 1481
    invoke-static {}, Lcom/adobe/air/AIRWindowSurfaceView;->supportsSystemUiVisibilityAPI()Z

    move-result v0

    if-nez v0, :cond_7

    return-void

    .line 1483
    :cond_7
    invoke-direct {p0}, Lcom/adobe/air/AIRWindowSurfaceView;->DoSetOnSystemUiVisibilityChangeListener()V

    .line 1484
    invoke-static {}, Lcom/adobe/air/AIRWindowSurfaceView;->supportsSystemUiFlags()Z

    const/16 v0, 0x1707

    .line 1488
    invoke-virtual {p0, v0}, Landroid/view/View;->setSystemUiVisibility(I)V

    return-void
.end method
"""

CLEAR_FULLSCREEN_SNIPPET = """\
.class public Lcom/adobe/air/AIRWindowSurfaceView;
.super Landroid/view/SurfaceView;

.method public clearFullScreen()V
    .registers 3

    .line 1564
    iget-object v0, p0, Lcom/adobe/air/AIRWindowSurfaceView;->mActivityWrapper:Lcom/adobe/air/AndroidActivityWrapper;

    invoke-virtual {v0}, Lcom/adobe/air/AndroidActivityWrapper;->getActivity()Landroid/app/Activity;

    move-result-object v0

    if-eqz v0, :cond_10

    .line 1566
    new-instance v1, Lcom/adobe/air/AIRWindowSurfaceView$5;

    invoke-direct {v1, p0, p0, v0}, Lcom/adobe/air/AIRWindowSurfaceView$5;-><init>(Lcom/adobe/air/AIRWindowSurfaceView;Landroid/view/View;Landroid/app/Activity;)V

    invoke-virtual {v0, v1}, Landroid/app/Activity;->runOnUiThread(Ljava/lang/Runnable;)V

    :cond_10
    return-void
.end method
"""
ORIENTATION_BRIDGE_SNIPPET = """\
.class public Lcom/adobe/ttpixel/extension/utils/FnSetRequestedOrientation;
.super Ljava/lang/Object;

.implements Lcom/adobe/fre/FREFunction;


.method public constructor <init>()V
    .registers 1

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method


.method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;
    .registers 4

    :try_start_0
    invoke-virtual {p1}, Lcom/adobe/fre/FREContext;->getActivity()Landroid/app/Activity;

    move-result-object p1

    const/4 v0, 0x0

    aget-object p2, p2, v0

    invoke-virtual {p2}, Lcom/adobe/fre/FREObject;->getAsInt()I

    move-result p2

    invoke-virtual {p1, p2}, Landroid/app/Activity;->setRequestedOrientation(I)V
    :try_end_e
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_e} :catch_f

    goto :goto_13

    :catch_f
    move-exception p1

    invoke-virtual {p1}, Ljava/lang/Exception;->printStackTrace()V

    :goto_13
    const/4 p1, 0x0

    return-object p1
.end method
"""


ORIENTATION_MANAGER_SNIPPET = """\
.class public Lcom/adobe/air/OrientationManager;
.super Ljava/lang/Object;

.method public setRequestedOrientationByReflection(Landroid/app/Activity;I)V
    .registers 9

    .line 854
    iget-object v0, p0, Lcom/adobe/air/OrientationManager;->methodSetRequestedOrientation:Ljava/lang/reflect/Method;

    const-string v0, "android.app.Activity"

    return-void
.end method

.method public other()V
    .registers 1

    return-void
.end method
"""


class PatchBundleDexTest(unittest.TestCase):
    def test_patch_orientation_manager_smali_forces_sensor_landscape(self) -> None:
        patched = patch_orientation_manager_smali(ORIENTATION_MANAGER_SNIPPET)
        method = patched.split(".method public other", 1)[0]
        self.assertIn(".registers 9", method)
        self.assertIn("const/4 p2, 0x6", method)
        self.assertNotIn("const/4 p2, 0x6", patched.split(".method public other", 1)[1])
        self.assertEqual(patched, patch_orientation_manager_smali(patched))

    def test_patch_orientation_manager_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_orientation_manager_smali(".class public Lcom/adobe/air/OrientationManager;\n")
        with self.assertRaises(SystemExit):
            patch_orientation_manager_smali(
                ".method public setRequestedOrientationByReflection(Landroid/app/Activity;I)V\n"
                "    .registers 2\n"
                "    return-void\n"
                ".end method\n"
            )

    def test_patch_requested_orientation_smali_forces_sensor_landscape(self) -> None:
        patched = patch_requested_orientation_smali(ORIENTATION_BRIDGE_SNIPPET)
        self.assertIn("const/4 p2, 0x6", patched)
        self.assertNotIn("FREObject;->getAsInt()I", patched)
        self.assertIn("Landroid/app/Activity;->setRequestedOrientation(I)V", patched)
        self.assertEqual(patched, patch_requested_orientation_smali(patched))

    def test_patch_requested_orientation_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_requested_orientation_smali(".class Lcom/adobe/ttpixel/extension/utils/FnSetRequestedOrientation;\n")
        with self.assertRaises(SystemExit):
            patch_requested_orientation_smali(
                ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
                "    .registers 2\n"
                "    const/4 p2, 0x0\n"
                "    return-object p2\n"
                ".end method\n"
            )
    def test_patch_window_insets_panning_smali_gates_on_ime_only(self) -> None:
        patched = patch_window_insets_panning_smali(WINDOW_INSETS_SNIPPET)
        self.assertIn(".registers 6", patched)
        self.assertNotIn("m$3()I", patched)
        self.assertNotIn("Ljava/lang/Math;->max(II)I", patched)

        order_markers = [
            "Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$2()I",
            "Lcom/adobe/air/AIRFileUtils$$ExternalSyntheticApiModelOutline0;->m$3(Landroid/graphics/Insets;)I",
            "move-result p1",
            "if-lez p1, :pscc_no_ime_pan",
            "Lcom/adobe/air/PanEventData;-><init>(Lcom/adobe/air/AIRWindowSurfaceView;II)V",
            "const/4 p1, 0x0",
            ":pscc_no_ime_pan",
            "return-object p2",
        ]
        pos = -1
        for marker in order_markers:
            next_pos = patched.find(marker, pos + 1)
            self.assertNotEqual(next_pos, -1, f"missing or out-of-order marker: {marker}")
            pos = next_pos
        self.assertRegex(patched, r":pscc_no_ime_pan\s+return-object p2")

        # Idempotent on direct re-run and after baksmali renames the label to a numeric cond_28.
        self.assertEqual(patched, patch_window_insets_panning_smali(patched))
        renumbered = patched.replace(":pscc_no_ime_pan", ":cond_28")
        self.assertEqual(renumbered, patch_window_insets_panning_smali(renumbered))

    def test_patch_window_insets_panning_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_window_insets_panning_smali(".class Lcom/adobe/air/AndroidActivityWrapper$4;\n")
        with self.assertRaises(SystemExit):
            patch_window_insets_panning_smali(
                ".method public onApplyWindowInsets(Landroid/view/View;Landroid/view/WindowInsets;)Landroid/view/WindowInsets;\n"
                "    .registers 6\n"
                "    return-object p2\n"
                ".end method\n"
            )
        patched = patch_window_insets_panning_smali(WINDOW_INSETS_SNIPPET)
        mismatched_label = patched.replace(":pscc_no_ime_pan\n    return-object p2", ":other_label\n    return-object p2")
        with self.assertRaises(SystemExit):
            patch_window_insets_panning_smali(mismatched_label)

    def test_patch_fullscreen_smali(self) -> None:
        patched = patch_fullscreen_smali(FULLSCREEN_SNIPPET)
        self.assertIn("const/16 v1, 0x400", patched)
        self.assertIn("Landroid/view/Window;->setFlags(II)V", patched)
        self.assertNotIn("Landroid/os/Build;->MANUFACTURER", patched)
        self.assertEqual(patched, patch_fullscreen_smali(patched))

    def test_patch_fullscreen_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_fullscreen_smali(".class Lcom/adobe/air/AIRWindowSurfaceView$4;\n")
        with self.assertRaises(SystemExit):
            patch_fullscreen_smali(".method public run()V\n    .registers 1\n    return-void\n.end method\n")

    def test_patch_cutout_mode_smali(self) -> None:
        patched = patch_cutout_mode_smali(CUTOUT_SNIPPET)
        self.assertIn('const-string v0, "shortEdges"', patched)
        self.assertNotIn("m_displayCutoutMode", patched)
        self.assertEqual(patched, patch_cutout_mode_smali(patched))

    def test_patch_cutout_mode_never(self) -> None:
        patched = patch_cutout_mode_smali(CUTOUT_SNIPPET, "never")
        self.assertIn('const-string v0, "never"', patched)
        self.assertNotIn("shortEdges", patched)
        self.assertNotIn("m_displayCutoutMode", patched)
        self.assertEqual(patched, patch_cutout_mode_smali(patched, "never"))

    def test_patch_cutout_mode_never_rewrites_short_edges_getter(self) -> None:
        short_edges = patch_cutout_mode_smali(CUTOUT_SNIPPET)
        self.assertIn('const-string v0, "shortEdges"', short_edges)
        never = patch_cutout_mode_smali(short_edges, "never")
        self.assertIn('const-string v0, "never"', never)
        self.assertNotIn("shortEdges", never)
        self.assertEqual(short_edges, patch_cutout_mode_smali(never))

    def test_patch_cutout_mode_rejects_unknown_mode(self) -> None:
        with self.assertRaises(SystemExit):
            patch_cutout_mode_smali(CUTOUT_SNIPPET, "always")

    def test_patch_cutout_mode_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_cutout_mode_smali(".class public Lcom/harman/services/AIRRuntimeCheck;\n")
        with self.assertRaises(SystemExit):
            patch_cutout_mode_smali(
                ".method public static displayCutoutMode()Ljava/lang/String;\n"
                "    .registers 1\n"
                "    const/4 v0, 0x0\n"
                "    return-object v0\n"
                ".end method\n"
            )

    def test_patch_surface_changed_smali(self) -> None:
        patched = patch_surface_changed_smali(SURFACE_CHANGED_SNIPPET)
        self.assertIn(".registers 14", patched)
        self.assertIn("->getRootWindowInsets()", patched)
        self.assertIn(":pscc_ime_absent", patched)
        self.assertEqual(patched, patch_surface_changed_smali(patched))

    def test_patch_surface_changed_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_surface_changed_smali(".class public Lcom/adobe/air/AIRWindowSurfaceView;\n")
        with self.assertRaises(SystemExit):
            patch_surface_changed_smali(
                ".method public surfaceChanged(Landroid/view/SurfaceHolder;III)V\n"
                "    .registers 5\n"
                "    return-void\n"
                ".end method\n"
            )

    def test_patch_edge_to_edge_smali(self) -> None:
        patched = patch_edge_to_edge_smali(ON_ATTACHED_TO_WINDOW_SNIPPET)
        self.assertIn(".registers 8", patched)

        order_markers = [
            "if-eqz v0, :cond_79",
            "invoke-virtual {v0, v1}, Landroid/view/Window;->setAttributes(Landroid/view/WindowManager$LayoutParams;)V",
            "const/16 v1, 0x400",
            "invoke-virtual {v0, v1, v1}, Landroid/view/Window;->setFlags(II)V",
            "sget v1, Landroid/os/Build$VERSION;->SDK_INT:I",
            "const/16 v2, 0x1e",
            "if-lt v1, v2, :pscc_fs_done",
            "const/4 v1, 0x0",
            "invoke-virtual {v0, v1}, Landroid/view/Window;->setDecorFitsSystemWindows(Z)V",
            "invoke-virtual {v0}, Landroid/view/Window;->getInsetsController()Landroid/view/WindowInsetsController;",
            "move-result-object v1",
            "if-eqz v1, :pscc_fs_done",
            "const/4 v2, 0x2",
            "invoke-interface {v1, v2}, Landroid/view/WindowInsetsController;->setSystemBarsBehavior(I)V",
            "invoke-static {}, Landroid/view/WindowInsets$Type;->statusBars()I",
            "invoke-static {}, Landroid/view/WindowInsets$Type;->navigationBars()I",
            "or-int/2addr v2, v3",
            "invoke-interface {v1, v2}, Landroid/view/WindowInsetsController;->hide(I)V",
            ":pscc_fs_done",
            ":cond_79",
            "return-void",
        ]
        pos = -1
        for marker in order_markers:
            next_pos = patched.find(marker, pos + 1)
            self.assertNotEqual(next_pos, -1, f"missing or out-of-order marker: {marker}")
            pos = next_pos

        self.assertEqual(patched.count("setFlags(II)V"), 1)
        self.assertEqual(patched, patch_edge_to_edge_smali(patched))
        renumbered = patched.replace(":pscc_fs_done\n    :cond_79", ":cond_79").replace(":pscc_fs_done", ":cond_79")
        self.assertEqual(renumbered, patch_edge_to_edge_smali(renumbered))

    def test_patch_edge_to_edge_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_edge_to_edge_smali(".class public Lcom/adobe/air/AndroidActivityWrapper;\n")
        with self.assertRaises(SystemExit):
            patch_edge_to_edge_smali(
                ".method public onAttachedToWindow()V\n"
                "    .registers 8\n"
                "    return-void\n"
                ".end method\n"
            )
        with self.assertRaises(SystemExit):
            patch_edge_to_edge_smali(
                ON_ATTACHED_TO_WINDOW_SNIPPET.replace(".registers 8", ".registers 4")
            )
        patched = patch_edge_to_edge_smali(ON_ATTACHED_TO_WINDOW_SNIPPET)
        with self.assertRaises(SystemExit):
            patch_edge_to_edge_smali(patched.replace(".registers 8", ".registers 4"))
        with self.assertRaises(SystemExit):
            patch_edge_to_edge_smali(patched.replace("if-eqz v1, :pscc_fs_done", "if-eqz v1, :other_lbl"))
        with self.assertRaises(SystemExit):
            patch_edge_to_edge_smali(
                ON_ATTACHED_TO_WINDOW_SNIPPET.replace("displayCutoutMode()Ljava/lang/String;", "otherMode()Ljava/lang/String;")
            )

    def test_patch_hide_system_ui_smali(self) -> None:
        patched = patch_hide_system_ui_smali(HIDE_SYSTEM_UI_SNIPPET)
        self.assertIn(".registers 4", patched)

        order_markers = [
            "sget v0, Landroid/os/Build$VERSION;->SDK_INT:I",
            "const/16 v1, 0x1e",
            "if-lt v0, v1, :pscc_legacy_ui",
            "invoke-virtual {p0}, Landroid/view/View;->getWindowInsetsController()Landroid/view/WindowInsetsController;",
            "move-result-object v0",
            "if-eqz v0, :pscc_legacy_ui",
            "const/4 v1, 0x2",
            "invoke-interface {v0, v1}, Landroid/view/WindowInsetsController;->setSystemBarsBehavior(I)V",
            "invoke-static {}, Landroid/view/WindowInsets$Type;->statusBars()I",
            "invoke-static {}, Landroid/view/WindowInsets$Type;->navigationBars()I",
            "or-int/2addr v1, v2",
            "invoke-interface {v0, v1}, Landroid/view/WindowInsetsController;->hide(I)V",
            "return-void",
            ":pscc_legacy_ui",
            "const/16 v0, 0x1707",
            "invoke-virtual {p0, v0}, Landroid/view/View;->setSystemUiVisibility(I)V",
            "return-void",
        ]
        pos = -1
        for marker in order_markers:
            next_pos = patched.find(marker, pos + 1)
            self.assertNotEqual(next_pos, -1, f"missing or out-of-order marker: {marker}")
            pos = next_pos

        self.assertEqual(patched, patch_hide_system_ui_smali(patched))
        renumbered = patched.replace(":pscc_legacy_ui", ":cond_12")
        self.assertEqual(renumbered, patch_hide_system_ui_smali(renumbered))

    def test_patch_hide_system_ui_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_hide_system_ui_smali(".class public Lcom/adobe/air/AIRWindowSurfaceView;\n")
        with self.assertRaises(SystemExit):
            patch_hide_system_ui_smali(
                ".method private HideSystemUI()V\n"
                "    .registers 2\n"
                "    return-void\n"
                ".end method\n"
            )
        patched = patch_hide_system_ui_smali(HIDE_SYSTEM_UI_SNIPPET)
        with self.assertRaises(SystemExit):
            patch_hide_system_ui_smali(patched.replace("if-eqz v0, :pscc_legacy_ui", "if-eqz v0, :other_lbl"))
        with self.assertRaises(SystemExit):
            patch_hide_system_ui_smali(patched.replace(".registers 4", ".registers 3"))

    def test_patch_clear_fullscreen_smali(self) -> None:
        patched = patch_clear_fullscreen_smali(CLEAR_FULLSCREEN_SNIPPET)
        self.assertIn(".registers 1", patched)
        self.assertNotIn("AIRWindowSurfaceView$5", patched)
        self.assertNotIn("runOnUiThread", patched)
        self.assertRegex(patched, r"\.method public clearFullScreen\(\)V\s+\.registers 1\s+return-void\s+\.end method")
        self.assertEqual(patched, patch_clear_fullscreen_smali(patched))

    def test_patch_clear_fullscreen_smali_rejects_unexpected(self) -> None:
        with self.assertRaises(SystemExit):
            patch_clear_fullscreen_smali(".class public Lcom/adobe/air/AIRWindowSurfaceView;\n")
        with self.assertRaises(SystemExit):
            patch_clear_fullscreen_smali(
                ".method public clearFullScreen()V\n"
                "    .registers 2\n"
                "    const/4 v0, 0x0\n"
                "    return-void\n"
                ".end method\n"
            )

    def test_all_seven_patches_compose_and_stay_idempotent(self) -> None:
        combined_surface = (
            SURFACE_CHANGED_SNIPPET
            + "\n"
            + HIDE_SYSTEM_UI_SNIPPET.split(".super Landroid/view/SurfaceView;\n\n", 1)[1]
            + "\n"
            + CLEAR_FULLSCREEN_SNIPPET.split(".super Landroid/view/SurfaceView;\n\n", 1)[1]
        )

        def apply_surface_patches(text: str) -> str:
            text = patch_surface_changed_smali(text)
            text = patch_hide_system_ui_smali(text)
            return patch_clear_fullscreen_smali(text)

        surface_1 = apply_surface_patches(combined_surface)
        fullscreen_1 = patch_fullscreen_smali(FULLSCREEN_SNIPPET)
        cutout_1 = patch_cutout_mode_smali(CUTOUT_SNIPPET)
        edge_1 = patch_edge_to_edge_smali(ON_ATTACHED_TO_WINDOW_SNIPPET)
        insets_1 = patch_window_insets_panning_smali(WINDOW_INSETS_SNIPPET)

        self.assertEqual(surface_1, apply_surface_patches(surface_1))
        self.assertEqual(fullscreen_1, patch_fullscreen_smali(fullscreen_1))
        self.assertEqual(cutout_1, patch_cutout_mode_smali(cutout_1))
        self.assertEqual(edge_1, patch_edge_to_edge_smali(edge_1))
        self.assertEqual(insets_1, patch_window_insets_panning_smali(insets_1))
        self.assertEqual(edge_1.count("setFlags(II)V"), 1)
        self.assertEqual(surface_1.count("getWindowInsetsController()"), 1)
        self.assertNotIn("AIRWindowSurfaceView$5", surface_1)

    def test_all_seven_patches_compose_under_never_and_stay_idempotent(self) -> None:
        combined_surface = (
            SURFACE_CHANGED_SNIPPET
            + "\n"
            + HIDE_SYSTEM_UI_SNIPPET.split(".super Landroid/view/SurfaceView;\n\n", 1)[1]
            + "\n"
            + CLEAR_FULLSCREEN_SNIPPET.split(".super Landroid/view/SurfaceView;\n\n", 1)[1]
        )

        def apply_surface_patches(text: str) -> str:
            text = patch_surface_changed_smali(text)
            text = patch_hide_system_ui_smali(text)
            return patch_clear_fullscreen_smali(text)

        surface_1 = apply_surface_patches(combined_surface)
        fullscreen_1 = patch_fullscreen_smali(FULLSCREEN_SNIPPET)
        cutout_1 = patch_cutout_mode_smali(CUTOUT_SNIPPET, "never")
        edge_1 = patch_edge_to_edge_smali(ON_ATTACHED_TO_WINDOW_SNIPPET)
        insets_1 = patch_window_insets_panning_smali(WINDOW_INSETS_SNIPPET)

        self.assertIn('const-string v0, "never"', cutout_1)
        self.assertEqual(surface_1, apply_surface_patches(surface_1))
        self.assertEqual(fullscreen_1, patch_fullscreen_smali(fullscreen_1))
        self.assertEqual(cutout_1, patch_cutout_mode_smali(cutout_1, "never"))
        self.assertEqual(edge_1, patch_edge_to_edge_smali(edge_1))
        self.assertEqual(insets_1, patch_window_insets_panning_smali(insets_1))

    def test_patch_mail_temp_dir_smali(self) -> None:
        copy_snippet = (
            ".class public Lcom/adobe/ttpixel/extension/mail/FnCopyFile;\n"
            ".super Ljava/lang/Object;\n\n"
            ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
            "    .registers 6\n\n"
            "    const/4 v1, 0x0\n\n"
            "    invoke-virtual {p1, v1}, Landroid/app/Activity;->getExternalFilesDir(Ljava/lang/String;)Ljava/io/File;\n\n"
            "    move-result-object p1\n\n"
            "    return-object v1\n"
            ".end method\n"
        )
        patched_copy = patch_mail_copy_file_smali(copy_snippet)
        self.assertIn("Landroid/app/Activity;->getCacheDir()Ljava/io/File;", patched_copy)
        self.assertNotIn("getExternalFilesDir", patched_copy)
        self.assertEqual(patched_copy, patch_mail_copy_file_smali(patched_copy))

        save_snippet = copy_snippet.replace("FnCopyFile", "FnSaveFile")
        patched_save = patch_mail_save_file_smali(save_snippet)
        self.assertIn("Landroid/app/Activity;->getCacheDir()Ljava/io/File;", patched_save)
        self.assertNotIn("getExternalFilesDir", patched_save)
        self.assertEqual(patched_save, patch_mail_save_file_smali(patched_save))

        with self.assertRaises(SystemExit):
            patch_mail_copy_file_smali(".class public Lcom/adobe/ttpixel/extension/mail/FnCopyFile;\n")
        with self.assertRaises(SystemExit):
            patch_mail_save_file_smali(
                ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
                "    .registers 1\n"
                "    const/4 v0, 0x0\n"
                "    return-object v0\n"
                ".end method\n"
            )

    def test_patch_mail_send_mail_smali(self) -> None:
        send_snippet = (
            ".class public Lcom/adobe/ttpixel/extension/mail/FnSendMail;\n"
            ".super Ljava/lang/Object;\n\n"
            ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
            "    .registers 15\n\n"
            "    invoke-static {v9}, Landroid/net/Uri;->fromFile(Ljava/io/File;)Landroid/net/Uri;\n\n"
            "    invoke-static {v7, v0}, Landroid/content/Intent;->createChooser(Landroid/content/Intent;Ljava/lang/CharSequence;)Landroid/content/Intent;\n\n"
            "    return-object v0\n"
            ".end method\n"
        )
        patched = patch_mail_send_mail_smali(send_snippet)
        self.assertIn("Lcom/adobe/air/CameraUIProvider;->getUriForFile(", patched)
        self.assertIn("Landroid/content/Intent;->setClipData(", patched)
        self.assertIn("Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;", patched)
        self.assertIn('const-string v8, ".provider"', patched)
        self.assertEqual(patched, patch_mail_send_mail_smali(patched))

        with self.assertRaises(SystemExit):
            patch_mail_send_mail_smali(".class public Lcom/adobe/ttpixel/extension/mail/FnSendMail;\n")
        with self.assertRaises(SystemExit):
            patch_mail_send_mail_smali(
                ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
                "    .registers 1\n"
                "    const/4 v0, 0x0\n"
                "    return-object v0\n"
                ".end method\n"
            )

    def test_patch_resolve_image_content_uri_smali(self) -> None:
        resolve_snippet = (
            ".class public final Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;\n"
            ".super Ljava/lang/Object;\n\n"
            ".method public constructor <init>()V\n"
            "    .registers 1\n"
            "    invoke-direct {p0}, Ljava/lang/Object;-><init>()V\n"
            "    return-void\n"
            ".end method\n\n"
            ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
            "    .registers 9\n\n"
            '    const-string v0, "."\n\n'
            '    const-string v4, "ttpixel-import-"\n\n'
            '    const-string v0, ".img"\n\n'
            "    return-object p1\n"
            ".end method\n"
        )
        patched = patch_resolve_image_content_uri_smali(resolve_snippet)
        self.assertIn("resolveContentUriToPath(", patched)
        self.assertIn("resolveContentUriToFileUri(", patched)
        self.assertIn("resolveExtension(", patched)
        self.assertIn("isPsdxFile(", patched)
        self.assertIn('".psdx"', patched)
        self.assertIn('"_display_name"', patched)
        self.assertEqual(patched, patch_resolve_image_content_uri_smali(patched))

        # Previously-patched smali (without resolveContentUriToFileUri) upgrades cleanly to the same output.
        legacy_patched = patched.replace("resolveContentUriToFileUri(", "legacyHelper(")
        self.assertEqual(patched, patch_resolve_image_content_uri_smali(legacy_patched))

        with self.assertRaises(SystemExit):
            patch_resolve_image_content_uri_smali(".class public final Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;\n")
        with self.assertRaises(SystemExit):
            patch_resolve_image_content_uri_smali(
                ".class public final Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;\n"
                ".method public call(Lcom/adobe/fre/FREContext;[Lcom/adobe/fre/FREObject;)Lcom/adobe/fre/FREObject;\n"
                "    .registers 1\n"
                "    const/4 v0, 0x0\n"
                "    return-object v0\n"
                ".end method\n"
            )

    def test_patch_send_invoke_content_uri_smali(self) -> None:
        invoke_snippet = (
            ".class public Lcom/adobe/air/AndroidActivityWrapper;\n"
            ".super Ljava/lang/Object;\n\n"
            ".method public SendInvokeEvent()V\n"
            "    .registers 7\n\n"
            "    if-eqz v1, :cond_5f\n\n"
            "    const/4 v2, 0x1\n\n"
            "    goto :goto_60\n\n"
            "    :cond_5f\n"
            "    const/4 v2, 0x0\n\n"
            "    :goto_60\n"
            "    return-void\n"
            ".end method\n"
        )
        patched = patch_send_invoke_content_uri_smali(invoke_snippet)
        self.assertIn(
            "Lcom/adobe/ttpixel/extension/utils/FnResolveImageContentURI;->resolveContentUriToFileUri(",
            patched,
        )
        self.assertIn("iget-object v2, p0, Lcom/adobe/air/AndroidActivityWrapper;->m_activity:Landroid/app/Activity;", patched)
        self.assertEqual(patched, patch_send_invoke_content_uri_smali(patched))

        with self.assertRaises(SystemExit):
            patch_send_invoke_content_uri_smali(".class public Lcom/adobe/air/AndroidActivityWrapper;\n")
        with self.assertRaises(SystemExit):
            patch_send_invoke_content_uri_smali(
                ".class public Lcom/adobe/air/AndroidActivityWrapper;\n"
                ".method public SendInvokeEvent()V\n"
                "    .registers 2\n"
                "    return-void\n"
                ".end method\n"
            )

    def test_bundle_uses_landscape_aspect_ratio(self):
        self.assertTrue(
            bundle_uses_landscape_aspect_ratio(
                {APP_DESCRIPTOR_SHELL_ENTRY: b"<application><initialWindow><aspectRatio>landscape</aspectRatio></initialWindow></application>"}
            )
        )
        self.assertFalse(
            bundle_uses_landscape_aspect_ratio(
                {APP_DESCRIPTOR_SHELL_ENTRY: b"<application><initialWindow><autoOrients>false</autoOrients></initialWindow></application>"}
            )
        )
        self.assertFalse(bundle_uses_landscape_aspect_ratio({}))

    def test_real_bundles_orientation_aspect_ratio_if_present(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        bundle_137 = root / "app/src/main/assets/bundle.at64"
        apk_137 = root / "air.com.adobe.pstouchphone_1.3.7-1003007_minAPI14(armeabi-v7a)(240,320,480,560,640dpi)_apkmirror.com.apk"
        if bundle_137.is_file() and apk_137.is_file():
            raw = decrypt_bytes(apk_137, bundle_137.read_bytes())
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                payload = {n: zf.read(n) for n in zf.namelist()}
            self.assertFalse(bundle_uses_landscape_aspect_ratio(payload))

        bundle_177 = root / "app/src/main/assets/bundle-1.7.7.at64"
        apk_177 = root / "air.com.adobe.pstouch_1.7.7-1007007_minAPI12(armeabi-v7a)(nodpi)_apkmirror.com.apk"
        if bundle_177.is_file() and apk_177.is_file():
            raw = decrypt_bytes(apk_177, bundle_177.read_bytes())
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                payload = {n: zf.read(n) for n in zf.namelist()}
            self.assertTrue(bundle_uses_landscape_aspect_ratio(payload))


if __name__ == "__main__":
    unittest.main()
