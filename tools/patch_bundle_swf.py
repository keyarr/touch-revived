#!/usr/bin/env python3
"""Apply the initial Stage RESIZE dispatch SWF fix to an AT64 or ZIP bundle.

Handles both bundle manifest formats:
  - Manifest v1/v2 (bsdiff delta in patches/swf.bdf): applies the existing SWF delta, runs the
    Kotlin engine in ``initial-resize`` mode, verifies idempotency, and regenerates the delta
    and ``swf.resultSha256``.
  - Manifest v3 (local SWF transform): upgrades ``swf.operation`` from ``local-transform-v1``
    to ``local-transform-v2`` and updates ``swf.resultSha256`` via the Kotlin engine.

Requires bsdiff4 and a JDK 21 runtime for Gradle:

    python3 tools/patch_bundle_swf.py app/src/main/assets/bundle-1.7.7.at64 --source source.apk
"""

import argparse
import hashlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import zipfile

import bsdiff4
from encrypt_bundle import decrypt_bytes, encrypt_bytes


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_swf_transform(swf_bytes: bytes, mode: str) -> bytes:
    project = pathlib.Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="at64-swf-") as temporary:
        temp = pathlib.Path(temporary)
        input_path = temp / "input.swf"
        output_path = temp / "output.swf"
        input_path.write_bytes(swf_bytes)
        process = subprocess.run(
            [
                str(project / "gradlew"),
                "--quiet",
                ":engine:transformSwf",
                f"-PswfInput={input_path}",
                f"-PswfOutput={output_path}",
                f"-PswfMode={mode}",
            ],
            cwd=project,
            check=True,
            capture_output=True,
            text=True,
        )
        output = output_path.read_bytes()
        if process.stdout.strip() != sha256(output):
            raise SystemExit("SWF transformer hash does not match its output")
        return output


def patch_bundle(
    raw_bundle: bytes,
    source_apk: pathlib.Path,
    transformer=run_swf_transform,
) -> tuple[bytes, dict]:
    encrypted = raw_bundle.startswith(b"AT64")
    if encrypted:
        raw_zip = decrypt_bytes(source_apk, raw_bundle)
    else:
        raw_zip = raw_bundle

    with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    manifest_raw = next(data for info, data in entries if info.filename == "manifest.json")
    manifest = json.loads(manifest_raw)

    source_hashes = manifest["source"]["sha256"]
    source_apk_hash = sha256(source_apk.read_bytes())
    if source_apk_hash not in source_hashes:
        raise SystemExit(
            f"source APK SHA-256 {source_apk_hash} does not match manifest {source_hashes}"
        )

    swf_entry = manifest["source"]["swfEntry"]
    with zipfile.ZipFile(source_apk) as source_zip:
        source_swf = source_zip.read(swf_entry)

    swf_spec = manifest["swf"]
    if sha256(source_swf) != swf_spec["sourceSha256"]:
        raise SystemExit(
            f"{swf_entry} SHA-256 {sha256(source_swf)} does not match manifest {swf_spec['sourceSha256']}"
        )

    payload = {info.filename: data for info, data in entries}
    format_version = manifest["formatVersion"]
    changed = False
    replaced_entries: dict[str, bytes] = {}
    info_summary: dict[str, object] = {"formatVersion": format_version}

    if format_version in (1, 2):
        patch_name = swf_spec["patch"]
        current_swf = bsdiff4.patch(source_swf, payload[patch_name])
        if sha256(current_swf) != swf_spec["resultSha256"]:
            raise SystemExit(f"{patch_name} does not reproduce manifest resultSha256")
        fixed_swf = transformer(current_swf, "initial-resize")
        info_summary["beforeSha256"] = sha256(current_swf)
        info_summary["afterSha256"] = sha256(fixed_swf)
        if fixed_swf != current_swf:
            rechecked = transformer(fixed_swf, "initial-resize")
            if rechecked != fixed_swf:
                raise SystemExit("re-transformed SWF is not idempotent")
            delta = bsdiff4.diff(source_swf, fixed_swf)
            if bsdiff4.patch(source_swf, delta) != fixed_swf:
                raise SystemExit("regenerated SWF delta does not reproduce patched SWF")
            swf_spec["resultSha256"] = sha256(fixed_swf)
            replaced_entries[patch_name] = delta
            info_summary["oldPatchSize"] = len(payload[patch_name])
            info_summary["newPatchSize"] = len(delta)
            changed = True
    elif format_version == 3:
        operation = swf_spec.get("operation")
        if operation == "local-transform-v2":
            expected_swf = transformer(source_swf, "local-transform-v2")
            expected_hash = sha256(expected_swf)
            info_summary["beforeSha256"] = swf_spec["resultSha256"]
            info_summary["afterSha256"] = expected_hash
            if swf_spec["resultSha256"] != expected_hash:
                swf_spec["resultSha256"] = expected_hash
                changed = True
        elif operation == "local-transform-v1":
            fixed_swf = transformer(source_swf, "local-transform-v2")
            rechecked = transformer(fixed_swf, "initial-resize")
            if rechecked != fixed_swf:
                raise SystemExit("local-transform-v2 output is not idempotent under initial-resize")
            info_summary["beforeSha256"] = swf_spec["resultSha256"]
            info_summary["afterSha256"] = sha256(fixed_swf)
            swf_spec["operation"] = "local-transform-v2"
            swf_spec["resultSha256"] = sha256(fixed_swf)
            changed = True
        else:
            raise SystemExit(f"unsupported SWF operation in manifest v3: {operation}")
    else:
        raise SystemExit(f"unsupported manifest formatVersion: {format_version}")

    if not changed:
        info_summary["changed"] = False
        return raw_bundle, info_summary

    updated_manifest = json.dumps(manifest, indent=2).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for info, data in entries:
            if info.filename == "manifest.json":
                data = updated_manifest
            elif info.filename in replaced_entries:
                data = replaced_entries[info.filename]
            archive.writestr(info.filename, data)
    result_zip = buffer.getvalue()
    output_bytes = encrypt_bytes(source_apk, result_zip) if encrypted else result_zip
    info_summary["changed"] = True
    return output_bytes, info_summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=pathlib.Path, help="input ZIP or encrypted AT64 bundle")
    parser.add_argument("--source", type=pathlib.Path, required=True, help="source APK matching the bundle")
    parser.add_argument("--output", type=pathlib.Path, default=None, help="defaults to rewriting the bundle")
    args = parser.parse_args()

    raw_bundle = args.bundle.read_bytes()
    output_bytes, summary = patch_bundle(raw_bundle, args.source)
    output_path = args.output or args.bundle

    if not summary["changed"]:
        if args.output is not None and args.output != args.bundle:
            output_path.write_bytes(raw_bundle)
            print(f"bundle already patched; copied unchanged to {output_path}")
        else:
            print("bundle already carries the initial Stage RESIZE dispatch fix; nothing to do")
        return

    output_path.write_bytes(output_bytes)
    print(f"patched {output_path}")
    print(f"  manifest v{summary['formatVersion']}: {summary['beforeSha256']} -> {summary['afterSha256']}")
    if "newPatchSize" in summary:
        print(f"  patches/swf.bdf: {summary['oldPatchSize']} -> {summary['newPatchSize']} bytes")


if __name__ == "__main__":
    sys.exit(main())
