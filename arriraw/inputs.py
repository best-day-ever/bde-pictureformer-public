"""Local inputs at mosaic, compressed-record or reconstructed RGB stages."""

import re
from pathlib import Path

import numpy as np
import OpenEXR

from . import cine, legacy, sensor, stills

STILLS = frozenset(
    [
        "3fr",
        "arq",
        "arw",
        "bay",
        "cap",
        "cr2",
        "cr3",
        "crw",
        "cs1",
        "dcr",
        "dng",
        "erf",
        "fff",
        "iiq",
        "k25",
        "kdc",
        "mef",
        "mos",
        "mrw",
        "nef",
        "nrw",
        "orf",
        "ori",
        "pef",
        "ptx",
        "raf",
        "raw",
        "rw2",
        "rwl",
        "rwz",
        "sr2",
        "srf",
        "srw",
        "x3f",
    ]
)


def read_rgb(path, *, full_frame=False):
    with OpenEXR.File(str(path), separate_channels=True) as image:
        channels = image.channels()
        if len(image.parts) != 1 or set(channels) not in (set("RGB"), set("RGBA")):
            raise ValueError("Expected one EXR part with RGB or RGBA channels")
        if full_frame:
            header = image.header()
            if not np.array_equal(header["dataWindow"], header["displayWindow"]):
                raise ValueError(
                    "RAW encoding requires matching EXR data and display windows"
                )
        planes = [channels[key] for key in "RGB"]
        if any(
            c.pixels.ndim != 2
            or c.pixels.dtype.kind != "f"
            or c.xSampling != 1
            or c.ySampling != 1
            for c in planes
        ):
            raise ValueError("Expected full-resolution half or float RGB channels")
        rgb = np.stack([c.pixels for c in planes], -1, dtype=np.float32)
    if not np.isfinite(rgb).all():
        raise ValueError("Non-finite RGB input")
    return rgb


def _exr(path, transfer):
    rgb = read_rgb(path)
    if transfer != "linear":
        raise ValueError("Invalid EXR transfer")
    return rgb, {
        "decoder": "OpenEXR",
        "format": "EXR",
        "frame": 0,
        "exr_transfer": transfer,
        "notes": [
            "Assumed scene-linear.",
            "Input RGB primaries retained. No sensor data. Alpha ignored.",
        ],
    }


def _sequence(folder, frame):
    entries = {}
    prefixes = set()
    extensions = set()
    for path in folder.iterdir():
        ext = path.suffix.lower()
        if (
            path.name.startswith(".")
            or ext not in (".ari", ".arx", ".dng")
            or not path.is_file()
        ):
            continue
        extensions.add(ext)
        match = re.fullmatch(r"(.*?)([0-9]+)", path.stem)
        if not match or int(match[2]) in entries:
            raise ValueError(
                "Expected one numbered RAW sequence with unique frame numbers"
            )
        prefixes.add(match[1])
        entries[int(match[2])] = path
    if len(prefixes) != 1 or len(extensions) != 1:
        raise ValueError("Choose a single numbered ARI, ARX or DNG sequence")
    numbers = sorted(entries)
    if not 0 <= frame < len(numbers):
        raise ValueError(f"RAW sequence frame outside 0–{len(numbers) - 1}")
    number = numbers[frame]
    reader = stills.read if extensions == {".dng"} else legacy.read
    samples, info = reader(entries[number])
    info.update(frame=frame, frames=len(numbers), sequence_number=number)
    missing = numbers[-1] - numbers[0] + 1 - len(numbers)
    if missing:
        info.update(sequence_missing=missing, sequence_offset=number - numbers[0])
    return samples, info


def read(
    path,
    frame=0,
    *,
    order=None,
    exr_transfer=None,
):
    if type(frame) is not int or frame < 0:
        raise ValueError("Frame must be a non-negative integer")
    path = Path(path)
    fmt = "sequence" if path.is_dir() else path.suffix[1:].lower()
    if order is not None and fmt != "mxf":
        raise ValueError("Packed bit order only applies to ARRIRAW MXF")
    if exr_transfer is not None and fmt != "exr":
        raise ValueError("--exr-transfer requires EXR input")
    if fmt == "mxf":
        return sensor.read_frame(path, frame, order or "lsb")
    if fmt == "cine":
        return cine.read(path, frame)
    if fmt == "sequence":
        return _sequence(path, frame)
    if frame:
        raise ValueError(
            "A still has one frame. Select an ARI, ARX or DNG sequence folder for --frame."
        )
    if fmt in ("ari", "arx"):
        return legacy.read(path)
    if fmt in STILLS:
        return stills.read(path)
    if fmt == "exr":
        rgb, info = _exr(path, exr_transfer or "linear")
    else:
        raise ValueError(
            "Unsupported input. Use ARRIRAW (ARI, ARX or MXF), Phantom CINE, a RAW still, a DNG folder or RGB EXR."
        )
    info.update(
        coding="rgb",
        sensor="",
        cfa=None,
        black_counts=[0] * 4,
        white_counts=1,
        wb_gains=[1.0] * 3,
        height=rgb.shape[0],
        width=rgb.shape[1],
    )
    return rgb, info


def check_recipe(meta, info, *, frame_override=False):
    """Do not carry camera-specific defaults across unrelated source types."""
    if not frame_override and meta.get("sequence_number") != info.get(
        "sequence_number"
    ):
        raise ValueError(
            "The saved sequence frame number no longer matches this index. "
            "Choose --frame explicitly to override it."
        )
    if info.get("coding") in legacy.CODINGS or meta.get("coding") in legacy.CODINGS:
        if (
            info.get("coding") not in legacy.CODINGS
            or meta.get("coding") not in legacy.CODINGS
            or meta.get("stored_cfa", meta.get("cfa")) != info.get("cfa")
            or any(
                meta.get(k) != info.get(k)
                for k in ("sensor", "width", "height", "black_counts", "white_counts")
            )
        ):
            raise ValueError(
                "Recipe and input require matching 12-bit ARRIRAW sensor, layout and calibration"
            )
        return
    if info.get("coding") in ("packed13", "hde13") and meta.get("coding") in (
        None,
        "packed13",
        "hde13",
    ):
        return
    # Older recipes predate the layout field. Only colour DNG and X-Trans
    # were supported as RGB stills at that point.
    if meta.get("layout") != info.get("layout") and (
        meta.get("layout") is not None
        or info.get("layout") not in ("linear DNG", "X-Trans")
    ):
        raise ValueError("Recipe and input have different still layouts")
    keys = (
        "coding",
        "format",
        "cfa",
        "white_counts",
        "black_counts",
        "exr_transfer",
        "input_color_space",
        "black_code",
        "white_code",
    )
    if any(meta.get(k) != info.get(k) for k in keys):
        raise ValueError(
            "Recipe and input have different source formats or calibration"
        )
