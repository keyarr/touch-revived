#!/usr/bin/env python3
"""Update libTTPixelExtensionAndroid.so and ANE library.swf inside a bundle in place.

Usage:
    python3 tools/patch_bundle_extension.py app/src/main/assets/bundle-1.7.7.at64 \
        --source path/to/source.apk \
        --so path/to/libTTPixelExtensionAndroid.so \
        --ane-swf path/to/library.swf
"""

import argparse
import io
import pathlib
import sys
import zipfile

from encrypt_bundle import decrypt_bytes, encrypt_bytes

SO_ENTRY = "libs/lib/arm64-v8a/libTTPixelExtensionAndroid.so"
ANE_SWF_ENTRIES = (
    "shell/assets/META-INF/AIR/extensions/com.adobe.ttpixel.extension/META-INF/ANE/library.swf",
    "shell/assets/META-INF/AIR/extensions/com.adobe.ttpixel.extension/META-INF/ANE/Android-ARM64/library.swf",
    "shell/assets/META-INF/AIR/extensions/com.adobe.ttpixel.extension/META-INF/ANE/default/library.swf",
)


def patch_bundle_bytes(
    raw_zip: bytes,
    *,
    so_bytes: bytes | None = None,
    ane_swf_bytes: bytes | None = None,
) -> tuple[bytes, list[str]]:
    if so_bytes is None and ane_swf_bytes is None:
        raise ValueError("at least one of so_bytes or ane_swf_bytes must be provided")

    with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]

    entry_names = {info.filename for info, _ in entries}
    replacements: dict[str, bytes] = {}
    if so_bytes is not None:
        if SO_ENTRY not in entry_names:
            raise KeyError(f"{SO_ENTRY} not found in bundle")
        replacements[SO_ENTRY] = so_bytes
    if ane_swf_bytes is not None:
        for swf_entry in ANE_SWF_ENTRIES:
            if swf_entry not in entry_names:
                raise KeyError(f"{swf_entry} not found in bundle")
            replacements[swf_entry] = ane_swf_bytes

    changed: list[str] = []
    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as out_zip:
        for info, data in entries:
            new_data = replacements.get(info.filename)
            if new_data is not None and new_data != data:
                changed.append(info.filename)
                data = new_data
            out_zip.writestr(info.filename, data)

    return out_buf.getvalue(), changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=pathlib.Path, help="input ZIP or encrypted AT64 bundle")
    parser.add_argument("--source", type=pathlib.Path, help="source APK required for AT64 input/output")
    parser.add_argument("--so", type=pathlib.Path, default=None, help="replacement libTTPixelExtensionAndroid.so")
    parser.add_argument("--ane-swf", type=pathlib.Path, default=None, help="replacement com.adobe.ttpixel.extension library.swf")
    parser.add_argument("--output", type=pathlib.Path, default=None, help="defaults to rewriting the bundle")
    args = parser.parse_args()

    if args.so is None and args.ane_swf is None:
        raise SystemExit("at least one of --so or --ane-swf is required")

    raw_bundle = args.bundle.read_bytes()
    encrypted = raw_bundle.startswith(b"AT64")
    if encrypted:
        if not args.source:
            raise SystemExit("--source is required for AT64 bundles")
        raw_bundle = decrypt_bytes(args.source, raw_bundle)

    so_bytes = args.so.read_bytes() if args.so else None
    ane_swf_bytes = args.ane_swf.read_bytes() if args.ane_swf else None

    try:
        patched_zip, changed = patch_bundle_bytes(raw_bundle, so_bytes=so_bytes, ane_swf_bytes=ane_swf_bytes)
    except KeyError as exc:
        raise SystemExit(str(exc))

    output = args.output or args.bundle
    if not changed and args.output is None:
        print("bundle already carries the requested extension payloads; nothing to do")
        return 0

    if output.suffix.lower() in {".at64", ".enc"} or (encrypted and args.output is None):
        if not args.source:
            raise SystemExit("--source is required to encrypt AT64 output")
        output.write_bytes(encrypt_bytes(args.source, patched_zip))
    else:
        output.write_bytes(patched_zip)

    print(f"patched {output} ({len(changed)} entries updated)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
