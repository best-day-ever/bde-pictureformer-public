"""Streaming reader for single-picture RDD 54 and legacy Mini ARRIRAW MXF.

Skip essence via seek. Read only the header sets needed to interpret the mosaic.
No generic MXF demux, indexing, orientation, edit lists or SDK processing.
"""

import io
import math
import operator
import os
import struct
from dataclasses import dataclass

from . import legacy

MINI_DESCRIPTOR = bytes.fromhex("060e2b340253010d0f01010101010100")
MINI_METADATA = bytes.fromhex("060e2b340213010d0f01040201010100")
MINI_HEADER = bytes.fromhex("060e2b340101010d0f01040101010100")
MINI_PICTURE = bytes.fromhex("060e2b340102010d0f01030101010100")
MINI_CODING = bytes.fromhex("060e2b340401010d0f01020201010100")
PRIMER = bytes.fromhex("060e2b34020501010d01020101050100")
PICTURE = bytes.fromhex("060e2b34010201010d01030115")
DESCRIPTOR = bytes.fromhex("060e2b34025301010d01010101012700")
RAW = bytes.fromhex("060e2b34025301010e17010101000000")
COLOR = bytes.fromhex("060e2b34025301010e1701020a000000")
SENSOR = bytes.fromhex("060e2b34025301010e17010207000000")
TEXTURE = bytes.fromhex("060e2b34025301010e17010204000000")
PACKED13 = bytes.fromhex("060e2b340401010d0401020102010103")
HDE13 = bytes.fromhex("060e2b340401010d0401020102010202")
CFA = {
    bytes.fromhex(f"060e2b340401010d0e17010101{i:02x}0000"): name
    for i, name in enumerate(("GRBG", "GBRG", "BGGR", "RGGB"), start=1)
}
# ARRIRAW metadata properties used by the reader.
FIELDS = {
    "010101": "layout",
    "010102": "calibration",
    "010104": "black_al",
    "010105": "max_al",
    "020103": "flip",
    "020104": "flop",
    "020a01": "wb_applied",
    "020a03": "look_applied",
    "020701": "sensor",
    "020402": "texture",
}
PROPERTIES = {
    bytes.fromhex(f"060e2b340101010e0e1701{suffix}0000"): name
    for suffix, name in FIELDS.items()
}


def read_exact(file, n):
    data = file.read(n)
    if len(data) != n:
        raise ValueError("Short read")
    return data


def klvs(file):
    size = file.seek(0, os.SEEK_END)
    file.seek(0)
    while file.tell() < size:
        key = read_exact(file, 16)
        if not key.startswith(b"\x06\x0e\x2b\x34"):
            raise ValueError("Expected an MXF KLV key")
        first = read_exact(file, 1)[0]
        if first < 128:
            length = first
        elif 129 <= first <= 136:
            length = int.from_bytes(read_exact(file, first - 128), "big")
        else:
            raise ValueError("Unsupported BER length")
        start = file.tell()
        if length > size - start:
            raise ValueError("Truncated MXF item")
        yield key, start, length
        file.seek(start + length)


def primer(data):
    if len(data) < 8:
        raise ValueError("Short primer")
    count, width = struct.unpack_from(">II", data)
    if width != 18 or len(data) != 8 + width * count:
        raise ValueError("Malformed MXF primer")
    table = dict(struct.iter_unpack(">H16s", data[8:]))
    if len(table) != count:
        raise ValueError("Duplicate local tag in primer")
    return table


def local_set(data):
    tags = {}
    i = 0
    while i < len(data):
        if len(data) - i < 4:
            raise ValueError("Truncated tag")
        tag, n = struct.unpack_from(">HH", data, i)
        i += 4
        if n > len(data) - i or tag in tags:
            raise ValueError("Invalid local set")
        tags[tag] = data[i : i + n]
        i += n
    return tags


