import io
import pathlib
import struct
import sys
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from encrypt_bundle import decrypt_bytes
from patch_bundle_manifest import (
    ANDROID_NS_URI,
    MIME_PSTOUCH,
    RES_STRING_POOL_TYPE,
    RES_XML_END_ELEMENT_TYPE,
    RES_XML_END_NAMESPACE_TYPE,
    RES_XML_RESOURCE_MAP_TYPE,
    RES_XML_START_ELEMENT_TYPE,
    RES_XML_START_NAMESPACE_TYPE,
    RES_XML_TYPE,
    TYPE_STRING,
    _encode_utf16_string,
    patch_android_manifest_axml,
)


def _build_synthetic_manifest() -> bytes:
    # Prefix strings matching res_ids = [name(0x01010003), authorities(0x01010018)]
    strings = [
        "name",
        "authorities",
        "android",
        ANDROID_NS_URI,
        "manifest",
        "package",
        "air.org.psccrevived.pstouch",
        "application",
        "activity",
        "air.org.psccrevived.pstouch.AIRAppEntry",
        "provider",
        "air.org.psccrevived.pstouch.provider",
    ]
    res_ids = [0x01010003, 0x01010018]

    encoded = bytearray()
    offsets = []
    for s in strings:
        offsets.append(len(encoded))
        encoded.extend(_encode_utf16_string(s))
    while len(encoded) % 4 != 0:
        encoded.append(0)
    sp_start = 28 + len(strings) * 4
    sp = (
        struct.pack("<HHIIIIII", RES_STRING_POOL_TYPE, 28, sp_start + len(encoded), len(strings), 0, 0, sp_start, 0)
        + struct.pack(f"<{len(offsets)}I", *offsets)
        + bytes(encoded)
    )
    rm = struct.pack(f"<HHI{len(res_ids)}I", RES_XML_RESOURCE_MAP_TYPE, 8, 8 + 4 * len(res_ids), *res_ids)

    def start_el(ns, name, attrs):
        hdr = struct.pack("<HHIIi", RES_XML_START_ELEMENT_TYPE, 16, 36 + 20 * len(attrs), 1, -1)
        ext = struct.pack("<iiHHHHHH", ns, name, 20, 20, len(attrs), 0, 0, 0)
        ab = b"".join(struct.pack("<iiiHBBi", a_ns, a_name, val, 8, 0, TYPE_STRING, val) for a_ns, a_name, val in attrs)
        return hdr + ext + ab

    def end_el(ns, name):
        return struct.pack("<HHIIiii", RES_XML_END_ELEMENT_TYPE, 16, 24, 1, -1, ns, name)

    chunks = [
        struct.pack("<HHIIiii", RES_XML_START_NAMESPACE_TYPE, 16, 24, 1, -1, 2, 3),
        start_el(-1, 4, [(-1, 5, 6)]),  # <manifest package="air.org.psccrevived.pstouch">
        start_el(-1, 7, []),  # <application>
        start_el(-1, 8, [(3, 0, 9)]),  # <activity android:name="...AIRAppEntry">
        end_el(-1, 8),
        start_el(-1, 10, [(3, 1, 11)]),  # <provider android:authorities="...provider">
        end_el(-1, 10),
        end_el(-1, 7),
        end_el(-1, 4),
        struct.pack("<HHIIiii", RES_XML_END_NAMESPACE_TYPE, 16, 24, 1, -1, 2, 3),
    ]
    body = sp + rm + b"".join(chunks)
    return struct.pack("<HHI", RES_XML_TYPE, 8, 8 + len(body)) + body


class PatchBundleManifestTest(unittest.TestCase):
    def test_synthetic_manifest_patch_and_idempotency(self) -> None:
        raw = _build_synthetic_manifest()
        patched = patch_android_manifest_axml(raw)
        self.assertNotEqual(raw, patched)
        self.assertEqual(patched, patch_android_manifest_axml(patched))

        try:
            from androguard.core.axml import AXMLPrinter
        except ImportError:
            return
        xml = AXMLPrinter(patched).get_xml().decode("utf-8")
        self.assertIn(MIME_PSTOUCH, xml)
        self.assertIn("application/octet-stream", xml)
        self.assertIn(r".*\.psdx", xml)
        self.assertIn("android.intent.action.VIEW", xml)
        self.assertIn("android.intent.action.EDIT", xml)

    def test_real_bundles_if_present(self) -> None:
        root = pathlib.Path(__file__).resolve().parents[1]
        pairs = [
            (
                root / "app/src/main/assets/bundle-1.7.7.at64",
                root / "air.com.adobe.pstouch_1.7.7-1007007_minAPI12(armeabi-v7a)(nodpi)_apkmirror.com.apk",
            ),
            (
                root / "app/src/main/assets/bundle.at64",
                root / "air.com.adobe.pstouchphone_1.3.7-1003007_minAPI14(armeabi-v7a)(240,320,480,560,640dpi)_apkmirror.com.apk",
            ),
        ]
        for bundle_path, apk_path in pairs:
            if not bundle_path.is_file() or not apk_path.is_file():
                continue
            raw_zip = decrypt_bytes(apk_path, bundle_path.read_bytes())
            with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
                axml = zf.read("shell/AndroidManifest.xml")
            patched = patch_android_manifest_axml(axml)
            self.assertEqual(patched, patch_android_manifest_axml(patched))
            try:
                from androguard.core.axml import AXMLPrinter
            except ImportError:
                continue
            xml = AXMLPrinter(patched).get_xml().decode("utf-8")
            self.assertIn(MIME_PSTOUCH, xml)
            self.assertIn(r".*\.psdx", xml)


if __name__ == "__main__":
    unittest.main()
