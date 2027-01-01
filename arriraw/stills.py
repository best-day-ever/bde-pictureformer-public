# This product includes DNG technology under license by Adobe.
"""Read visible Bayer counts, camera RGB or capture metadata from a RAW still."""

import math
from pathlib import Path

import numpy as np

from arriraw.exif import metadata
from arriraw.packed import _bayer_grid

__all__ = ["metadata", "read"]

_UNITY_WB = (1.0, 1.0, 1.0)


def _as_shot(raw, notes):
    wb = raw.camera_whitebalance
    rgb = [float(wb[raw.color_desc.index(color)]) for color in b"RGB"] if wb else []
    if rgb and all(math.isfinite(gain) and gain > 0 for gain in rgb):
        gains = [gain / rgb[1] for gain in rgb]
        if all(math.isfinite(gain) and gain > 0 for gain in gains):
            return gains
    notes.append("As-shot white balance unavailable. Using unity gains.")
    return list(_UNITY_WB)


def _levels(raw, indices):
    offsets = raw.black_level_per_channel
    black = [int(offsets[index]) for index in indices]
    white = int(raw.white_level)
    if white > 65535 or not all(0 <= level < white for level in black):
        raise ValueError("Invalid RAW black or white levels")
    return black, white


def _read_bayer(raw, image, info):
    height, width = image.shape
    if min(height, width) < 2:
        raise ValueError("RAW Bayer image is smaller than one CFA tile")
    sizes = raw.sizes
    # raw_color addresses the full buffer. The mosaic starts at the margins.
    tile = [
        raw.raw_color(sizes.top_margin + row, sizes.left_margin + col)
        for row in range(2)
        for col in range(2)
    ]
    desc = raw.color_desc
    if any(index < 0 or index >= len(desc) for index in tile):
        raise ValueError("Invalid RAW CFA color indices")
    cfa = bytes(desc[index] for index in tile).decode("ascii", errors="replace")
    if cfa not in ("RGGB", "GRBG", "GBRG", "BGGR"):
        raise ValueError("Unsupported RAW CFA. Expected an RGB Bayer mosaic")
    black, white = _levels(raw, [tile[index] for index in _bayer_grid(cfa)])
    if height % 2:
        info["notes"].append("Trimmed the last row to keep whole Bayer tiles.")
    if width % 2:
        info["notes"].append("Trimmed the last column to keep whole Bayer tiles.")
    info.update(coding="bayer", cfa=cfa, black_counts=black, white_counts=white)
    return image[: height - height % 2, : width - width % 2]


def _process_rgb(rawpy, raw, layout, notes):
    rgb = raw.postprocess(
        use_camera_wb=False,
        use_auto_wb=False,
        user_wb=[1.0, 1.0, 1.0, 1.0],
        output_color=rawpy.ColorSpace.raw,
        output_bps=16,
        user_flip=0,
        no_auto_bright=True,
        adjust_maximum_thr=0.0,
        gamma=(1.0, 1.0),
    )
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint16 or not rgb.size:
        raise ValueError(f"LibRaw did not return 16-bit RGB for the {layout} image")
    notes.extend(
        [
            f"LibRaw developed the {layout} image to camera RGB.",
            "The linear result uses unity white balance and clips to the 16-bit range.",
        ]
    )
    return rgb.astype(np.float32) / np.float32(65535)


def _read_linear_dng(raw, image, notes):
    black, white = _levels(raw, (0, 1, 2))
    offsets = np.asarray(black, dtype=np.float32)
    # LibRaw stores the three channels in the first three slots of its stack.
    rgb = image[:, :, :3].astype(np.float32)
    rgb -= offsets
    rgb /= white - offsets
    notes.append("Stored linear DNG RGB with black subtracted and white normalized.")
    return rgb


def _read_monochrome(raw, image, notes):
    (black,), white = _levels(raw, (0,))
    plane = (image.astype(np.float32) - black) / (white - black)
    notes.append("Monochrome RAW normalized and repeated across the RGB channels.")
    return np.repeat(plane[:, :, None], 3, axis=2)


def _decode(rawpy, raw, fmt, *, metadata_only=False):
    info = {
        "format": fmt,
        # RawPy 0.28 exposes no camera make or model.
        "sensor": "",
        "frame": 0,
        "decoder": "LibRaw",
        "orientation": int(raw.sizes.flip),
        "notes": [],
    }
    try:
        image = raw.raw_image_visible
    except RuntimeError as exc:
        raise ValueError("LibRaw did not expose a visible 16-bit RAW buffer") from exc
    if not image.size or image.dtype != np.uint16:
        raise ValueError("Expected a non-empty 16-bit visible RAW image")
    pattern = raw.raw_pattern
    if image.ndim == 2 and pattern is not None and pattern.shape == (2, 2):
        samples = _read_bayer(raw, image, info)
        info["wb_gains"] = _as_shot(raw, info["notes"])
        if not metadata_only:
            samples = samples.copy()
    else:
        notes = info["notes"]
        gains = list(_UNITY_WB)
        if (
            image.ndim == 2
            and raw.num_colors == 1
            and pattern is not None
            and pattern.shape == (1, 1)
        ):
            # RawPy's 1×1 pattern denotes a plane without a CFA.
            info["layout"] = "monochrome"
            samples = image if metadata_only else _read_monochrome(raw, image, notes)
        elif raw.num_colors != 3 or raw.color_desc.rstrip(b"\0") not in (
            b"RGB",
            b"RGBG",
        ):
            raise ValueError("Unsupported RAW still color channels")
        elif (
            image.ndim == 2
            and pattern is not None
            and pattern.shape == (6, 6)
            and np.bincount(pattern.ravel()).tolist() == [8, 20, 8]
        ):
            gains = _as_shot(raw, notes)
            info["layout"] = "X-Trans"
            samples = (
                image if metadata_only else _process_rgb(rawpy, raw, "X-Trans", notes)
            )
        elif pattern is None and image.ndim == 3 and image.shape[2] in (3, 4):
            if fmt == "DNG":
                gains = _as_shot(raw, notes)
                info["layout"] = "linear DNG"
                samples = (
                    image if metadata_only else _read_linear_dng(raw, image, notes)
                )
            else:
                # Unpacked stacks can require additional processing in LibRaw.
                info["layout"] = "stacked RAW"
                samples = (
                    image
                    if metadata_only
                    else _process_rgb(rawpy, raw, "stacked RAW", notes)
                )
        else:
            raise ValueError("Unsupported RAW still layout")
        info.update(
            coding="rgb", cfa=None, black_counts=[0] * 4, white_counts=1, wb_gains=gains
        )
    info.update(height=samples.shape[0], width=samples.shape[1])
    return (None if metadata_only else samples), info


def read(path, *, metadata_only=False) -> tuple[np.ndarray | None, dict]:
    """Return owned samples and metadata in stored orientation (LibRaw flip code)."""
    try:
        import rawpy
    except ImportError as exc:
        raise ValueError("RAW still input requires rawpy 0.28.0") from exc

    path = Path(path)
    fmt = path.suffix[1:].upper()
    try:
        with rawpy.imread(str(path)) as raw:
            return _decode(rawpy, raw, fmt, metadata_only=metadata_only)
    except (rawpy.LibRawError, rawpy.NotSupportedError, NotImplementedError) as exc:
        raise ValueError(
            f"LibRaw could not decode {fmt or 'RAW'} still: {exc}"
        ) from exc
