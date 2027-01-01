"""ARRIRAW ingest and signed, scene-linear sensor RGB reconstruction."""

from collections.abc import Mapping

import numpy as np

from . import hde, legacy, mxf
from .packed import _CHANNELS, _bayer_grid, linearize, split_planes, unpack13

_PLANE_ROWS_PER_BLOCK = 128


def read_frame(path, frame=0, order="lsb") -> tuple[np.ndarray, dict]:
    """Read one stored frame as a uint16 mosaic and its MXF metadata."""
    # Keep one Mini audio/metadata package in the read-ahead buffer on network volumes.
    with open(path, "rb", buffering=65536) as file:
        return read_stream(file, frame, order)


def read_stream(file, frame=0, order="lsb"):
    """Read from an already open seekable file."""
    return read_item(file, mxf.locate(file, frame), order)


def read_item(file, item, order):
    info = item.info
    if info["coding"] == "packed12":
        if order != "lsb":
            raise ValueError("Legacy Mini MXF requires LSB-first 12-bit data")
        return legacy.unpack(item.payload(file), info), info
    if info["wb_applied"] or info["look_applied"]:
        raise ValueError("Unexpected white balance or look flag on raw input")
    payload = item.payload(file)
    if info["coding"] == "hde13":
        if order != "lsb":
            raise ValueError("Packed bit order does not apply to HDE")
        codes = hde.decode(payload, info["width"], info["height"], info["cfa"])
    else:
        codes = unpack13(payload, info["width"], info["height"], order=order)
    maximum = info["max_al"]
    if maximum is not None and (not 0 < maximum <= 8191 or codes.max() > maximum):
        raise ValueError("Invalid declared maximum or photosite codes above it")
    return codes, info


def black_levels(info) -> tuple[float, float, float, float] | None:
    """Return the header's black level in linear counts for R, Gr, Gb, and B."""
    black_al = info.get("black_al")
    if black_al is None:
        return None
    black = float(linearize(black_al).item())
    return black, black, black, black


def planes(codes, cfa, black) -> dict[str, np.ndarray]:
    """Linearize codes and subtract four finite black offsets in R, Gr, Gb, B order."""
    offsets = np.asarray(black)
    if (
        offsets.shape != (4,)
        or offsets.dtype.kind not in "fiu"
        or not np.all(np.abs(offsets.astype(np.float64)) <= np.finfo(np.float32).max)
    ):
        raise ValueError(
            "Expected four finite linear black offsets in R, Gr, Gb, B order"
        )

    result = {}
    for (name, samples), offset in zip(
        split_planes(codes, cfa).items(), offsets.astype(np.float32)
    ):
        values = linearize(samples).astype(np.float32)
        values -= offset
        result[name] = values
    return result


def _average(first, second):
    return first * np.float32(0.5) + second * np.float32(0.5)


def _adjacent(start, stop, size, source_parity):
    """Find the source indices on either side of the opposite parity grid."""
    index = np.arange(start, stop)
    return np.maximum(index - source_parity, 0), np.minimum(
        index + 1 - source_parity, size - 1
    )


def _fill_color(output, values, position, start, stop):
    height, width = values.shape
    source_row, source_col = divmod(position, 2)
    row_near, row_far = _adjacent(start, stop, height, source_row)
    col_near, col_far = _adjacent(0, width, width, source_col)

    direct = values[start:stop]
    vertical = _average(values[row_near], values[row_far])
    rows = slice(2 * start + source_row, 2 * stop, 2)
    other_rows = slice(2 * start + 1 - source_row, 2 * stop, 2)
    output[rows, source_col::2] = direct
    output[other_rows, source_col::2] = vertical
    output[rows, 1 - source_col :: 2] = _average(
        direct[:, col_near], direct[:, col_far]
    )
    output[other_rows, 1 - source_col :: 2] = _average(
        vertical[:, col_near], vertical[:, col_far]
    )


def _fill_green(output, greens, start, stop, edge):
    # Each row has one measured green parity and one missing one. The other
    # row supplies the vertical neighbors of the missing green.
    for row, (col, horizontal) in greens.items():
        _, vertical = greens[1 - row]
        height, width = horizontal.shape
        rows = slice(2 * start + row, 2 * stop, 2)
        output[rows, col::2] = horizontal[start:stop]

        left, right = _adjacent(0, width, width, col)
        up, down = _adjacent(start, stop, height, 1 - row)
        left_values, right_values = (
            horizontal[start:stop, left],
            horizontal[start:stop, right],
        )
        up_values, down_values = vertical[up], vertical[down]
        across = _average(left_values, right_values)
        along = _average(up_values, down_values)

        # A clipped pair represents one neighbor at the border. Weight each
        # available photosite equally in the bilinear estimate.
        horizontal_pair = (left != right)[None, :]
        vertical_pair = (up != down)[:, None]
        horizontal_count = horizontal_pair.astype(np.float32) + 1
        vertical_count = vertical_pair.astype(np.float32) + 1
        count = horizontal_count + vertical_count
        estimate = across * (horizontal_count / count) + along * (
            vertical_count / count
        )
        if edge:
            across_delta = np.abs(left_values - right_values)
            along_delta = np.abs(up_values - down_values)
            bracketed = horizontal_pair & vertical_pair
            np.copyto(estimate, across, where=bracketed & (across_delta < along_delta))
            np.copyto(estimate, along, where=bracketed & (along_delta < across_delta))
        output[rows, 1 - col :: 2] = estimate


def demosaic(planes, cfa, method="bilinear") -> np.ndarray:
    """Return signed float32 RGB from equal-shaped R, Gr, Gb, and B planes.

    Bilinear and edge modes preserve measured samples at full resolution.
    Edge mode estimates missing green along the lower-gradient axis when both
    axes have two neighbors, using bilinear for ties and at borders. Tile
    mode returns one RGB pixel per 2×2 Bayer tile with the two greens averaged.
    """
    positions = _bayer_grid(cfa)
    if not isinstance(method, str) or method not in ("bilinear", "edge", "tile"):
        raise ValueError(f"unknown demosaic method: {method!r}")
    if not isinstance(planes, Mapping) or planes.keys() != set(_CHANNELS):
        raise ValueError("Expected R, Gr, Gb, and B planes")
    arrays = [np.asarray(planes[name]) for name in _CHANNELS]
    shape = arrays[0].shape
    if (
        len(shape) != 2
        or not all(shape)
        or any(array.shape != shape for array in arrays)
    ):
        raise ValueError("Planes must have the same nonempty two-dimensional shape")
    if any(array.dtype.kind not in "fiu" for array in arrays):
        raise TypeError("Planes must contain real numeric values")
    red, green_red, green_blue, blue = (
        array.astype(np.float32, copy=False) for array in arrays
    )
    if method == "tile":
        return np.stack((red, _average(green_red, green_blue), blue), axis=-1)

    height, width = shape
    rgb = np.empty((2 * height, 2 * width, 3), dtype=np.float32)
    red_position, gr_position, gb_position, blue_position = positions
    greens = {
        gr_position // 2: (gr_position % 2, green_red),
        gb_position // 2: (gb_position % 2, green_blue),
    }
    # Work in bands of photosite pairs to bound interpolation scratch space.
    for start in range(0, height, _PLANE_ROWS_PER_BLOCK):
        stop = min(start + _PLANE_ROWS_PER_BLOCK, height)
        _fill_color(rgb[..., 0], red, red_position, start, stop)
        _fill_green(rgb[..., 1], greens, start, stop, method == "edge")
        _fill_color(rgb[..., 2], blue, blue_position, start, stop)
    return rgb
