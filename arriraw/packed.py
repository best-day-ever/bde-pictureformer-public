"""Unpack and linearize 13-bit ARRIRAW photosite codes."""

import operator

import numpy as np

_CODE_BITS = 13
_CODE_MASK = (1 << _CODE_BITS) - 1
_CHANNELS = ("R", "Gr", "Gb", "B")
_BAYER_GRIDS = {
    "RGGB": (0, 1, 2, 3),
    "GRBG": (1, 0, 3, 2),
    "GBRG": (2, 3, 0, 1),
    "BGGR": (3, 2, 1, 0),
}


def _unpack_lsb(payload, samples):
    source = np.frombuffer(payload, dtype=np.uint8)
    # Each eight codes starts on a byte boundary. Process one stride at a time
    # to avoid expanding the frame into an array of individual bits.
    for phase in range(8):
        destination = samples[phase::8]
        count = destination.size
        if not count:
            break
        byte, shift = divmod(phase * _CODE_BITS, 8)
        destination[:] = source[byte::13][:count] >> shift
        destination |= np.left_shift(
            source[byte + 1 :: 13][:count], 8 - shift, dtype=np.uint16
        )
        if shift + _CODE_BITS > 16:
            destination |= np.left_shift(
                source[byte + 2 :: 13][:count], 16 - shift, dtype=np.uint16
            )
        destination &= _CODE_MASK


def _unpack_rdd54(payload, samples):
    source = np.frombuffer(payload, dtype="<u4").reshape(-1, 13)
    groups = samples.reshape(-1, 32)
    for phase in range(32):
        word, skip = divmod(phase * _CODE_BITS, 32)
        shift = 32 - skip - _CODE_BITS
        if shift >= 0:
            code = source[:, word] >> shift
        else:
            code = (source[:, word] << -shift) | (source[:, word + 1] >> (32 + shift))
        groups[:, phase] = code & _CODE_MASK


def unpack13(
    payload: bytes, width: int, height: int, *, order: str = "lsb"
) -> np.ndarray:
    """Return a row-major uint16 mosaic from a 13-bit payload.

    The default reads a contiguous LSB-first stream. The ``rdd54`` order reads
    MSB first within little-endian 32-bit words as specified by SMPTE RDD
    54:2022 §6.2.1.3.
    """
    if isinstance(width, (bool, np.bool_)) or isinstance(height, (bool, np.bool_)):
        raise TypeError("width and height must be integers")
    width, height = operator.index(width), operator.index(height)
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes")

    count = width * height
    bit_count = count * _CODE_BITS
    if order == "lsb":
        expected = (bit_count + 7) // 8
        unpack = _unpack_lsb
    elif order == "rdd54":
        if bit_count % 32:
            raise ValueError("RDD 54 packed samples must fill whole 32-bit words")
        expected = bit_count // 8
        unpack = _unpack_rdd54
    else:
        raise ValueError(f"unknown packed sample order: {order!r}")

    if len(payload) != expected:
        raise ValueError(f"expected {expected} payload bytes, received {len(payload)}")
    samples = np.empty(count, dtype=np.uint16)
    unpack(payload, samples)
    return samples.reshape(height, width)


def _linear_table():
    # SMPTE RDD 54:2022 §6.2.3, Formula (1).
    table = np.arange(_CODE_MASK + 1, dtype=np.uint32)
    codes = table[1024:]
    exponent = (codes >> 9) - 2
    offset = codes & 511
    codes[:] = ((1024 + 2 * offset + 1) << exponent) - 1
    return table


_LINEAR_VALUES = _linear_table()


def linearize(codes) -> np.ndarray:
    """Apply the RDD 54 inverse transform to integer codes from 0 to 8191."""
    values = np.asarray(codes)
    if values.dtype.kind not in "iu":
        raise TypeError("photosite codes must be integers")
    if values.size and (values.min() < 0 or values.max() > _CODE_MASK):
        raise ValueError("photosite codes must be between 0 and 8191")
    return np.asarray(_LINEAR_VALUES[values])


def _bayer_grid(cfa):
    if not isinstance(cfa, str) or cfa not in _BAYER_GRIDS:
        raise ValueError(f"unknown Bayer layout: {cfa!r}")
    return _BAYER_GRIDS[cfa]


def split_planes(mosaic, cfa: str) -> dict[str, np.ndarray]:
    """Return parity-grid views for red, green on each color row, and blue."""
    mosaic = np.asarray(mosaic)
    if mosaic.ndim != 2 or any(not size or size % 2 for size in mosaic.shape):
        raise ValueError("mosaic must be two-dimensional with positive even dimensions")
    return {
        channel: mosaic[index // 2 :: 2, index % 2 :: 2]
        for channel, index in zip(_CHANNELS, _bayer_grid(cfa))
    }
