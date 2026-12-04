#!/usr/bin/env python3
"""Add .psdx Open-with intent filters to shell/AndroidManifest.xml in a bundle.

The shipped AT64/ZIP bundles strip the original PS Touch document intent filters from
``shell/AndroidManifest.xml``. This tool restores ``ACTION_VIEW`` / ``ACTION_EDIT``
filters for ``application/vnd.adobe.pstouch``, ``application/octet-stream``, and
``.psdx`` file/content URIs on the ``.AIRAppEntry`` activity without touching
``TTPixel.swf`` or breaking the AIR license.

Usage:
    python3 tools/patch_bundle_manifest.py app/src/main/assets/bundle-1.7.7.at64 \
        --source source.apk
"""

import argparse
import io
import pathlib
import struct
import sys
import zipfile

from encrypt_bundle import decrypt_bytes, encrypt_bytes

RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_NAMESPACE_TYPE = 0x0100
RES_XML_END_NAMESPACE_TYPE = 0x0101
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103
RES_XML_CDATA_TYPE = 0x0104
RES_XML_RESOURCE_MAP_TYPE = 0x0180

SORTED_FLAG = 0x0001
UTF8_FLAG = 0x0100
TYPE_STRING = 0x03

ANDROID_NS_URI = "http://schemas.android.com/apk/res/android"
MIME_PSTOUCH = "application/vnd.adobe.pstouch"

REQUIRED_ATTRS = (
    ("name", 0x01010003),
    ("mimeType", 0x01010026),
    ("scheme", 0x01010027),
    ("host", 0x01010028),
    ("pathPattern", 0x0101002C),
)

PSDX_PATTERNS = (
    r".*\.psdx",
    r".*\..*\.psdx",
    r".*\..*\..*\.psdx",
    r".*\..*\..*\..*\.psdx",
    r".*\.PSDX",
    r".*\..*\.PSDX",
)

PSDX_PATTERNS_LOWER = (
    r".*\.psdx",
    r".*\..*\.psdx",
    r".*\..*\..*\.psdx",
    r".*\..*\..*\..*\.psdx",
)


def _decode_utf16_string(data: bytes, pos: int, end: int) -> str:
    if pos + 2 > end:
        raise ValueError("Truncated UTF-16 string length")
    length = struct.unpack_from("<H", data, pos)[0]
    pos += 2
    if length & 0x8000:
        if pos + 2 > end:
            raise ValueError("Truncated extended UTF-16 string length")
        length = ((length & 0x7FFF) << 16) | struct.unpack_from("<H", data, pos)[0]
        pos += 2
    byte_len = length * 2
    if pos + byte_len > end:
        raise ValueError("UTF-16 string exceeds StringPool bounds")
    return data[pos : pos + byte_len].decode("utf-16le")


def _encode_utf16_string(value: str) -> bytes:
    encoded = value.encode("utf-16le")
    units = len(encoded) // 2
    if units >= 0x8000:
        header = struct.pack("<HH", (units >> 16) | 0x8000, units & 0xFFFF)
    else:
        header = struct.pack("<H", units)
    return header + encoded + b"\x00\x00"


def _shift_index(idx: int, threshold: int, delta: int) -> int:
    return idx + delta if idx >= threshold else idx


