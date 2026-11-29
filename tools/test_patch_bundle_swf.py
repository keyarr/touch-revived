import hashlib
import io
import json
import os
import pathlib
import tempfile
import unittest
import zipfile

import bsdiff4
from encrypt_bundle import decrypt_bytes, encrypt_bytes
from patch_bundle_swf import patch_bundle


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_source_apk(path: pathlib.Path, source_swf: bytes) -> str:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("assets/TTPixel.swf", source_swf)
        archive.writestr("assets/CABConfig.xml", b"<config/>")
        archive.writestr("classes.dex", b"dex-bytes")
    return sha256(path.read_bytes())


class PatchBundleSwfTest(unittest.TestCase):
    def test_patches_manifest_v2_delta_bundle_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source_swf = b"FWS\x0e" + b"\x00" * 32 + b"source"
            v1_swf = b"FWS\x0e" + b"\x00" * 32 + b"v1-patched"
            v2_swf = b"FWS\x0e" + b"\x00" * 32 + b"v2-initial-resize"
            source_apk = root / "source.apk"
            source_sha = make_source_apk(source_apk, source_swf)

            manifest = {
                "formatVersion": 2,
                "name": "Test 1.7.7",
                "version": "1.0.0",
                "source": {
                    "sha256": [source_sha],
                    "requiredEntries": ["assets/TTPixel.swf"],
                    "swfEntry": "assets/TTPixel.swf",
                },
                "swf": {
                    "patch": "patches/swf.bdf",
                    "sourceSha256": sha256(source_swf),
                    "resultSha256": sha256(v1_swf),
                },
            }
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("manifest.json", json.dumps(manifest))
                z.writestr("patches/swf.bdf", bsdiff4.diff(source_swf, v1_swf))
            at64 = encrypt_bytes(source_apk, buf.getvalue())

            def fake_transformer(data: bytes, mode: str) -> bytes:
                self.assertEqual("initial-resize", mode)
                if data == v1_swf or data == v2_swf:
                    return v2_swf
                raise AssertionError("unexpected swf input")

            patched, summary = patch_bundle(at64, source_apk, transformer=fake_transformer)
            self.assertTrue(summary["changed"])
            self.assertEqual(sha256(v1_swf), summary["beforeSha256"])
            self.assertEqual(sha256(v2_swf), summary["afterSha256"])

            decrypted = decrypt_bytes(source_apk, patched)
            with zipfile.ZipFile(io.BytesIO(decrypted)) as z:
                new_manifest = json.loads(z.read("manifest.json"))
                self.assertEqual(sha256(v2_swf), new_manifest["swf"]["resultSha256"])
                self.assertEqual(v2_swf, bsdiff4.patch(source_swf, z.read("patches/swf.bdf")))

            again, summary2 = patch_bundle(patched, source_apk, transformer=fake_transformer)
            self.assertFalse(summary2["changed"])
            self.assertEqual(patched, again)

    def test_upgrades_manifest_v3_from_v1_to_v2_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source_swf = b"CWS\x0e" + b"\x00" * 32 + b"source-137"
            v1_swf = b"FWS\x0e" + b"\x00" * 32 + b"v1-137"
            v2_swf = b"FWS\x0e" + b"\x00" * 32 + b"v2-137"
            source_apk = root / "source.apk"
            source_sha = make_source_apk(source_apk, source_swf)

            manifest = {
                "formatVersion": 3,
                "name": "Test 1.3.7",
                "version": "1.0.0",
                "source": {
                    "sha256": [source_sha],
                    "requiredEntries": ["assets/TTPixel.swf"],
                    "swfEntry": "assets/TTPixel.swf",
                },
                "swf": {
                    "operation": "local-transform-v1",
                    "sourceSha256": sha256(source_swf),
                    "resultSha256": sha256(v1_swf),
                },
            }
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("manifest.json", json.dumps(manifest))
            at64 = encrypt_bytes(source_apk, buf.getvalue())

            def fake_transformer(data: bytes, mode: str) -> bytes:
                if mode == "local-transform-v2":
                    self.assertEqual(source_swf, data)
                    return v2_swf
                if mode == "initial-resize":
                    self.assertEqual(v2_swf, data)
                    return v2_swf
                raise AssertionError(f"unexpected mode {mode}")

            patched, summary = patch_bundle(at64, source_apk, transformer=fake_transformer)
            self.assertTrue(summary["changed"])

            decrypted = decrypt_bytes(source_apk, patched)
            with zipfile.ZipFile(io.BytesIO(decrypted)) as z:
                new_manifest = json.loads(z.read("manifest.json"))
                self.assertEqual("local-transform-v2", new_manifest["swf"]["operation"])
                self.assertEqual(sha256(v2_swf), new_manifest["swf"]["resultSha256"])

            again, summary2 = patch_bundle(patched, source_apk, transformer=fake_transformer)
            self.assertFalse(summary2["changed"])
            self.assertEqual(patched, again)

    def test_rejects_mismatched_source_apk(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source_swf = b"FWS\x0e" + b"\x00" * 32
            source_apk = root / "source.apk"
            make_source_apk(source_apk, source_swf)
            manifest = {
                "formatVersion": 3,
                "source": {
                    "sha256": ["0" * 64],
                    "requiredEntries": ["assets/TTPixel.swf"],
                    "swfEntry": "assets/TTPixel.swf",
                },
                "swf": {
                    "operation": "local-transform-v1",
                    "sourceSha256": sha256(source_swf),
                    "resultSha256": "1" * 64,
                },
            }
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("manifest.json", json.dumps(manifest))
            with self.assertRaises(SystemExit):
                patch_bundle(buf.getvalue(), source_apk)

    @unittest.skipUnless(os.environ.get("AT64_SOURCE_SWF"), "local SWF fixture not supplied")
    def test_end_to_end_real_engine_transform_and_idempotency(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source_swf = pathlib.Path(os.environ["AT64_SOURCE_SWF"]).read_bytes()
            source_apk = root / "source.apk"
            source_sha = make_source_apk(source_apk, source_swf)
            manifest = {
                "formatVersion": 3,
                "name": "Real Engine Test",
                "version": "1.0.0",
                "source": {
                    "sha256": [source_sha],
                    "requiredEntries": ["assets/TTPixel.swf"],
                    "swfEntry": "assets/TTPixel.swf",
                },
                "swf": {
                    "operation": "local-transform-v1",
                    "sourceSha256": sha256(source_swf),
                    "resultSha256": "496c3e5009b94ebabecf57beb3f5a0dfade967b8ba6e626cadd2446d0bd538c5",
                },
            }
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("manifest.json", json.dumps(manifest))
            at64 = encrypt_bytes(source_apk, buf.getvalue())

            patched, summary = patch_bundle(at64, source_apk)
            self.assertTrue(summary["changed"])
            self.assertEqual(
                "7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830",
                summary["afterSha256"],
            )
            again, summary2 = patch_bundle(patched, source_apk)
            self.assertFalse(summary2["changed"])
            self.assertEqual(patched, again)


if __name__ == "__main__":
    unittest.main()