def uint(value, width=4):
    if len(value) != width:
        raise ValueError("Missing or malformed MXF numeric field")
    return int.from_bytes(value, "big")


@dataclass(frozen=True)
class Frame:
    info: dict
    offset: int
    length: int

    def payload(self, file):
        file.seek(self.offset)
        return read_exact(file, self.length)


def capture(file, items):
    """RDD 55 FrameCapture universal set, scoped to this content package."""
    fields = {3: ("ei", ">I"), 5: ("kelvin", ">H"), 6: ("tint", ">f")}
    prefix = bytes.fromhex("060e2b340101010e0e1701020e")
    for key, _, size in items:
        if key.startswith(PICTURE) or key[8:13] == bytes.fromhex("0d01030104"):
            break
        if key[8:13] != bytes.fromhex("0d01030117") or key[14] != 15:
            continue
        if size > 4_194_304:
            raise ValueError("Oversized supplemental data")
        block = io.BytesIO(read_exact(file, size))
        for group, _, length in klvs(block):
            if group != bytes.fromhex("060e2b34020101010e1701020e000000"):
                continue
            nested = io.BytesIO(read_exact(block, length))
            result = {}
            for tag, _, n in klvs(nested):
                if not tag.startswith(prefix) or tag[13] not in fields:
                    continue
                name, fmt = fields[tag[13]]
                if n != struct.calcsize(fmt) or name in result:
                    raise ValueError("Invalid frame capture item")
                (value,) = struct.unpack(fmt, read_exact(nested, n))
                if not math.isfinite(value):
                    raise ValueError("Nonfinite frame capture item")
                result[name] = value
            return result
    return {}


def _mini_header(data, mapping):
    """Two-byte local keys with BER lengths. Padding tags may repeat."""
    header = None
    i = 0
    while i < len(data):
        if i + 3 > len(data):
            raise ValueError("Truncated Mini metadata")
        tag, n = struct.unpack_from(">HB", data, i)
        i += 3
        if n >= 128:
            width = n - 128
            if not 1 <= width <= 8 or width > len(data) - i:
                raise ValueError("Invalid Mini metadata length")
            n = int.from_bytes(data[i : i + width], "big")
            i += width
        if n > len(data) - i:
            raise ValueError("Truncated Mini metadata item")
        if mapping.get(tag) == MINI_HEADER:
            if header is not None or n != legacy.HEADER_SIZE:
                raise ValueError("Invalid or duplicate Mini ARRIRAW header")
            header = data[i : i + n]
        i += n
    if header is None:
        raise ValueError("Missing embedded Mini ARRIRAW header")
    return header


def _mini_frame(sets, frame, start, length):
    desc = sets.get(MINI_DESCRIPTOR, {})
    if desc.get(0x3201) != MINI_CODING or uint(desc.get(0x3301, b"")) != 12:
        raise ValueError("Expected 12-bit Mini ARRIRAW picture coding")
    info = legacy.header(sets.get(MINI_METADATA, b""), "MXF", frame)
    if (uint(desc.get(0x3203, b"")), uint(desc.get(0x3202, b""))) != (
        info["width"],
        info["height"],
    ):
        raise ValueError("Mini descriptor and ARRIRAW dimensions disagree")
    head = uint(desc.get(0x3213, b""))
    tail = uint(desc.get(0x3214, b""))
    n = length - head - tail
    if n != info["width"] * info["height"] * 3 // 2:
        raise ValueError("Mini picture byte count disagrees with padding or dimensions")
    return Frame(info, start + head, n)