def _shift_chunk_indices(chunk: bytearray, threshold: int, delta: int) -> None:
    if delta == 0:
        return
    chunk_type, hdr_size, _ = struct.unpack_from("<HHI", chunk, 0)
    comment = struct.unpack_from("<i", chunk, 12)[0]
    if comment != -1:
        struct.pack_into("<i", chunk, 12, _shift_index(comment, threshold, delta))

    if chunk_type in (RES_XML_START_NAMESPACE_TYPE, RES_XML_END_NAMESPACE_TYPE):
        prefix, uri = struct.unpack_from("<ii", chunk, hdr_size)
        struct.pack_into(
            "<ii",
            chunk,
            hdr_size,
            _shift_index(prefix, threshold, delta) if prefix != -1 else -1,
            _shift_index(uri, threshold, delta) if uri != -1 else -1,
        )
    elif chunk_type == RES_XML_START_ELEMENT_TYPE:
        ns, name, attr_start, attr_size, attr_count = struct.unpack_from("<iiHHH", chunk, hdr_size)
        struct.pack_into(
            "<ii",
            chunk,
            hdr_size,
            _shift_index(ns, threshold, delta) if ns != -1 else -1,
            _shift_index(name, threshold, delta) if name != -1 else -1,
        )
        for i in range(attr_count):
            off = hdr_size + attr_start + i * attr_size
            a_ns, a_name, a_raw = struct.unpack_from("<iii", chunk, off)
            val_type = chunk[off + 15]
            val_data = struct.unpack_from("<i", chunk, off + 16)[0]
            struct.pack_into(
                "<iii",
                chunk,
                off,
                _shift_index(a_ns, threshold, delta) if a_ns != -1 else -1,
                _shift_index(a_name, threshold, delta) if a_name != -1 else -1,
                _shift_index(a_raw, threshold, delta) if a_raw != -1 else -1,
            )
            if val_type == TYPE_STRING and val_data != -1:
                struct.pack_into("<i", chunk, off + 16, _shift_index(val_data, threshold, delta))
    elif chunk_type == RES_XML_END_ELEMENT_TYPE:
        ns, name = struct.unpack_from("<ii", chunk, hdr_size)
        struct.pack_into(
            "<ii",
            chunk,
            hdr_size,
            _shift_index(ns, threshold, delta) if ns != -1 else -1,
            _shift_index(name, threshold, delta) if name != -1 else -1,
        )
    elif chunk_type == RES_XML_CDATA_TYPE:
        data_idx = struct.unpack_from("<i", chunk, hdr_size)[0]
        if data_idx != -1:
            struct.pack_into("<i", chunk, hdr_size, _shift_index(data_idx, threshold, delta))
        val_type = chunk[hdr_size + 7]
        val_data = struct.unpack_from("<i", chunk, hdr_size + 8)[0]
        if val_type == TYPE_STRING and val_data != -1:
            struct.pack_into("<i", chunk, hdr_size + 8, _shift_index(val_data, threshold, delta))


def _make_start_element(
    ns_idx: int,
    name_idx: int,
    attrs: list[tuple[int, int, int]],
    line: int = 0,
) -> bytes:
    header = struct.pack("<HHIIi", RES_XML_START_ELEMENT_TYPE, 16, 36 + 20 * len(attrs), line, -1)
    ext = struct.pack("<iiHHHHHH", ns_idx, name_idx, 20, 20, len(attrs), 0, 0, 0)
    attr_bytes = bytearray()
    for a_ns, a_name, val_idx in attrs:
        attr_bytes.extend(struct.pack("<iiiHBBi", a_ns, a_name, val_idx, 8, 0, TYPE_STRING, val_idx))
    return header + ext + bytes(attr_bytes)


def _make_end_element(ns_idx: int, name_idx: int, line: int = 0) -> bytes:
    return struct.pack("<HHIIiii", RES_XML_END_ELEMENT_TYPE, 16, 24, line, -1, ns_idx, name_idx)


