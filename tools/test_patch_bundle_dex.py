import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from patch_bundle_dex import (
    patch_cutout_mode_smali,
    patch_fullscreen_smali,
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


class PatchBundleDexTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
