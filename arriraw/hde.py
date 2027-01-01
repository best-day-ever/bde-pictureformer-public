"""Decode 12- and 13-bit Bayer HDE essence as described by SMPTE RDD 51:2020."""

import operator
import struct
from contextvars import ContextVar

import numpy as np

from .packed import _bayer_grid

_accelerator = ContextVar("hde_accelerator", default=None)
_FRAME_HEADER = struct.Struct(">4sB4s4B")
_PLANE_HEADER = struct.Struct(">cIIB")
_ROW_HEADER = struct.Struct(">Q")
_MASK = struct.Struct(">H")
_PARITY_MASKS = (
    0xFFFFFFFE00000040,
    0xFFFF0001FFFC0020,
    0xFF00FF01FE03F810,
    0xF0F0F0F1E1E3C708,
    0xCCCCCCCD999B3684,
    0xAAAAAAAB5556AD82,
    0xFFFFFFFFFFFFFFFF,
)
_GROUP_WIDTH = 16
_ROW_BATCH = 32
_IDENTITY_MASK = 0xFF00
_MASK_BITS = 1 << np.arange(15, -1, -1, dtype=np.uint16)
_SMALL_SAMPLE_OFFSETS = np.arange(8, 24, dtype=np.uint8)


def _group_layouts(bits):
    # Continue the triangular progression of RDD 51 Table 8 through the
    # omitted entries for widths 5 and 6. Indicator zero is absolute.
    sample_sizes = [(bits, bits)]
    sample_sizes.extend(
        (large, small) for large in range(18) for small in range(large + 1)
    )
    groups = []
    byte_offsets = []
    bit_shifts = []
    value_masks = []
    for large, small in sample_sizes:
        header_size = 1 if large == small else 3
        group_size = header_size + large + small
        groups.append((group_size, header_size == 3))
        position = header_size * 8
        group_offsets, group_shifts, group_masks = [], [], []
        for size in (large,) * 8 + (small,) * 8:
            byte, bit = divmod(position, 8)
            # A 24-bit window contains any sample. Clip unused bytes at the
            # group boundary, where the value mask discards them.
            group_offsets.append([min(byte + i, group_size - 1) for i in range(3)])
            group_shifts.append(24 - bit - size)
            group_masks.append((1 << size) - 1)
            position += size
        byte_offsets.append(group_offsets)
        bit_shifts.append(group_shifts)
        value_masks.append(group_masks)
    return (
        tuple(groups),
        np.array(byte_offsets, dtype=np.intp),
        np.array(bit_shifts, dtype=np.int32),
        np.array(value_masks, dtype=np.int32),
    )


_GROUP_LAYOUTS = {bits: _group_layouts(bits) for bits in (12, 13)}


def _read_rows(payload, offset, first, count, group_count, initial_index, bits):
    groups, _, _, _ = _GROUP_LAYOUTS[bits]
    starts, indicators, masks = [], [], []
    for index in range(first, first + count):
        if offset + _ROW_HEADER.size > len(payload):
            raise ValueError(f"truncated HDE row {index} header")
        (header,) = _ROW_HEADER.unpack_from(payload, offset)
        if header >> 48 != 0x524F:
            raise ValueError(f"invalid HDE row {index} start code")
        if any((header & mask).bit_count() & 1 for mask in _PARITY_MASKS):
            raise ValueError(f"invalid HDE row {index} header parity")
        row_index = (header >> 32) & 0xFFFF
        if index == 0:
            initial_index = row_index
        if row_index != ((initial_index + index) & 0xFFFF):
            raise ValueError(f"unexpected HDE row index {row_index} at row {index}")
        offset += _ROW_HEADER.size
        end = offset + ((header >> 8) & 0xFFFFFF)
        if end > len(payload):
            raise ValueError(f"truncated HDE row {index}")

        for _ in range(group_count):
            if offset >= end:
                raise ValueError(f"truncated HDE group in row {index}")
            indicator = payload[offset]
            if indicator >= len(groups):
                raise ValueError(
                    f"reserved HDE sample size indicator {indicator} in row {index}"
                )
            group_size, reordered = groups[indicator]
            if offset + group_size > end:
                raise ValueError(f"truncated HDE group in row {index}")
            mask = _IDENTITY_MASK
            if reordered:
                (mask,) = _MASK.unpack_from(payload, offset + 1)
                if mask.bit_count() != 8:
                    raise ValueError(f"unbalanced HDE sample type mask in row {index}")
            starts.append(offset)
            indicators.append(indicator)
            masks.append(mask)
            offset += group_size
        if offset != end:
            raise ValueError(f"HDE row {index} size differs from its groups")

    return (
        offset,
        initial_index,
        np.array(starts, dtype=np.intp).reshape(count, group_count),
        np.array(indicators, dtype=np.uint8).reshape(count, group_count),
        np.array(masks, dtype=np.uint16).reshape(count, group_count),
    )


