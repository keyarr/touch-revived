import io
import pathlib
import sys
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from patch_bundle_extension import ANE_SWF_ENTRIES, SO_ENTRY, patch_bundle_bytes


def _make_bundle(extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", b'{"name":"test"}')
        z.writestr("shell/AndroidManifest.xml", b"axml")
        z.writestr("shell/classes.dex", b"dex")
        z.writestr(SO_ENTRY, b"old-so")
        for entry in ANE_SWF_ENTRIES:
            z.writestr(entry, b"old-swf")
        if extra:
            for k, v in extra.items():
                z.writestr(k, v)
    return buf.getvalue()


class PatchBundleExtensionTest(unittest.TestCase):
    def test_replaces_so_and_ane_swfs_while_preserving_other_entries(self) -> None:
        raw = _make_bundle()
        patched, changed = patch_bundle_bytes(raw, so_bytes=b"new-so", ane_swf_bytes=b"new-swf")

        self.assertEqual(set(changed), {SO_ENTRY, *ANE_SWF_ENTRIES})
        with zipfile.ZipFile(io.BytesIO(patched)) as z:
            self.assertEqual(z.read("manifest.json"), b'{"name":"test"}')
            self.assertEqual(z.read("shell/AndroidManifest.xml"), b"axml")
            self.assertEqual(z.read("shell/classes.dex"), b"dex")
            self.assertEqual(z.read(SO_ENTRY), b"new-so")
            for entry in ANE_SWF_ENTRIES:
                self.assertEqual(z.read(entry), b"new-swf")

    def test_idempotent_when_already_updated(self) -> None:
        raw = _make_bundle()
        patched, _ = patch_bundle_bytes(raw, so_bytes=b"new-so", ane_swf_bytes=b"new-swf")
        patched2, changed2 = patch_bundle_bytes(patched, so_bytes=b"new-so", ane_swf_bytes=b"new-swf")
        self.assertEqual(changed2, [])
        with zipfile.ZipFile(io.BytesIO(patched2)) as z:
            self.assertEqual(z.read(SO_ENTRY), b"new-so")

    def test_raises_when_target_entry_missing(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("manifest.json", b"{}")
        with self.assertRaises(KeyError):
            patch_bundle_bytes(buf.getvalue(), so_bytes=b"new-so")


if __name__ == "__main__":
    unittest.main()
