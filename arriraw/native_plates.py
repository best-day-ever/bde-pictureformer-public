# /// script
# requires-python = ">=3.11"
# dependencies = ["rawpy==0.28.0", "numpy>=1.26,<3"]
# ///
"""Extract four pinned RAW photographs as lossless upright Bayer crops."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import rawpy

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arriraw.light_cases import CASES

PLATES = {
    "neon": ("33920.ARW", (480, 1560, 3072, 2560), "GBRG"),
    "seoul": ("53031.arw", (1780, 1540, 3456, 3456), "GBRG"),
    "leaves": ("18226.NEF", (1412, 180, 3456, 2592), "RGGB"),
    "plumage": ("56054.CR3", (1552, 1420, 4096, 3072), "RGGB"),
}
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
CHANGES = (
    "Visible Bayer mosaic rotated upright as needed and cropped on even-aligned "
    "site boundaries. Original photosite counts stored as row-major "
    "little-endian unsigned 16-bit integers."
)
TURNS = {0: 0, 3: 2, 5: 1, 6: 3}


def white_thresholds(white, black, camera_white):
    """Use valid per-channel camera whites when lower than LibRaw's white."""
    return [
        min(white, int(camera_white[c]))
        if camera_white is not None and c < len(camera_white) and camera_white[c] > b
        else white
        for c, b in enumerate(black)
    ]


def native_crop(raw, crop, expected_cfa):
    """Return owned original counts and matching upright tile metadata."""
    if np.shape(raw.raw_pattern) != (2, 2):
        raise ValueError("Expected a 2x2 Bayer mosaic")
    image = raw.raw_image_visible
    colors = raw.raw_colors_visible
    if image.ndim != 2 or image.shape != colors.shape:
        raise ValueError("Expected matching visible Bayer planes")
    if image.dtype.kind != "u" or image.dtype.itemsize != 2:
        raise ValueError("Expected unsigned 16-bit photosite counts")
    if raw.sizes.flip not in TURNS:
        raise ValueError(f"Unsupported LibRaw orientation {raw.sizes.flip}")

    turns = TURNS[raw.sizes.flip]
    image = np.rot90(image, turns)
    colors = np.rot90(colors, turns)
    x, y, w, h = crop
    if (
        any(n % 2 for n in crop)
        or min(x, y) < 0 or min(w, h) < 2
        or x + w > image.shape[1] or y + h > image.shape[0]
    ):
        raise ValueError("Expected an even-aligned crop within the upright mosaic")
    image = image[y : y + h, x : x + w]
    colors = colors[y : y + h, x : x + w]

    black = [int(b) for b in raw.black_level_per_channel]
    white = int(raw.white_level)
    scale = white - black[0]
    if scale <= 0:
        raise ValueError("Expected a positive common code scale")
    limits = white_thresholds(white, black, raw.camera_white_level_per_channel)
    tile = [int(c) for c in colors[:2, :2].ravel()]
    if any(not (0 <= c < len(black) and c < len(raw.color_desc)) for c in tile):
        raise ValueError("Invalid Bayer colour index")
    cfa = "".join(chr(raw.color_desc[c]) for c in tile)
    if cfa != expected_cfa:
        raise ValueError(f"Expected upright {expected_cfa} CFA, found {cfa}")

    at_white = 0
    for (dy, dx), c in np.ndenumerate(colors[:2, :2]):
        if not np.all(colors[dy::2, dx::2] == c):
            raise ValueError("Visible CFA does not repeat within the Bayer crop")
        at_white += int(np.count_nonzero(image[dy::2, dx::2] >= limits[c]))

    info = {
        "crop": list(crop),
        "turns": turns,
        "cfa": cfa,
        "black": [black[c] for c in tile],
        "white": [limits[c] for c in tile],
        "scale": scale,
        "atWhite": at_white,
    }
    # Copy before closing the decoder. Rotating and cropping may leave negative
    # strides, so explicitly give the file a contiguous row-major byte order.
    return np.array(image, dtype="<u2", order="C", copy=True), info


def source_metadata(case, info, digest):
    camera, credit, *_ = case["source"].split(" · ")
    return {
        "camera": camera,
        "credit": credit,
        "url": "https://discuss.pixls.us/t/" + case["topic"],
        "license": LICENSE,
        "changes": CHANGES,
        "rawFile": case["file"],
        "rawSHA256": case["sha"],
        **info,
        "digest": digest,
    }


def extract(source, output):
    if output.exists():
        raise FileExistsError("Output directory must be new")

    # Verify all sources before decoding any of them or creating the output.
    cases = {case["file"]: case for case in CASES}
    for name, _, _ in PLATES.values():
        with (source / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != cases[name]["sha"]:
            raise ValueError(f"Expected original RAW for {name} (SHA-256 mismatch)")

    output.mkdir()
    sources = {}
    for key, (name, crop, cfa) in PLATES.items():
        with rawpy.imread(str(source / name)) as raw:
            mosaic, info = native_crop(raw, crop, cfa)
        data = mosaic.tobytes(order="C")
        (output / (key + ".raw")).write_bytes(data)
        sources[key] = source_metadata(cases[name], info, hashlib.sha256(data).hexdigest())
        print(
            f"{key}.raw: {mosaic.shape[1]}x{mosaic.shape[0]} {info['cfa']}, "
            f"black={info['black']}, scale={info['scale']}, "
            f"white thresholds={info['white']}, "
            f"sites at/above white={info['atWhite']}/{mosaic.size}, "
            f"counts=[{mosaic.min()}, {mosaic.max()}]"
        )
    (output / "sources.json").write_text(
        json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Folder with the four original RAWs")
    parser.add_argument("output", type=Path, help="New output folder")
    args = parser.parse_args()
    extract(args.source, args.output)


if __name__ == "__main__":
    main()
