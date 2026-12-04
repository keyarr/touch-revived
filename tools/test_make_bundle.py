import io
import json
import hashlib
import os
import pathlib
import struct
import subprocess
import tempfile
import unittest
import zipfile

import bsdiff4
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from encrypt_bundle import decrypt_bytes
from make_bundle import (
    APP_DESCRIPTOR_ENTRY,
    LAUNCHER_ICON_SOURCE_COPIES,
    LICENSE_BUNDLE_PATH,
    LICENSE_ENTRY,
    SOURCE_COPIES,
    SUPPORTED_SWF_INPUT_SHA256,
    TRANSFORMED_SWF_SHA256,
    transform_swf,
    validate_air_license,
)
from resource_transforms import apply


def fake_png(width: int, height: int, tag: bytes = b"") -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00" + tag


def make_lic3(
    app_id: str,
    app_xml: bytes,
    swf_bytes: bytes,
    salt: str = "1a2b",
    iv: str = "0123456789abcdef",
) -> bytes:
    payload = "\n".join([
        "DevID=00000000-0000-0000-0000-000000000000",
        "UUID=020aed88-bc3a-4d9d-85b0-a7d754b884f5-CAEB-85b0a676d85ec7fb",
        f"AppDesc={hashlib.sha256(app_xml).hexdigest()}",
        f"MainSWF={hashlib.sha256(swf_bytes[:4096]).hexdigest()}",
        "CertSN=",
        "PackageValidation=always",
    ]).encode("utf-8")
    pad_len = (16 - (len(payload) % 16)) % 16
    padded = payload + (b"\x00" * pad_len)
    key = hashlib.sha256((app_id + salt).encode("utf-8")).digest()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv.encode("ascii"))).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return f"LIC3{salt}{iv}{ciphertext.hex()}".encode("ascii")


class MakeBundleTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("AT64_SOURCE_SWF"), "local SWF fixture not supplied")
    def test_jvm_runner_reconstructs_audited_fws(self):
        source = pathlib.Path(os.environ["AT64_SOURCE_SWF"]).read_bytes()
        self.assertEqual(SUPPORTED_SWF_INPUT_SHA256, hashlib.sha256(source).hexdigest())
        output = transform_swf(source)
        self.assertEqual(b"FWS", output[:3])
        self.assertEqual("7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830", hashlib.sha256(output).hexdigest())

    def create_inputs(
        self,
        directory,
        unclassified=False,
        source_swf=None,
        final_swf=b"patched swf",
        include_launcher_icons=False,
        mismatch_icon_dims=False,
        include_v2_resources=False,
    ):
        source_path = directory / "source.apk"
        base_path = directory / "base.apk"
        final_path = directory / "final.apk"
        source = {
            "assets/TTPixel.swf": source_swf or b"source swf",
            "assets/CABConfig.xml": b"config",
            "classes.dex": b"source dex",
            "assets/resource/application/en/application.zstrings": (
                '"$$$/TTGallery/Adobe Photoshop Touch=Original"\n'
            ).encode("utf-16"),
            "assets/resource/application/about.txt": b"source about\n",
        }
        for source_entry, _ in SOURCE_COPIES:
            source.setdefault(source_entry, ("source:" + source_entry).encode())
        if include_launcher_icons:
            for index, (source_entry, _) in enumerate(LAUNCHER_ICON_SOURCE_COPIES):
                source[source_entry] = fake_png(48 + index, 48 + index, b"src")
        if include_v2_resources:
            cabmod = "assets/resource/application/gallery/ttgallerysettingspanelmodule.cabmod"
            source[cabmod] = (
                '<view><text id="text2locprivate" text="old"/>'
                '<text id="ttboldtext112ttlargetextlocprivate" text="old"/>'
                '<text id="text22locprivate" text="old"/>'
                '<text id="text3locprivate" text="old"/>'
                '<ttactiontext id="text11" text="old"/>'
                '<text id="text321locprivate" text="old"/>'
                '<text id="text322locprivate" text="old"/>'
                '<text id="text31ttlargetext" text="old"/>'
                '<ttactiontext id="text111" text="old"/></view>'
            ).encode("utf-8")
            shader = "assets/resource/application/filters/threshold.fs"
            source[shader] = (
                '/*$$$ \n'
                '<filter id="thresholdShader" label="Threshold" category="effects" vartype="custom" >\n'
                '\t<var varname="color1" label="Color 1" type="coloralpha" default="ff000000" />\n'
                '\t<var varname="color2" label="Color 2" type="coloralpha" default="ffffffff" />\n'
                '\t<var varname="threshold" label="Threshold" type="number" numFactor="100" min="0" max="1" default="0.5" />\n'
                '\t<var varname="smoothness" label="Smoothness" type="number" numFactor="100" min="0" max="1" default="0" />\r'
                '</filter>\n*/\nprecision highp float;\n\nuniform float threshold;\n\nvarying vec2 mainTexCoord;\nvoid main() {}\n'
            ).encode("utf-8")
        base = {
            "classes.dex": b"base dex",
            "assets/TTPixel.swf": b"source swf",
            "assets/CABConfig.xml": b"base config",
            "AndroidManifest.xml": b"old manifest",
            "resources.arsc": b"old resources",
            "res/icon.png": b"old icon",
            "shell.bin": b"shell",
            LICENSE_ENTRY: b"stale air license",
        }
        final = dict(base)
        final[LICENSE_ENTRY] = b"final air license"
        final["classes.dex"] = b"patched dex"
        final["AndroidManifest.xml"] = b"PS Touch manifest"
        final["resources.arsc"] = b"PS Touch resources"
        final["res/icon.png"] = b"PS Touch icon"
        final["assets/TTPixel.swf"] = final_swf
        for name, data in source.items():
            if name.startswith("assets/resource/"):
                final[name] = data
        for source_entry, destination in SOURCE_COPIES:
            final[destination] = source[source_entry]
        catalog = "assets/resource/application/en/application.zstrings"
        final[catalog] = apply(catalog, source[catalog])
        if include_v2_resources:
            cabmod = "assets/resource/application/gallery/ttgallerysettingspanelmodule.cabmod"
            final[cabmod] = apply(cabmod, source[cabmod], "resource-v1")
            shader = "assets/resource/application/filters/threshold.fs"
            final[shader] = apply(shader, source[shader], "resource-v2")
        if include_launcher_icons:
            for index, (_, destination) in enumerate(LAUNCHER_ICON_SOURCE_COPIES):
                dim = (99 if mismatch_icon_dims and index == 0 else 48 + index)
                final[destination] = fake_png(dim, dim, b"crunched-different-bytes")
        final["assets/resource/application/about.txt"] = b"project about\n"
        final["lib/arm64-v8a/project.so"] = b"native"
        if unclassified:
            final["assets/resource/unclassified.bin"] = b"unexpected"
        for path, entries in ((source_path, source), (base_path, base), (final_path, final)):
            with zipfile.ZipFile(path, "w") as archive:
                for name, data in entries.items():
                    archive.writestr(name, data)
        return source_path, base_path, final_path

    def run_generator(
        self, directory, unclassified=False, source_swf=None, final_swf=b"patched swf",
        require_local=False, allow_swf_delta=True, package_name=None,
        copy_launcher_icons=False, include_launcher_icons=False,
        mismatch_icon_dims=False, include_v2_resources=False,
    ):
        source, base, final = self.create_inputs(
            directory,
            unclassified,
            source_swf,
            final_swf,
            include_launcher_icons=include_launcher_icons,
            mismatch_icon_dims=mismatch_icon_dims,
            include_v2_resources=include_v2_resources,
        )
        output = directory / "bundle.zip"
        root = pathlib.Path(__file__).resolve().parent.parent
        result = subprocess.run(
            ["python3", "tools/make_bundle.py", "--source", str(source), "--base", str(base),
             "--final", str(final), "--output", str(output)] +
            (["--require-local-swf"] if require_local else []) +
            (["--allow-swf-delta"] if allow_swf_delta and not require_local else []) +
            (["--copy-launcher-icons"] if copy_launcher_icons else []) +
            (["--package-name", package_name] if package_name is not None else []),
            cwd=root, capture_output=True, text=True,
        )
        return result, output

    def test_reconstructs_from_declared_transforms_and_source_copies(self):
        with tempfile.TemporaryDirectory() as temp:
            result, output = self.run_generator(pathlib.Path(temp))
            self.assertEqual(0, result.returncode, result.stderr)
            with zipfile.ZipFile(output) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertNotIn("packageName", manifest)
                self.assertEqual(["assets/resource/application/about.txt"],
                                 [item["entry"] for item in manifest["resourceOverrides"]])
                self.assertEqual(1, len(manifest["resourceTransforms"]))
                payload = set(archive.namelist())
                self.assertFalse(any(path.startswith("overrides/assets/resource/") and
                                     not path.endswith("about.txt") for path in payload))
                self.assertEqual(10, len(manifest["sourceCopies"]))
                self.assertEqual(b"PS Touch manifest", archive.read("shell/AndroidManifest.xml"))
                self.assertEqual(b"PS Touch resources", archive.read("shell/resources.arsc"))
                self.assertEqual(b"PS Touch icon", archive.read("shell/res/icon.png"))
                license_data = b"final air license"
                self.assertEqual(license_data, archive.read(LICENSE_BUNDLE_PATH))
                self.assertEqual(hashlib.sha256(license_data).hexdigest(), manifest["airLicense"]["sha256"])
                self.assertEqual(LICENSE_ENTRY, manifest["airLicense"]["entry"])
                self.assertEqual(LICENSE_BUNDLE_PATH, manifest["airLicense"]["bundlePath"])
                self.assertNotIn(f"shell/{LICENSE_ENTRY}", payload)

    def test_copy_launcher_icons_and_v2_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            result, output = self.run_generator(
                pathlib.Path(temp),
                copy_launcher_icons=True,
                include_launcher_icons=True,
                include_v2_resources=True,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            with zipfile.ZipFile(output) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(17, len(manifest["sourceCopies"]))
                required = set(manifest["source"]["requiredEntries"])
                payload = set(archive.namelist())
                for source_entry, destination in LAUNCHER_ICON_SOURCE_COPIES:
                    self.assertIn(source_entry, required)
                    self.assertNotIn(f"shell/{destination}", payload)
                transforms = {item["entry"]: item["operation"] for item in manifest["resourceTransforms"]}
                self.assertEqual("resource-v1", transforms["assets/resource/application/en/application.zstrings"])
                self.assertEqual("resource-v1", transforms["assets/resource/application/gallery/ttgallerysettingspanelmodule.cabmod"])
                self.assertEqual("resource-v2", transforms["assets/resource/application/filters/threshold.fs"])

    def test_copy_launcher_icons_rejects_ihdr_dimension_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            result, output = self.run_generator(
                pathlib.Path(temp),
                copy_launcher_icons=True,
                include_launcher_icons=True,
                mismatch_icon_dims=True,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("launcher icon dimensions differ", result.stderr)
            self.assertFalse(output.exists())

    def test_copy_launcher_icons_rejects_invalid_png(self):
        for bad_png in (b"not a png", fake_png(0, 48)):
            with tempfile.TemporaryDirectory() as temp:
                directory = pathlib.Path(temp)
                source, base, final = self.create_inputs(directory, include_launcher_icons=True)
                with zipfile.ZipFile(source, "r") as zin:
                    entries = {name: zin.read(name) for name in zin.namelist()}
                entries[LAUNCHER_ICON_SOURCE_COPIES[0][0]] = bad_png
                with zipfile.ZipFile(source, "w") as zout:
                    for name, data in entries.items():
                        zout.writestr(name, data)
                output = directory / "bundle.zip"
                root = pathlib.Path(__file__).resolve().parent.parent
                result = subprocess.run(
                    ["python3", "tools/make_bundle.py", "--source", str(source), "--base", str(base),
                     "--final", str(final), "--output", str(output), "--allow-swf-delta", "--copy-launcher-icons"],
                    cwd=root, capture_output=True, text=True,
                )
                self.assertNotEqual(0, result.returncode)
                self.assertIn("invalid PNG", result.stderr)
                self.assertFalse(output.exists())

    def test_copy_launcher_icons_rejects_missing_icon_in_source_or_final(self):
        for drop_from in ("source", "final"):
            with tempfile.TemporaryDirectory() as temp:
                directory = pathlib.Path(temp)
                source, base, final = self.create_inputs(directory, include_launcher_icons=True)
                target_zip = source if drop_from == "source" else final
                drop_entry = LAUNCHER_ICON_SOURCE_COPIES[0][0 if drop_from == "source" else 1]
                with zipfile.ZipFile(target_zip, "r") as zin:
                    entries = {name: zin.read(name) for name in zin.namelist() if name != drop_entry}
                with zipfile.ZipFile(target_zip, "w") as zout:
                    for name, data in entries.items():
                        zout.writestr(name, data)
                output = directory / "bundle.zip"
                root = pathlib.Path(__file__).resolve().parent.parent
                result = subprocess.run(
                    ["python3", "tools/make_bundle.py", "--source", str(source), "--base", str(base),
                     "--final", str(final), "--output", str(output), "--allow-swf-delta", "--copy-launcher-icons"],
                    cwd=root, capture_output=True, text=True,
                )
                self.assertNotEqual(0, result.returncode)
                self.assertIn(f"missing launcher icon in {drop_from} APK", result.stderr)
                self.assertFalse(output.exists())

    def test_rejects_shader_matching_neither_v1_nor_v2(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = pathlib.Path(temp)
            source, base, final = self.create_inputs(directory, include_v2_resources=True)
            with zipfile.ZipFile(final, "r") as zin:
                entries = {name: zin.read(name) for name in zin.namelist()}
            entries["assets/resource/application/filters/threshold.fs"] = b"/* mismatched shader */\nvoid main() {}\n"
            with zipfile.ZipFile(final, "w") as zout:
                for name, data in entries.items():
                    zout.writestr(name, data)
            output = directory / "bundle.zip"
            root = pathlib.Path(__file__).resolve().parent.parent
            result = subprocess.run(
                ["python3", "tools/make_bundle.py", "--source", str(source), "--base", str(base),
                 "--final", str(final), "--output", str(output), "--allow-swf-delta"],
                cwd=root, capture_output=True, text=True,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("resource transformation does not match final APK", result.stderr)
            self.assertFalse(output.exists())

    def test_rejects_final_apk_without_air_license(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = pathlib.Path(temp)
            source, base, final = self.create_inputs(directory)
            with zipfile.ZipFile(final, "r") as zin:
                entries = {name: zin.read(name) for name in zin.namelist() if name != LICENSE_ENTRY}
            with zipfile.ZipFile(final, "w") as zout:
                for name, data in entries.items():
                    zout.writestr(name, data)
            output = directory / "bundle.zip"
            root = pathlib.Path(__file__).resolve().parent.parent
            result = subprocess.run(
                ["python3", "tools/make_bundle.py", "--source", str(source), "--base", str(base),
                 "--final", str(final), "--output", str(output), "--allow-swf-delta"],
                cwd=root, capture_output=True, text=True,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("final APK is missing the AIR license", result.stderr)
            self.assertFalse(output.exists())

    def test_optional_package_name_is_written_only_when_provided(self):
        with tempfile.TemporaryDirectory() as temp:
            result, output = self.run_generator(
                pathlib.Path(temp), package_name="air.org.psccrevived.pstouch177"
            )
            self.assertEqual(0, result.returncode, result.stderr)
            with zipfile.ZipFile(output) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual("air.org.psccrevived.pstouch177", manifest["packageName"])

    def test_rejects_invalid_package_name(self):
        with tempfile.TemporaryDirectory() as temp:
            for invalid in ("pstouch", "123.abc", "a." + "b" * 126):
                result, output = self.run_generator(pathlib.Path(temp), package_name=invalid)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("invalid --package-name", result.stderr)
                self.assertFalse(output.exists())

    def test_rejects_unclassified_resource_differences(self):
        with tempfile.TemporaryDirectory() as temp:
            result, _ = self.run_generator(pathlib.Path(temp), unclassified=True)
            self.assertNotEqual(0, result.returncode)
            self.assertIn("unclassified resource difference", result.stderr)

    @unittest.skipUnless(os.environ.get("AT64_SOURCE_SWF"), "local SWF fixture not supplied")
    def test_new_manifest_uses_local_transform_without_swf_delta(self):
        with tempfile.TemporaryDirectory() as temp:
            source_swf = pathlib.Path(os.environ["AT64_SOURCE_SWF"]).read_bytes()
            final_swf = transform_swf(source_swf)
            result, output = self.run_generator(
                pathlib.Path(temp), source_swf=source_swf, final_swf=final_swf
            )
            self.assertEqual(0, result.returncode, result.stderr)
            with zipfile.ZipFile(output) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(3, manifest["formatVersion"])
                self.assertEqual("local-transform-v2", manifest["swf"]["operation"])
                self.assertNotIn("patch", manifest["swf"])
                self.assertNotIn("patches/swf.bdf", archive.namelist())

    def test_required_local_swf_rejects_unsupported_input_without_output(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = pathlib.Path(temp)
            result, output = self.run_generator(directory, require_local=True)
            self.assertNotEqual(0, result.returncode)
            self.assertIn("unsupported SWF input hash", result.stderr)
            self.assertFalse(output.exists())

    def test_generator_rejects_delta_without_explicit_permission(self):
        with tempfile.TemporaryDirectory() as temp:
            result, output = self.run_generator(pathlib.Path(temp), allow_swf_delta=False)
            self.assertNotEqual(0, result.returncode)
            self.assertIn("pass --allow-swf-delta only for experimental bundles", result.stderr)
            self.assertFalse(output.exists())

    @unittest.skipUnless(os.environ.get("AT64_SOURCE_SWF"), "local SWF fixture not supplied")
    def test_required_local_swf_builds_manifest_v3_without_delta(self):
        with tempfile.TemporaryDirectory() as temp:
            source_swf = pathlib.Path(os.environ["AT64_SOURCE_SWF"]).read_bytes()
            output_swf = transform_swf(source_swf)
            result, output = self.run_generator(
                pathlib.Path(temp), source_swf=source_swf, final_swf=output_swf, require_local=True
            )
            self.assertEqual(0, result.returncode, result.stderr)
            with zipfile.ZipFile(output) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(3, manifest["formatVersion"])
                self.assertEqual("local-transform-v2", manifest["swf"]["operation"])
                self.assertEqual(TRANSFORMED_SWF_SHA256, manifest["swf"]["resultSha256"])
                self.assertNotIn("patches/swf.bdf", archive.namelist())

    @unittest.skipUnless(os.environ.get("AT64_SOURCE_SWF"), "local SWF fixture not supplied")
    def test_required_local_swf_rejects_unexpected_final_output(self):
        with tempfile.TemporaryDirectory() as temp:
            source_swf = pathlib.Path(os.environ["AT64_SOURCE_SWF"]).read_bytes()
            result, output = self.run_generator(
                pathlib.Path(temp), source_swf=source_swf, final_swf=b"unexpected", require_local=True
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("final APK SWF does not match local transformation", result.stderr)
            self.assertFalse(output.exists())

    def test_validate_air_license_accepts_matching_lic3_and_rejects_mismatches(self):
        app_id = "org.psccrevived.pstouch"
        app_xml = f"<application><id>{app_id}</id></application>".encode("utf-8")
        swf = b"FWS" + b"\x01" * 5000
        lic3 = make_lic3(app_id, app_xml, swf)

        fields = validate_air_license(lic3, app_xml, swf)
        self.assertIsNotNone(fields)
        self.assertEqual(hashlib.sha256(app_xml).hexdigest(), fields["AppDesc"])
        self.assertEqual(hashlib.sha256(swf[:4096]).hexdigest(), fields["MainSWF"])

        with self.assertRaises(ValueError):
            validate_air_license(lic3, b"<application><id>org.other.app</id></application>", swf)
        with self.assertRaises(ValueError):
            validate_air_license(lic3, app_xml + b" ", swf)
        with self.assertRaises(ValueError):
            validate_air_license(lic3, app_xml, b"FWS" + b"\x02" * 5000)
        with self.assertRaises(ValueError):
            validate_air_license(lic3, None, swf)

    def test_generator_validates_app_descriptor_and_lic3_consistency(self):
        app_id = "org.psccrevived.pstouch"
        app_xml = f"<application><id>{app_id}</id></application>".encode("utf-8")
        final_swf = b"patched swf"
        lic3 = make_lic3(app_id, app_xml, final_swf)

        with tempfile.TemporaryDirectory() as temp:
            directory = pathlib.Path(temp)
            source, base, final = self.create_inputs(directory, final_swf=final_swf)
            for apk_path in (base, final):
                with zipfile.ZipFile(apk_path, "a") as archive:
                    archive.writestr(APP_DESCRIPTOR_ENTRY, app_xml)
            with zipfile.ZipFile(final, "r") as zin:
                entries = {name: zin.read(name) for name in zin.namelist()}
            entries[LICENSE_ENTRY] = lic3
            with zipfile.ZipFile(final, "w") as zout:
                for name, data in entries.items():
                    zout.writestr(name, data)

            output = directory / "bundle.zip"
            ok = subprocess.run(
                [
                    "python3",
                    str(pathlib.Path(__file__).resolve().parent / "make_bundle.py"),
                    "--source", str(source),
                    "--base", str(base),
                    "--final", str(final),
                    "--output", str(output),
                    "--allow-swf-delta",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, ok.returncode, ok.stderr)

            # Base application.xml differs from final application.xml -> rejected
            with zipfile.ZipFile(base, "r") as zin:
                base_entries = {name: zin.read(name) for name in zin.namelist()}
            base_entries[APP_DESCRIPTOR_ENTRY] = b"<application><id>org.other.id</id></application>"
            with zipfile.ZipFile(base, "w") as zout:
                for name, data in base_entries.items():
                    zout.writestr(name, data)
            mismatch_base = subprocess.run(
                [
                    "python3",
                    str(pathlib.Path(__file__).resolve().parent / "make_bundle.py"),
                    "--source", str(source),
                    "--base", str(base),
                    "--final", str(final),
                    "--output", str(directory / "bad1.zip"),
                    "--allow-swf-delta",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(0, mismatch_base.returncode)
            self.assertIn("application descriptor differs between --base and --final", mismatch_base.stderr)

            # Matching base/final application.xml but stale LIC3 for different SWF -> rejected
            with zipfile.ZipFile(base, "w") as zout:
                for name, data in base_entries.items():
                    zout.writestr(name, app_xml if name == APP_DESCRIPTOR_ENTRY else data)
            entries[LICENSE_ENTRY] = make_lic3(app_id, app_xml, b"different swf")
            with zipfile.ZipFile(final, "w") as zout:
                for name, data in entries.items():
                    zout.writestr(name, data)
            mismatch_lic = subprocess.run(
                [
                    "python3",
                    str(pathlib.Path(__file__).resolve().parent / "make_bundle.py"),
                    "--source", str(source),
                    "--base", str(base),
                    "--final", str(final),
                    "--output", str(directory / "bad2.zip"),
                    "--allow-swf-delta",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(0, mismatch_lic.returncode)
            self.assertIn("AIR license MainSWF mismatch", mismatch_lic.stderr)

    def test_real_bundles_air_licenses_if_present(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        bundle_137 = root / "app/src/main/assets/bundle.at64"
        apk_137 = root / "air.com.adobe.pstouchphone_1.3.7-1003007_minAPI14(armeabi-v7a)(240,320,480,560,640dpi)_apkmirror.com.apk"
        if bundle_137.is_file() and apk_137.is_file():
            raw_zip = decrypt_bytes(apk_137, bundle_137.read_bytes())
            with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
                manifest = json.loads(zf.read("manifest.json"))
                app_xml = zf.read(f"shell/{APP_DESCRIPTOR_ENTRY}")
                lic_bytes = zf.read(manifest["airLicense"]["bundlePath"])
            fields = validate_air_license(lic_bytes, app_xml)
            self.assertIsNotNone(fields)
            self.assertEqual(
                "c8b43280003585cf530f7fa75914bf6cb9be1eea471d07602bac65f1b1b445e9",
                fields["MainSWF"],
            )

        bundle_177 = root / "app/src/main/assets/bundle-1.7.7.at64"
        apk_177 = root / "air.com.adobe.pstouch_1.7.7-1007007_minAPI12(armeabi-v7a)(nodpi)_apkmirror.com.apk"
        if bundle_177.is_file() and apk_177.is_file():
            raw_zip = decrypt_bytes(apk_177, bundle_177.read_bytes())
            with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
                manifest = json.loads(zf.read("manifest.json"))
                app_xml = zf.read(f"shell/{APP_DESCRIPTOR_ENTRY}")
                with zipfile.ZipFile(apk_177) as src_zf:
                    source_swf = src_zf.read(manifest["source"]["swfEntry"])
                base_swf = bsdiff4.patch(source_swf, zf.read(manifest["swf"]["patch"]))
                self.assertIsNotNone(validate_air_license(zf.read(manifest["airLicense"]["bundlePath"]), app_xml, base_swf))
                for mod_lic in manifest.get("airLicenses", {}).values():
                    self.assertIsNotNone(validate_air_license(zf.read(mod_lic["bundlePath"]), app_xml))


if __name__ == "__main__":
    unittest.main()
