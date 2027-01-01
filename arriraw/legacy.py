"""ALEV3 ARRIRAW. Decode stored mosaics, keeping the active rectangle as metadata."""

import math
import os
import struct

import numpy as np

from . import hde

HEADER_SIZE = 4096
_UNSET = 0xFFFFFFFF
_CAMERAS = {
    2: "ALEXA",
    3: "ALEXA 65",
    4: "ALEXA Mini",
    8: "ALEXA LF",
    9: "ALEXA Mini LF",
}
_VERSION = {"ARI": (b"ARRI", 1), "ARX": (b"CDXA", 6), "MXF": (b"ARRI", 66)}
CODINGS = ("packed12", "hde12")
# Relative exposure for an EI 800 reference, before the adjustable EI / 800.
SCALE = 65535 / (0.18 * 800 / 4)  # RDD 31 §5.5


def header(data, container, frame=0):
    """RDD 30 §§6.1–6.2 and observed extensions. Never expose free-text fields."""
    if len(data) != HEADER_SIZE:
        raise ValueError("Incomplete ARRIRAW header")
    magic, endian, length, version = struct.unpack_from("<4s3I", data)
    defined, w, h, layout, space = struct.unpack_from("<5I", data, 16)
    if (
        (magic, layout) != _VERSION[container]
        or (endian, length, version, space) != (0x78563412, HEADER_SIZE, 3, 1)
        or defined not in (60, 68)
    ):
        raise ValueError("Unsupported ARRIRAW header or sample layout")
    if not (0 < w <= 8192 and 0 < h <= 6144 and w % 8 == h % 2 == 0):
        raise ValueError("Invalid 12-bit ARRIRAW dimensions")
    x, y, aw, ah = struct.unpack_from("<4I", data, 36)
    if not (0 < aw <= w - x and 0 < ah <= h - y):
        raise ValueError("Invalid ARRIRAW active image area")
    content, processing, kelvin, tint, red, green, blue, baked, ei, black = (
        struct.unpack_from("<3I4f3I", data, 84)
    )
    device, camera = struct.unpack_from("<II", data, 352)
    if not (224 <= content <= 268 and 8 <= device <= 528 and processing in (4, 5)):
        raise ValueError("Unsupported ARRIRAW metadata version")
    if baked != 0:
        raise ValueError("Expected ARRIRAW without baked white balance")
    if camera not in _CAMERAS or (container == "MXF" and camera not in (4, 9)):
        raise ValueError("Unrecognized legacy ARRIRAW camera")
    name = _CAMERAS[camera]
    # The firmware field can contain other identifying text. Only use its family.
    if camera == 2:
        if data.startswith(b"AlexaSXT_", 736):
            name = "ALEXA SXT"
        elif data.startswith(b"AlexaX_", 736):
            name = "ALEXA XT"
    old = content == 224
    if (old and camera != 2) or (not old and content < 236):
        raise ValueError("Missing legacy camera filter layout")
    layout_tag = b"GRBG" if old else data[316:320]
    if layout_tag not in (b"GRBG", b"GBRG", b"BGGR", b"RGGB"):
        raise ValueError("Invalid ARRIRAW colour filter array")
    if black not in (_UNSET, 256):
        raise ValueError("Unsupported legacy ARRIRAW black level")
    if not (
        25 <= ei <= 25600
        and 2000 <= kelvin <= 11000
        and math.isfinite(tint)
        and all(0.01 <= v <= 16 for v in (red, green, blue))
    ):
        raise ValueError("Invalid ARRIRAW exposure or white balance metadata")
    black_source = "RDD 31" if black == _UNSET else "header"
    return {
        "coding": "hde12" if container == "ARX" else "packed12",
        "format": "ARRIRAW 12-bit",
        "decoder": f"{name} · {container}",
        "container": container,
        "sensor": name,
        "frame": frame,
        "width": w,
        "height": h,
        "active_area": [x, y, aw, ah],
        "cfa": layout_tag.decode("ascii"),
        "cfa_source": "RDD 30" if old else "header",
        "black_al": 256,
        "max_al": 4095,
        "code_max": 4095,
        "black_counts": [256] * 4,
        "white_counts": 65503,
        "wb_gains": [red, green, blue],
        "ei": ei,
        "kelvin": kelvin,
        "tint": tint,
        "notes": [
            f"Black 256 ({black_source})",
            f"EI {ei} · {kelvin} K · tint {tint:g}",
            f"Active {aw} × {ah} at {x}, {y}. Full stored raster.",
            "No unit calibration or camera matrix applied by default.",
        ],
    }


def unpack(payload, info):
    """One packed frame. The older MXF and standalone files use different orders."""
    w, h = info["width"], info["height"]
    if len(payload) != w * h * 3 // 2:
        raise ValueError("Unexpected 12-bit ARRIRAW payload length")
    codes = np.empty((h, w), dtype=np.uint16)
    if info["container"] == "MXF":
        # Mini / Mini LF private MXF wrapping. Two consecutive codes, LSB first.
        triples = np.frombuffer(payload, np.uint8).reshape(-1, 3)
        pairs = codes.reshape(-1, 2)
        mid = triples[:, 1].astype(np.uint16)
        pairs[:, 0] = triples[:, 0] | ((mid & 15) << 8)
        pairs[:, 1] = (mid >> 4) | np.left_shift(triples[:, 2], 4, dtype=np.uint16)
    else:
        # RDD 31 §5.1.2. Read MSB-first within little-endian 32-bit words.
        # The earlier sample of each adjacent pair is the lower half-word.
        words = np.frombuffer(payload, "<u4").reshape(-1, 3)
        groups = codes.reshape(-1, 8)
        for sample in range(8):
            word, skip = divmod(sample * 12, 32)
            shift = 20 - skip
            if shift >= 0:
                value = words[:, word] >> shift
            else:
                value = (words[:, word] << -shift) | (
                    words[:, word + 1] >> (32 + shift)
                )
            groups[:, sample ^ 1] = value & 4095
    return codes


def read(path):
    """Read one .ari or .arx. Leave trailing LUT and calibration blocks untouched."""
    with open(path, "rb") as file:
        data = file.read(HEADER_SIZE)
        info = header(data, path.suffix[1:].upper())
        w, h = info["width"], info["height"]
        start, size = struct.unpack_from("<II", data, 68)
        if start < HEADER_SIZE or start + size > file.seek(0, os.SEEK_END):
            raise ValueError("Invalid ARRIRAW image offset or truncated image data")
        file.seek(start)
        if info["coding"] == "hde12":
            # Observed CDXA frames put a 24-byte HXAR wrapper in the image area.
            limit = 53 + 2 * h * (8 + 36 * ((w + 31) // 32))
            if not 53 <= size - 24 <= limit or file.read(24)[:20] != struct.pack(
                ">4s4I", b"HXAR", 16, 0, 66, 1
            ):
                raise ValueError("Unsupported ARX wrapper or HDE size")
            codes = hde.decode(file.read(size - 24), w, h, info["cfa"], bits=12)
        else:
            if size != w * h * 3 // 2:
                raise ValueError("ARRIRAW image size disagrees with dimensions")
            codes = unpack(file.read(size), info)
    return codes, info