def _decode_rows(source, starts, indicators, masks, plane_width, bits):
    _, byte_offsets, bit_shifts, value_masks = _GROUP_LAYOUTS[bits]
    windows = source[starts[..., None, None] + byte_offsets[indicators]]
    packed = np.left_shift(windows[..., 0], 16, dtype=np.int32)
    packed |= np.left_shift(windows[..., 1], 8, dtype=np.int32)
    packed |= windows[..., 2]
    packed >>= bit_shifts[indicators]
    packed &= value_masks[indicators]

    # Large values lead in the payload. Restore their raster positions
    # by counting each kind of sample to the left of the current position.
    large = (masks[..., None] & _MASK_BITS) != 0
    large_seen = np.cumsum(large, axis=-1, dtype=np.uint8)
    order = np.where(large, large_seen - 1, _SMALL_SAMPLE_OFFSETS - large_seen)
    packed = np.take_along_axis(packed, order, axis=-1)

    absolute = indicators == 0
    deltas = (packed >> 1) ^ -(packed & 1)
    deltas[absolute] = 0
    row_count, group_count = starts.shape
    running = np.cumsum(deltas.reshape(row_count, -1), axis=1).reshape(packed.shape)
    if absolute.any():
        # Rebase the running sum after each absolute group, then restore the
        # absolute samples within that group. Index zero keeps the row reset.
        group_indices = np.arange(1, group_count + 1)
        latest = np.maximum.accumulate(np.where(absolute, group_indices, 0), axis=1)
        corrections = np.zeros((row_count, group_count + 1), dtype=running.dtype)
        corrections[:, 1:] = packed[..., -1] - running[..., -1]
        running += np.take_along_axis(corrections, latest, axis=1)[..., None]
        running[absolute] = packed[absolute]

    samples = running.reshape(row_count, -1)[:, :plane_width]
    if samples.min() < 0 or samples.max() >= (1 << bits):
        raise ValueError(f"decoded HDE code outside {bits}-bit range")
    return samples


def decode(
    payload: bytes, width: int, height: int, cfa: str, *, bits: int = 13
) -> np.ndarray:
    """Return the stored Bayer raster from HDE0 v1 configuration 1 essence.

    The MXF dimensions and CFA describe the full mosaic. The four HDE planes
    occupy fixed parity positions in raster order within each Bayer tile.
    All plane headers must match the requested 12- or 13-bit sample size.
    """
    if not isinstance(payload, bytes):
        raise TypeError("HDE payload must be bytes")
    if isinstance(width, (bool, np.bool_)) or isinstance(height, (bool, np.bool_)):
        raise TypeError("width and height must be integers")
    width, height = operator.index(width), operator.index(height)
    if width <= 0 or height <= 0 or width % 2 or height % 2:
        raise ValueError("HDE Bayer dimensions must be positive and even")
    if isinstance(bits, (bool, np.bool_)):
        raise TypeError("HDE sample size must be an integer")
    bits = operator.index(bits)
    if bits not in _GROUP_LAYOUTS:
        raise ValueError("HDE sample size must be 12 or 13 bits")
    grid = _bayer_grid(cfa)
    plane_width, plane_height = width // 2, height // 2
    header_size = _FRAME_HEADER.size + 4 * _PLANE_HEADER.size
    if len(payload) < _FRAME_HEADER.size:
        raise ValueError("truncated HDE bitstream header")
    magic, version, _, group_type, plane_count, interleave, configuration = (
        _FRAME_HEADER.unpack_from(payload)
    )
    if (magic, version, group_type, plane_count, configuration) != (
        b"HDE0",
        1,
        0,
        4,
        1,
    ):
        raise ValueError(
            "unsupported HDE bitstream header, expected HDE0 v1 with four Bayer planes"
        )
    if interleave not in (0, 1):
        raise ValueError(f"unsupported HDE plane interleave type {interleave}")
    if len(payload) < header_size:
        raise ValueError("truncated HDE plane headers")

    for plane, expected_id in zip(grid, (b"R", b"G", b"g", b"B")):
        plane_id, stored_width, stored_height, stored_bits = _PLANE_HEADER.unpack_from(
            payload, _FRAME_HEADER.size + plane * _PLANE_HEADER.size
        )
        if (stored_width, stored_height, stored_bits) != (
            plane_width,
            plane_height,
            bits,
        ):
            raise ValueError(f"unexpected HDE plane {plane} dimensions or sample size")
        if plane_id not in (b"?", expected_id):
            raise ValueError(
                f"HDE plane {plane} ID {plane_id!r} disagrees with CFA {cfa}"
            )

    group_count = (plane_width + _GROUP_WIDTH - 1) // _GROUP_WIDTH
    row_count = 4 * plane_height
    minimum_size = header_size + row_count * (_ROW_HEADER.size + group_count)
    if len(payload) < minimum_size:
        raise ValueError("truncated HDE payload for its dimensions")
    accelerator = _accelerator.get()
    if accelerator is not None and type(payload) is bytes:
        result = accelerator(
            payload, header_size, plane_width, plane_height, bits, interleave
        )
        if result is not None:
            return result
    source = np.frombuffer(payload, dtype=np.uint8)
    mosaic = np.empty((height, width), dtype=np.uint16)
    planes = tuple(mosaic[plane // 2 :: 2, plane % 2 :: 2] for plane in range(4))
    offset, initial_index = header_size, 0
    for first in range(0, row_count, _ROW_BATCH):
        count = min(_ROW_BATCH, row_count - first)
        offset, initial_index, starts, indicators, masks = _read_rows(
            payload, offset, first, count, group_count, initial_index, bits
        )
        rows = _decode_rows(source, starts, indicators, masks, plane_width, bits)
        for index, samples in enumerate(rows, start=first):
            if interleave:
                y, plane = divmod(index, 4)
            else:
                plane, y = divmod(index, plane_height)
            planes[plane][y] = samples
    if offset != len(payload):
        raise ValueError("unexpected data after the final HDE row")
    return mosaic