def patch_android_manifest_axml(manifest_bytes: bytes) -> bytes:
    """Insert .psdx Open-with intent-filters into AIRAppEntry's <activity> in AXML."""
    if len(manifest_bytes) < 8:
        raise ValueError("Truncated AndroidManifest.xml")
    xml_type, xml_hdr, xml_size = struct.unpack_from("<HHI", manifest_bytes, 0)
    if xml_type != RES_XML_TYPE or xml_hdr < 8 or xml_size > len(manifest_bytes):
        raise ValueError("Invalid AXML header")

    sp_off = xml_hdr
    sp_type, sp_hdr, sp_size, str_count, style_count, sp_flags, strings_start, styles_start = struct.unpack_from(
        "<HHIIIIII", manifest_bytes, sp_off
    )
    if sp_type != RES_STRING_POOL_TYPE or sp_hdr < 28 or styles_start != 0 or style_count != 0:
        raise ValueError("Expected UTF-16 StringPool without styles")
    if sp_flags & UTF8_FLAG:
        raise ValueError("UTF-8 StringPool is not supported by manifest patcher")

    strings_end = sp_off + sp_size
    strings: list[str] = []
    for i in range(str_count):
        rel = struct.unpack_from("<I", manifest_bytes, sp_off + sp_hdr + i * 4)[0]
        strings.append(_decode_utf16_string(manifest_bytes, sp_off + strings_start + rel, strings_end))

    pos = sp_off + sp_size
    res_ids: list[int] = []
    chunks: list[bytearray] = []
    while pos + 8 <= xml_size:
        c_type, c_hdr, c_size = struct.unpack_from("<HHI", manifest_bytes, pos)
        if c_size < 8 or pos + c_size > xml_size:
            raise ValueError(f"Invalid AXML chunk at {pos}")
        raw_chunk = bytearray(manifest_bytes[pos : pos + c_size])
        if c_type == RES_XML_RESOURCE_MAP_TYPE:
            if chunks:
                raise ValueError("Unexpected ResourceMap position")
            res_ids = list(struct.unpack_from(f"<{(c_size - c_hdr) // 4}I", raw_chunk, c_hdr))
        else:
            chunks.append(raw_chunk)
        pos += c_size

    old_res_count = len(res_ids)
    protected_indices: set[int] = set()
    android_ns_idx = -1
    air_activity_end_chunk_idx = -1
    air_activity_depth = -1
    depth = 0
    already_patched = False

    for ci, chunk in enumerate(chunks):
        c_type, c_hdr, _ = struct.unpack_from("<HHI", chunk, 0)
        if c_type == RES_XML_START_NAMESPACE_TYPE:
            _, uri = struct.unpack_from("<ii", chunk, c_hdr)
            if 0 <= uri < len(strings) and strings[uri] == ANDROID_NS_URI:
                android_ns_idx = uri
        elif c_type == RES_XML_START_ELEMENT_TYPE:
            depth += 1
            _, name_idx, attr_start, attr_size, attr_count = struct.unpack_from("<iiHHH", chunk, c_hdr)
            elem_name = strings[name_idx] if 0 <= name_idx < len(strings) else ""
            attrs_map: dict[str, tuple[int, int]] = {}
            for ai in range(attr_count):
                off = c_hdr + attr_start + ai * attr_size
                a_ns, a_name, _, _, _, _, val_data = struct.unpack_from("<iiiHBBi", chunk, off)
                val_type = chunk[off + 15]
                attr_name = strings[a_name] if 0 <= a_name < len(strings) else ""
                if elem_name == "manifest" and attr_name == "package" and a_ns == -1 and val_type == TYPE_STRING:
                    protected_indices.add(val_data)
                elif elem_name == "provider" and attr_name == "authorities" and val_type == TYPE_STRING:
                    protected_indices.add(val_data)
                if val_type == TYPE_STRING and 0 <= val_data < len(strings):
                    attrs_map[attr_name] = (val_data, a_ns)
            if elem_name == "activity" and "name" in attrs_map:
                act_name = strings[attrs_map["name"][0]]
                if act_name.endswith(".AIRAppEntry") or act_name == "AIRAppEntry":
                    air_activity_depth = depth
            if air_activity_depth != -1 and elem_name == "data" and "mimeType" in attrs_map:
                if strings[attrs_map["mimeType"][0]] == MIME_PSTOUCH:
                    already_patched = True
        elif c_type == RES_XML_END_ELEMENT_TYPE:
            _, name_idx = struct.unpack_from("<ii", chunk, c_hdr)
            elem_name = strings[name_idx] if 0 <= name_idx < len(strings) else ""
            if depth == air_activity_depth and elem_name == "activity":
                air_activity_end_chunk_idx = ci
                air_activity_depth = -1
            depth -= 1

    if already_patched:
        return manifest_bytes
    if android_ns_idx == -1:
        raise ValueError("Android XML namespace not found in AndroidManifest.xml")
    if air_activity_end_chunk_idx == -1:
        raise ValueError("Could not locate </activity> for AIRAppEntry in AndroidManifest.xml")

    # Insert any missing Android attribute names into the ResourceMap prefix.
    attr_indices: dict[str, int] = {}
    inserted_attrs: list[tuple[str, int]] = []
    for attr_name, res_id in REQUIRED_ATTRS:
        if res_id in res_ids:
            idx = res_ids.index(res_id)
            attr_indices[attr_name] = idx
        else:
            inserted_attrs.append((attr_name, res_id))

    if inserted_attrs:
        delta = len(inserted_attrs)
        for ci, chunk in enumerate(chunks):
            _shift_chunk_indices(chunk, old_res_count, delta)
        android_ns_idx = _shift_index(android_ns_idx, old_res_count, delta)
        protected_indices = {_shift_index(i, old_res_count, delta) for i in protected_indices}
        for offset, (attr_name, res_id) in enumerate(inserted_attrs):
            insert_at = old_res_count + offset
            strings.insert(insert_at, attr_name)
            res_ids.append(res_id)
            attr_indices[attr_name] = insert_at

    new_res_count = len(res_ids)

    def intern_string(value: str) -> int:
        for idx in range(new_res_count, len(strings)):
            if idx not in protected_indices and strings[idx] == value:
                return idx
        strings.append(value)
        return len(strings) - 1

    tag_intent_filter = intern_string("intent-filter")
    tag_action = intern_string("action")
    tag_category = intern_string("category")
    tag_data = intern_string("data")

    act_view = intern_string("android.intent.action.VIEW")
    act_edit = intern_string("android.intent.action.EDIT")
    cat_default = intern_string("android.intent.category.DEFAULT")
    cat_browsable = intern_string("android.intent.category.BROWSABLE")

    s_mime_pstouch = intern_string(MIME_PSTOUCH)
    s_mime_octet = intern_string("application/octet-stream")
    s_mime_any = intern_string("*/*")
    s_scheme_content = intern_string("content")
    s_scheme_file = intern_string("file")
    s_host_any = intern_string("*")
    s_patterns = {p: intern_string(p) for p in PSDX_PATTERNS}

    attr_name = attr_indices["name"]
    attr_mime = attr_indices["mimeType"]
    attr_scheme = attr_indices["scheme"]
    attr_host = attr_indices["host"]
    attr_path = attr_indices["pathPattern"]

    def build_filter(
        actions: list[int],
        categories: list[int],
        data_items: list[tuple[int, int]],
    ) -> list[bytearray]:
        out: list[bytearray] = [bytearray(_make_start_element(-1, tag_intent_filter, []))]
        for act in actions:
            out.append(bytearray(_make_start_element(-1, tag_action, [(android_ns_idx, attr_name, act)])))
            out.append(bytearray(_make_end_element(-1, tag_action)))
        for cat in categories:
            out.append(bytearray(_make_start_element(-1, tag_category, [(android_ns_idx, attr_name, cat)])))
            out.append(bytearray(_make_end_element(-1, tag_category)))
        for a_id, val_id in data_items:
            out.append(bytearray(_make_start_element(-1, tag_data, [(android_ns_idx, a_id, val_id)])))
            out.append(bytearray(_make_end_element(-1, tag_data)))
        out.append(bytearray(_make_end_element(-1, tag_intent_filter)))
        return out

    filter_1 = build_filter(
        [act_view, act_edit],
        [cat_default, cat_browsable],
        [(attr_mime, s_mime_pstouch), (attr_mime, s_mime_octet)],
    )
    filter_2 = build_filter(
        [act_view, act_edit],
        [cat_default, cat_browsable],
        [(attr_mime, s_mime_any), (attr_scheme, s_scheme_content), (attr_scheme, s_scheme_file), (attr_host, s_host_any)]
        + [(attr_path, s_patterns[p]) for p in PSDX_PATTERNS],
    )
    filter_3 = build_filter(
        [act_view, act_edit],
        [cat_default],
        [(attr_scheme, s_scheme_content), (attr_scheme, s_scheme_file), (attr_host, s_host_any)]
        + [(attr_path, s_patterns[p]) for p in PSDX_PATTERNS_LOWER],
    )

    inserted_chunks = filter_1 + filter_2 + filter_3
    chunks = chunks[:air_activity_end_chunk_idx] + inserted_chunks + chunks[air_activity_end_chunk_idx:]

    # Rebuild UTF-16 StringPool
    encoded_strings = bytearray()
    offsets: list[int] = []
    for s in strings:
        offsets.append(len(encoded_strings))
        encoded_strings.extend(_encode_utf16_string(s))
    while len(encoded_strings) % 4 != 0:
        encoded_strings.append(0)

    new_sp_flags = sp_flags & ~SORTED_FLAG
    new_strings_start = 28 + len(strings) * 4
    new_sp_size = new_strings_start + len(encoded_strings)
    sp_chunk = (
        struct.pack(
            "<HHIIIIII",
            RES_STRING_POOL_TYPE,
            28,
            new_sp_size,
            len(strings),
            0,
            new_sp_flags,
            new_strings_start,
            0,
        )
        + struct.pack(f"<{len(offsets)}I", *offsets)
        + bytes(encoded_strings)
    )

    rm_chunk = struct.pack(f"<HHI{len(res_ids)}I", RES_XML_RESOURCE_MAP_TYPE, 8, 8 + 4 * len(res_ids), *res_ids)
    body = sp_chunk + rm_chunk + b"".join(bytes(c) for c in chunks)
    return struct.pack("<HHI", RES_XML_TYPE, 8, 8 + len(body)) + body


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=pathlib.Path, help="input ZIP or encrypted AT64 bundle")
    parser.add_argument("--source", type=pathlib.Path, help="source APK required for AT64 input/output")
    parser.add_argument("--output", type=pathlib.Path, default=None, help="defaults to rewriting the bundle")
    args = parser.parse_args()

    raw_bundle = args.bundle.read_bytes()
    encrypted = raw_bundle.startswith(b"AT64")
    if encrypted:
        if not args.source:
            raise SystemExit("--source is required for AT64 bundles")
        raw_bundle = decrypt_bytes(args.source, raw_bundle)

    with zipfile.ZipFile(io.BytesIO(raw_bundle)) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]

    manifest_entry = "shell/AndroidManifest.xml"
    current_axml = next((data for info, data in entries if info.filename == manifest_entry), None)
    if current_axml is None:
        raise SystemExit(f"{manifest_entry} not found in bundle")

    patched_axml = patch_android_manifest_axml(current_axml)
    if patched_axml == current_axml:
        if args.output is None:
            print("bundle already carries the .psdx Open-with intent filters; nothing to do")
            return 0
        args.output.write_bytes(args.bundle.read_bytes())
        print(f"bundle already patched; copied unchanged to {args.output}")
        return 0

    if patch_android_manifest_axml(patched_axml) != patched_axml:
        raise SystemExit("patched AndroidManifest.xml is not idempotent")

    output = args.output or args.bundle
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for info, data in entries:
            if info.filename == manifest_entry:
                data = patched_axml
            archive.writestr(info.filename, data)
    result = buffer.getvalue()
    if output.suffix.lower() in {".at64", ".enc"} or (encrypted and args.output is None):
        if not args.source:
            raise SystemExit("--source is required to encrypt AT64 output")
        output.write_bytes(encrypt_bytes(args.source, result))
    else:
        output.write_bytes(result)

    print(f"patched {output} ({manifest_entry}: {len(current_axml)} -> {len(patched_axml)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