def locate(file, frame=0, *, package=None):
    """Locate a zero-based stored frame. Accept a single unambiguous descriptor."""
    if isinstance(frame, bool):
        raise TypeError("Frame number must be an integer")
    frame = operator.index(frame)
    if frame < 0:
        raise ValueError("Frame number must be nonnegative")
    sets, fields, mapping = {}, {}, {}
    seen = 0
    items = klvs(file) if package is None else iter(package)
    for key, start, length in items:
        if key in (MINI_DESCRIPTOR, MINI_METADATA):
            if key in sets or length > 4_194_304 or DESCRIPTOR in sets or seen:
                raise ValueError("Ambiguous or oversized Mini metadata")
            data = read_exact(file, length)
            sets[key] = (
                local_set(data)
                if key == MINI_DESCRIPTOR
                else _mini_header(data, mapping)
            )
        elif key == MINI_PICTURE:
            if DESCRIPTOR in sets:
                raise ValueError("Ambiguous MXF picture descriptors")
            if seen == frame:
                return _mini_frame(sets, frame, start, length)
            seen += 1
        elif key.startswith(PICTURE) and key[14] == 0x1C:
            if MINI_DESCRIPTOR in sets or MINI_METADATA in sets:
                raise ValueError("Mixed ARRIRAW picture types")
            if key[13] != 1:
                raise ValueError("Expected a single picture element")
            if seen == frame:
                break
            seen += 1
        elif key.startswith(PICTURE) and MINI_METADATA in sets:
            raise ValueError("This Mini MXF picture is not ARRIRAW")
        elif not seen and key in (PRIMER, DESCRIPTOR, RAW, COLOR, SENSOR, TEXTURE):
            if key in sets or length > 4_194_304:
                raise ValueError("Multiple or oversized MXF metadata sets")
            data = read_exact(file, length)
            if key == PRIMER:
                mapping = primer(data)
                sets[key] = mapping
                continue
            tags = local_set(data)
            sets[key] = tags
            for tag, value in tags.items():
                name = PROPERTIES.get(mapping.get(tag))
                if name:
                    if name in fields:
                        raise ValueError(f"Ambiguous {name} field")
                    fields[name] = value
    else:
        raise ValueError(
            f"No RDD 54 or legacy ARRIRAW picture at frame {frame}. Check the format and frame index."
        )
    desc = sets.get(DESCRIPTOR, {})
    coding = {PACKED13: "packed13", HDE13: "hde13"}.get(desc.get(0x3201))
    if not coding:
        raise ValueError("Expected 13-bit ARRIRAW in a generic picture descriptor")
    cfa = CFA.get(fields.get("layout"))
    if not cfa or RAW not in sets:
        raise ValueError("Unrecognized or missing CFA layout")
    w = uint(desc.get(0x3203, b""))
    h = uint(desc.get(0x3202, b""))
    if not (0 < w <= 8192 and 0 < h <= 6144 and w % 2 == h % 2 == 0):
        raise ValueError("Unsupported stored dimensions")
    zero = bytes(4)
    head = uint(desc.get(0x3213, zero))
    tail = uint(desc.get(0x3214, zero))
    n = length - head - tail
    if n <= 0 or (coding == "packed13" and n * 8 != w * h * 13):
        raise ValueError("Frame byte count disagrees with dimensions or padding")
    # RDD 51 frame and plane headers, two plane rows per raster row,
    # and at most 36 bytes for each group of 16 samples in this profile.
    if coding == "hde13" and n > 53 + 2 * h * (8 + 36 * ((w + 31) // 32)):
        raise ValueError("Oversized HDE frame for stored dimensions")
    info = {
        "coding": coding,
        "width": w,
        "height": h,
        "cfa": cfa,
        "frame": frame,
        "calibration_bytes": len(fields.get("calibration", b"")),
    }
    for name in ("wb_applied", "look_applied", "flip", "flop"):
        info[name] = bool(uint(fields[name], 1)) if name in fields else None
    for name in ("sensor", "texture"):
        info[name] = fields.get(name, b"").decode("utf-16-be").rstrip("\0")
    for name in ("black_al", "max_al"):
        info[name] = uint(fields[name]) if name in fields else None
    info.update(capture(file, items))
    return Frame(info, start + head, n)
