import unittest

import numpy as np

from .packed import linearize, split_planes, unpack13


def pack_lsb(codes):
    stream = sum(int(code) << (13 * index) for index, code in enumerate(codes))
    return stream.to_bytes((13 * len(codes) + 7) // 8, "little")


def pack_rdd54(codes):
    bits = "".join(f"{code:013b}" for code in codes)
    return b"".join(
        int(bits[start : start + 32], 2).to_bytes(4, "little")
        for start in range(0, len(bits), 32)
    )


class UnpackTests(unittest.TestCase):
    def test_lsb_fixture(self):
        payload = bytes.fromhex("00e0ff03900f000003c001f89f")
        unpacked = unpack13(payload, 4, 2)
        np.testing.assert_array_equal(
            unpacked, [[0, 8191, 1024, 31], [4096, 1, 7, 5119]]
        )
        self.assertEqual(unpacked.dtype, np.uint16)

    def test_rdd54_fixture(self):
        # The third 13-bit code crosses the boundary between the two words.
        payload = bytes.fromhex("7500f8ff00000078") + bytes(44)
        unpacked = unpack13(payload, 8, 4, order="rdd54")
        np.testing.assert_array_equal(unpacked.ravel(), [8191, 1, 6844] + [0] * 29)
        self.assertEqual(unpacked.dtype, np.uint16)

    def test_round_trips(self):
        cases = [
            ("lsb", pack_lsb, [(1, 1), (2, 3), (3, 3), (5, 13)]),
            ("rdd54", pack_rdd54, [(8, 4), (16, 6)]),
        ]
        for order, pack, dimensions in cases:
            for width, height in dimensions:
                with self.subTest(order=order, width=width, height=height):
                    codes = (np.arange(width * height) * 4057 + 8191) % 8192
                    result = unpack13(pack(codes), width, height, order=order)
                    np.testing.assert_array_equal(result, codes.reshape(height, width))

    def test_rejects_malformed_input(self):
        for payload, width, height, order in (
            (b"", 0, 2, "lsb"),
            (b"", 2, -1, "lsb"),
            (bytes(12), 4, 2, "lsb"),
            (bytes(14), 4, 2, "lsb"),
            (bytes(13), 4, 2, "rdd54"),
            (bytes(51), 8, 4, "rdd54"),
            (bytes(53), 8, 4, "rdd54"),
            (bytes(13), 4, 2, "msb"),
        ):
            with (
                self.subTest(
                    width=width, height=height, order=order, size=len(payload)
                ),
                self.assertRaises(ValueError),
            ):
                unpack13(payload, width, height, order=order)
        with self.assertRaises(TypeError):
            unpack13(bytes(13), 4.0, 2)
        with self.assertRaises(TypeError):
            unpack13(bytes(13), True, 2)


class LinearizeTests(unittest.TestCase):
    def test_hand_checked_boundaries(self):
        codes = [[0, 1023, 1024, 1025], [1535, 1536, 4095, 4096]]
        result = linearize(codes)
        np.testing.assert_array_equal(
            result, [[0, 1023, 1024, 1026], [2046, 2049, 65503, 65599]]
        )
        self.assertEqual(result.dtype, np.uint32)
        self.assertEqual(linearize(8191).item(), 16769023)

    def test_all_codes(self):
        expected = list(range(1024))
        for exponent in range(14):
            step = 2 ** (exponent + 1)
            first = 1025 * 2**exponent - 1
            expected.extend(range(first, first + 512 * step, step))
        np.testing.assert_array_equal(linearize(np.arange(8192)), expected)

    def test_rejects_invalid_codes(self):
        for codes in ([-1], [8192], np.array([2**64 - 1], dtype=np.uint64)):
            with self.assertRaises(ValueError):
                linearize(codes)
        for codes in ([1.0], [True], ["1"]):
            with self.assertRaises(TypeError):
                linearize(codes)


class SplitPlanesTests(unittest.TestCase):
    def test_bayer_layouts(self):
        mosaic = np.arange(24, dtype=np.uint32).reshape(4, 6)
        grids = [
            [[0, 2, 4], [12, 14, 16]],
            [[1, 3, 5], [13, 15, 17]],
            [[6, 8, 10], [18, 20, 22]],
            [[7, 9, 11], [19, 21, 23]],
        ]
        for cfa, positions in {
            "RGGB": (0, 1, 2, 3),
            "GRBG": (1, 0, 3, 2),
            "GBRG": (2, 3, 0, 1),
            "BGGR": (3, 2, 1, 0),
        }.items():
            with self.subTest(cfa=cfa):
                planes = split_planes(mosaic, cfa)
                self.assertEqual(set(planes), {"R", "Gr", "Gb", "B"})
                for channel, index in zip(("R", "Gr", "Gb", "B"), positions):
                    self.assertTrue(np.shares_memory(planes[channel], mosaic))
                    np.testing.assert_array_equal(planes[channel], grids[index])

    def test_rejects_invalid_layouts_and_shapes(self):
        for shape, cfa in [
            ((2, 2), "rggb"),
            ((5, 2), "RGGB"),
            ((2, 3), "RGGB"),
            ((0, 2), "RGGB"),
            ((4,), "RGGB"),
        ]:
            with self.subTest(shape=shape, cfa=cfa), self.assertRaises(ValueError):
                split_planes(np.zeros(shape), cfa)
