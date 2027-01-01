"""Synthetic HDE fixtures with known photosite codes."""

import struct
import unittest

import numpy as np

from .hde import decode

_PARITY_COLUMNS = tuple(
    bytes.fromhex(mask)
    for mask in (
        "ff ff ff fe 00 00 00 40",
        "ff ff 00 01 ff fc 00 20",
        "ff 00 ff 01 fe 03 f8 10",
        "f0 f0 f0 f1 e1 e3 c7 08",
        "cc cc cc cd 99 9b 36 84",
        "aa aa aa ab 55 56 ad 82",
        "ff ff ff ff ff ff ff ff",
    )
)


def _row(index, groups, *, mark=b"RO"):
    prefix = mark + index.to_bytes(2, "big") + len(groups).to_bytes(3, "big")
    for parity in range(256):
        header = prefix + bytes([parity])
        if all(
            sum((byte & mask).bit_count() for byte, mask in zip(header, column)) % 2
            == 0
            for column in _PARITY_COLUMNS
        ):
            return header + groups
    raise AssertionError("could not construct synthetic row parity")


def _packed(width, samples):
    if not width:
        return b""
    bits = "".join(f"{sample:0{width}b}" for sample in samples)
    return int(bits, 2).to_bytes(len(bits) // 8, "big")


def _raw(samples, *, bits=13):
    return b"\x00" + _packed(bits, samples)


def _header(width, height, interleave=0, ids=b"RGgB", *, bits=13):
    return (
        b"HDE0\x01TEST\x00\x04"
        + bytes([interleave, 1])
        + b"".join(
            struct.pack(">BIIB", plane, width // 2, height // 2, bits) for plane in ids
        )
    )


def _same_row(width, groups, *, bits=13):
    return _header(width, 2, bits=bits) + b"".join(
        _row(plane, groups) for plane in range(4)
    )


class TestHde(unittest.TestCase):
    def test_both_interleaves_place_planes_in_raster_order(self):
        expected = np.empty((20, 34), dtype=np.uint16)
        groups = {}
        for plane in range(4):
            for y in range(10):
                base = 517 * (plane + 1) + y * 31
                groups[plane, y] = (
                    _raw(range(base, base + 16)) + b"\x06" + _packed(2, [2] * 16)
                )
                expected[2 * y + plane // 2, plane % 2 :: 2] = range(base, base + 17)

        for interleave in (0, 1):
            with self.subTest(interleave=interleave):
                slots = sorted(
                    groups, key=lambda slot: slot[::-1] if interleave else slot
                )
                rows = [
                    _row((65520 + i) % 65536, groups[slot])
                    for i, slot in enumerate(slots)
                ]
                payload = _header(34, 20, interleave, ids=b"GRBg") + b"".join(rows)
                codes = decode(payload, 34, 20, "GRBG")
                self.assertEqual(codes.dtype, np.uint16)
                np.testing.assert_array_equal(codes, expected)

    def test_reordered_and_wide_differentials_with_absolute_resets(self):
        mixed = (
            b"\x08\xb9\x29"
            + _packed(3, [6, 3, 2, 5, 4, 7, 2, 5])
            + _packed(1, [0, 1, 1, 0, 1, 1, 0, 0])
        )
        uniform_five = b"\x15" + _packed(5, [30, 29] * 8)
        uniform_six = b"\x1c" + _packed(6, [60, 59] * 8)
        mixed_zero = b"\x16\xaa\xaa" + _packed(6, [62] * 8)
        payload = _same_row(
            192,
            _raw([100] * 16)
            + mixed
            + uniform_five
            + uniform_six
            + _raw([6000] * 16)
            + mixed_zero,
        )
        expected = (
            [100] * 16
            + [103, 103, 101, 102, 99, 98, 97, 99, 99, 98, 94, 93, 94, 94, 94, 91]
            + [106, 91] * 8
            + [121, 91] * 8
            + [6000] * 16
            + [
                6031,
                6031,
                6062,
                6062,
                6093,
                6093,
                6124,
                6124,
                6155,
                6155,
                6186,
                6186,
                6217,
                6217,
                6248,
                6248,
            ]
        )
        np.testing.assert_array_equal(
            decode(payload, 192, 2, "RGGB"), [np.repeat(expected, 2)] * 2
        )

    def test_rows_reset_predictor_and_padding_is_ignored(self):
        first = _raw([8191] * 16) + b"\x01"
        second = b"\x01\x03" + _packed(1, [0, 1] + [0] * 14)
        payload = _header(34, 4, interleave=1, ids=b"????") + b"".join(
            _row(index, first if index < 4 else second) for index in range(8)
        )
        expected = [[8191] * 34] * 2 + [[0] * 34] * 2
        np.testing.assert_array_equal(decode(payload, 34, 4, "BGGR"), expected)

    def test_12_bit_groups_reset_predictor_for_both_interleaves(self):
        width, height = 134, 20
        expected = np.empty((height, width), dtype=np.uint16)
        groups = {}
        lead = b"\x06" + _packed(2, [2] * 16)
        mixed = b"\x08\xaa\xaa" + _packed(3, [6, 3] * 4) + _packed(1, [1, 0] * 4)
        tail = b"\x03" + _packed(1, [1] * 16)
        for plane in range(4):
            for y in range(height // 2):
                base = 3400 + 100 * plane + 5 * y
                high = list(range(base, base + 16))
                low = [0, 4095] + list(range(20 + y + plane, 34 + y + plane))
                groups[plane, y] = (
                    lead + _raw(high, bits=12) + mixed + _raw(low, bits=12) + tail
                )
                expected[2 * y + plane // 2, plane % 2 :: 2] = (
                    list(range(1, 17))
                    + high
                    + [high[-1] + offset for offset in (3, 2, 0, 0) * 4]
                    + low
                    + [low[-1] - offset for offset in (1, 2, 3)]
                )

        for interleave in (0, 1):
            with self.subTest(interleave=interleave):
                slots = sorted(
                    groups, key=lambda slot: slot[::-1] if interleave else slot
                )
                payload = _header(width, height, interleave, bits=12) + b"".join(
                    _row(index, groups[slot]) for index, slot in enumerate(slots)
                )
                codes = decode(payload, width, height, "RGGB", bits=12)
                self.assertEqual(codes.dtype, np.uint16)
                np.testing.assert_array_equal(codes, expected)

    def test_12_bit_decode_requires_matching_plane_sizes(self):
        valid = _same_row(32, b"\x01", bits=12)
        with self.assertRaisesRegex(ValueError, "dimensions or sample size"):
            decode(valid, 32, 2, "RGGB")
        for plane in range(4):
            offset = 22 + 10 * plane
            mixed = valid[:offset] + b"\x0d" + valid[offset + 1 :]
            with (
                self.subTest(plane=plane),
                self.assertRaisesRegex(
                    ValueError, f"plane {plane} dimensions or sample size"
                ),
            ):
                decode(mixed, 32, 2, "RGGB", bits=12)
        for bits in (11, 14):
            with (
                self.subTest(bits=bits),
                self.assertRaisesRegex(ValueError, "12 or 13 bits"),
            ):
                decode(valid, 32, 2, "RGGB", bits=bits)

    def test_12_bit_absolute_group_has_exact_size(self):
        absolute = _raw([0] * 16, bits=12)
        for groups, message in (
            (absolute[:-1], "truncated HDE group"),
            (absolute + b"\x00", "size differs from its groups"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                decode(_same_row(32, groups, bits=12), 32, 2, "RGGB", bits=12)

    def test_invalid_frame_headers(self):
        valid = _same_row(32, b"\x01")
        for offset, value, message in (
            (0, b"R", "bitstream header"),
            (4, b"\x02", "bitstream header"),
            (9, b"\x01", "bitstream header"),
            (10, b"\x03", "bitstream header"),
            (11, b"\x02", "interleave"),
            (12, b"\x00", "bitstream header"),
            (13, b"B", "disagrees with CFA"),
            (17, b"\x0f", "dimensions or sample size"),
            (21, b"\x02", "dimensions or sample size"),
            (22, b"\x0c", "dimensions or sample size"),
        ):
            with (
                self.subTest(offset=offset),
                self.assertRaisesRegex(ValueError, message),
            ):
                decode(valid[:offset] + value + valid[offset + 1 :], 32, 2, "RGGB")
        for width, height in ((0, 2), (32, -2), (31, 2), (32, 3)):
            with (
                self.subTest(width=width, height=height),
                self.assertRaisesRegex(ValueError, "even"),
            ):
                decode(valid, width, height, "RGGB")
        with self.assertRaisesRegex(ValueError, "Bayer layout"):
            decode(valid, 32, 2, "RGBG")

    def test_invalid_rows_and_groups(self):
        blank = b"\x01"
        valid = _same_row(32, blank)
        parity_error = valid[:60] + bytes([valid[60] ^ 1]) + valid[61:]
        wrong_index = valid[:53] + _row(1, blank) + valid[62:]
        wrong_marker = valid[:53] + _row(0, blank, mark=b"NO") + valid[62:]
        for payload, message in (
            (valid[:12], "truncated HDE bitstream"),
            (valid[:52], "truncated HDE plane"),
            (valid[:-1], "truncated HDE payload"),
            (valid + b"\x00", "after the final HDE row"),
            (parity_error, "header parity"),
            (wrong_index, "row index"),
            (wrong_marker, "start code"),
            (_same_row(32, b"\xac"), "reserved HDE sample size"),
            (_same_row(32, b"\x02\x00\x00\x00"), "unbalanced HDE sample type mask"),
            (_same_row(32, b"\x00"), "truncated HDE group"),
            (_same_row(32, b"\x01\x01"), "size differs from its groups"),
            (_same_row(32, _raw([0] * 16))[:-1], "truncated HDE row"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                decode(payload, 32, 2, "RGGB")

    def test_invalid_decoded_codes(self):
        negative = b"\x03" + _packed(1, [1] + [0] * 15)
        above_maximum = _raw([8191] * 16) + b"\x06" + _packed(2, [2] + [0] * 15)
        for width, groups in ((32, negative), (34, above_maximum)):
            with (
                self.subTest(width=width),
                self.assertRaisesRegex(ValueError, "outside 13-bit range"),
            ):
                decode(_same_row(width, groups), width, 2, "RGGB")

    def test_invalid_12_bit_decoded_codes(self):
        negative = b"\x03" + _packed(1, [1] + [0] * 15)
        above_maximum = (
            _raw([4095] * 16, bits=12) + b"\x06" + _packed(2, [2] + [0] * 15)
        )
        for width, groups in ((32, negative), (34, above_maximum)):
            with (
                self.subTest(width=width),
                self.assertRaisesRegex(ValueError, "outside 12-bit range"),
            ):
                decode(_same_row(width, groups, bits=12), width, 2, "RGGB", bits=12)


if __name__ == "__main__":
    unittest.main()
