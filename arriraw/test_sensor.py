import struct
import unittest
from io import BytesIO
from unittest.mock import patch

import numpy as np

from . import mxf, sensor, verify_hde
from .packed import unpack13
from .test_hde import _header, _raw, _row
from .test_packed import pack_lsb, pack_rdd54

_CHANNELS = ("R", "Gr", "Gb", "B")
_LAYOUTS = {
    "RGGB": (0, 1, 2, 3),
    "GRBG": (1, 0, 3, 2),
    "GBRG": (2, 3, 0, 1),
    "BGGR": (3, 2, 1, 0),
}


def _klv(key, contents):
    return key + b"\x83" + len(contents).to_bytes(3, "big") + contents


def _tag(tag, value):
    return struct.pack(">HH", tag, len(value)) + value


def _frame_file(
    payloads, *, black=1025, maximum=5119, coding=mxf.PACKED13, wb=False, look=False
):
    def labels(name):
        return next(key for key, value in mxf.PROPERTIES.items() if value == name)

    definitions = [("layout", bytes.fromhex("060e2b340401010d0e17010101040000"))]
    definitions.extend(
        (name, bytes([flag]))
        for name, flag in (("wb_applied", wb), ("look_applied", look))
    )
    definitions.extend(
        (name, value.to_bytes(4, "big"))
        for name, value in (("black_al", black), ("max_al", maximum))
        if value is not None
    )
    mapping = struct.pack(">II", len(definitions), 18)
    raw = b""
    for tag, (name, value) in enumerate(definitions, start=0xEEEE):
        mapping += struct.pack(">H16s", tag, labels(name))
        raw += _tag(tag, value)

    descriptor = _tag(0x3201, coding) + b"".join(
        _tag(tag, struct.pack(">I", value))
        for tag, value in ((0x3203, 8), (0x3202, 4), (0x3213, 3), (0x3214, 1))
    )
    data = (
        _klv(mxf.PRIMER, mapping)
        + _klv(mxf.DESCRIPTOR, descriptor)
        + _klv(mxf.RAW, raw)
    )
    ranges = []
    picture = mxf.PICTURE + bytes.fromhex("011c00")
    for payload in payloads:
        item = _klv(picture, b"PRE" + payload + b"T")
        start = len(data) + len(item) - len(payload) - 4
        ranges.append((start, len(payload) + 4))
        data += item
    return data, ranges


class _TrackingStream(BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.reads = []

    def read(self, size=-1):
        start = self.tell()
        result = super().read(size)
        self.reads.append((start, len(result)))
        return result


class ReadFrameTests(unittest.TestCase):
    def _read(self, data, frame=0, order="lsb"):
        with patch.object(sensor, "open", return_value=BytesIO(data), create=True):
            return sensor.read_frame("synthetic.mxf", frame, order)

    def test_seek_to_frame_and_read_only_unpadded_payload(self):
        codes = np.arange(32, dtype=np.uint16) + 1012
        data, [(first, _), (second, length)] = _frame_file([bytes(52), pack_lsb(codes)])
        source = _TrackingStream(data)
        with patch.object(sensor, "open", return_value=source, create=True) as opened:
            actual, info = sensor.read_frame("synthetic.mxf", 1)
        self.assertEqual(opened.call_args.args, ("synthetic.mxf", "rb"))
        np.testing.assert_array_equal(actual, codes.reshape(4, 8))
        self.assertEqual(actual.dtype, np.uint16)
        self.assertEqual(info["frame"], 1)
        self.assertEqual(info["cfa"], "RGGB")
        self.assertEqual(info["black_al"], 1025)
        self.assertEqual(sensor.black_levels(info), (1026.0,) * 4)
        payload_reads = [
            (start, size) for start, size in source.reads if start >= second
        ]
        self.assertEqual(payload_reads, [(second + 3, length - 4)])
        self.assertTrue(
            all(
                start + size <= first or start >= first + length
                for start, size in source.reads
            )
        )

    def test_capture_is_scoped_to_the_requested_picture(self):
        def capture(ei, kelvin, tint):
            group = b"".join(
                _klv(
                    bytes.fromhex(f"060e2b340101010e0e1701020e{tag:02x}0000"),
                    struct.pack(fmt, value),
                )
                for tag, fmt, value in (
                    (3, ">I", ei),
                    (5, ">H", kelvin),
                    (6, ">f", tint),
                )
            )
            return _klv(
                bytes.fromhex("060e2b34010201010d01030117010f00"),
                _klv(bytes.fromhex("060e2b34020101010e1701020e000000"), group),
            )

        first, _ = _frame_file([bytes(52)])
        following = _klv(mxf.PICTURE + bytes.fromhex("011c00"), bytes(56))
        data = (
            first
            + capture(800, 4920, -1)
            + following
            + following
            + capture(1600, 3200, 2.5)
        )
        for index, expected in enumerate(
            [(800, 4920, -1), (None,) * 3, (1600, 3200, 2.5)]
        ):
            _, info = self._read(data, index)
            self.assertEqual(
                tuple(info.get(key) for key in ("ei", "kelvin", "tint")), expected
            )

    def test_rdd54_order_and_missing_black_and_maximum(self):
        codes = (np.arange(32) * 4057) % 8192
        data, _ = _frame_file([pack_rdd54(codes)], black=None, maximum=None)
        actual, info = self._read(data, order="rdd54")
        np.testing.assert_array_equal(actual, codes.reshape(4, 8))
        self.assertIsNone(sensor.black_levels(info))
        self.assertIsNone(sensor.black_levels({}))

    def test_rejects_bad_frame_requests_and_truncation(self):
        data, _ = _frame_file([bytes(52)])
        for frame in (-1, 1):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                self._read(data, frame)
        for frame in (0.0, False):
            with self.subTest(frame=frame), self.assertRaises(TypeError):
                self._read(data, frame)
        with self.assertRaisesRegex(ValueError, "Truncated MXF item"):
            self._read(data[:-1])

    def test_hde_and_packed_agree_before_calibration(self):
        payload = _header(8, 4, interleave=1) + b"".join(
            _row(i, _raw([100 + i] * 16)) for i in range(8)
        )
        expected = np.arange(100, 108, dtype=np.uint16).reshape(4, 2)
        expected = np.tile(expected, (1, 4))
        hde, _ = _frame_file([payload] * 2, coding=mxf.HDE13)
        packed, _ = _frame_file([pack_lsb(expected.ravel())] * 2)
        sites, info = self._read(hde, 1)
        np.testing.assert_array_equal(sites, expected)
        self.assertEqual(info["coding"], "hde13")
        self.assertEqual(verify_hde.compare(BytesIO(hde), BytesIO(packed))[:2], (2, 64))
        mismatch, _ = _frame_file([pack_lsb(expected.ravel()), bytes(52)])
        with self.assertRaisesRegex(ValueError, "Frame 1"):
            verify_hde.compare(BytesIO(hde), BytesIO(mismatch))
        with self.assertRaisesRegex(ValueError, "bit order"):
            self._read(hde, order="rdd54")
        with self.assertRaisesRegex(ValueError, "maximum"):
            self._read(_frame_file([payload], coding=mxf.HDE13, maximum=104)[0])
        with self.assertRaisesRegex(ValueError, "Oversized HDE"):
            self._read(_frame_file([bytes(420)], coding=mxf.HDE13)[0])

    def test_rejects_bad_hde_flags_and_bad_maximum(self):
        payload = pack_lsb([5120] + [10] * 31)
        for options, message in (
            ({"coding": mxf.HDE13}, "HDE"),
            ({"wb": True}, "white balance or look"),
            ({"look": True}, "white balance or look"),
            ({"maximum": 0}, "maximum"),
            ({"maximum": 8192}, "maximum"),
            ({"maximum": 5119}, "maximum"),
        ):
            with (
                self.subTest(options=options),
                self.assertRaisesRegex(ValueError, message),
            ):
                data, _ = _frame_file([payload], **options)
                self._read(data)

        # A diagnostic caller can examine the underlying codes despite a max mismatch.
        data, _ = _frame_file([payload])
        with BytesIO(data) as file:
            item = mxf.locate(file)
            codes = unpack13(
                item.payload(file), item.info["width"], item.info["height"]
            )
        self.assertEqual(int(codes.max()), 5120)
        self.assertLess(item.info["max_al"], codes.max())


class PlaneTests(unittest.TestCase):
    def test_linear_black_offsets_preserve_signed_values_for_each_layout(self):
        for cfa, positions in _LAYOUTS.items():
            with self.subTest(cfa=cfa):
                codes = np.empty((2, 4), dtype=np.uint16)
                for position, pair in zip(
                    positions, ([1024, 1025], [0, 5120], [1, 2], [8191, 8])
                ):
                    codes[position // 2, position % 2 :: 2] = pair
                planes = sensor.planes(codes, cfa, [1026, 1, 2, 8])
                self.assertEqual(tuple(planes), _CHANNELS)
                for values in planes.values():
                    self.assertEqual(values.dtype, np.float32)
                np.testing.assert_array_equal(planes["R"], [[-2, 0]])
                self.assertEqual(planes["Gr"][0, 0], -1)
                self.assertGreater(planes["Gr"][0, 1], 65535)
                np.testing.assert_array_equal(planes["Gb"], [[-1, 0]])
                np.testing.assert_array_equal(planes["B"], [[16769015, 0]])

    def test_rejects_malformed_black(self):
        for black in (
            None,
            0,
            [0],
            [0, 0, 0, np.inf],
            [0, 0, np.nan, 0],
            [[0] * 4],
            [1j] * 4,
        ):
            with self.subTest(black=black), self.assertRaises(ValueError):
                sensor.planes(np.zeros((2, 2), dtype=np.uint16), "RGGB", black)
        with self.assertRaises(ValueError):
            sensor.black_levels({"black_al": 8192})


class DemosaicTests(unittest.TestCase):
    def test_signed_constants_and_minimum_shape_for_each_layout(self):
        for cfa in _LAYOUTS:
            for method in ("bilinear", "edge", "tile"):
                with self.subTest(cfa=cfa, method=method):
                    planes = dict(
                        zip(_CHANNELS, (np.full((1, 1), n) for n in (-5, -2, -2, 7)))
                    )
                    result = sensor.demosaic(planes, cfa, method)
                    shape = (1, 1, 3) if method == "tile" else (2, 2, 3)
                    np.testing.assert_array_equal(
                        result, np.broadcast_to([-5, -2, 7], shape)
                    )
                    self.assertEqual(result.dtype, np.float32)

    def test_preserves_every_measured_site_across_row_bands(self):
        rows, cols = np.ogrid[:258, :14]
        ramp = 3 * rows - 5 * cols - 420
        expected = np.stack((ramp, ramp - 40, ramp + 70), axis=-1)
        for cfa, positions in _LAYOUTS.items():
            measured = tuple(zip((0, 1, 1, 2), _CHANNELS, positions))
            planes = {
                name: expected[position // 2 :: 2, position % 2 :: 2, channel]
                for channel, name, position in measured
            }
            for method in ("bilinear", "edge"):
                with self.subTest(cfa=cfa, method=method):
                    rgb = sensor.demosaic(planes, cfa, method)
                    self.assertEqual(rgb.shape, (258, 14, 3))
                    np.testing.assert_array_equal(rgb[1:-1, 1:-1], expected[1:-1, 1:-1])
                    for channel, name, position in measured:
                        np.testing.assert_array_equal(
                            rgb[position // 2 :: 2, position % 2 :: 2, channel],
                            planes[name],
                        )
                    self.assertEqual(rgb.dtype, np.float32)

    def test_bilinear_interpolates_cardinal_and_diagonal_samples_at_edges(self):
        red = np.array([[-8, -4], [4, 8]], dtype=np.float32)
        green_red = np.array([[0, 4], [8, 12]], dtype=np.float32)
        green_blue = np.array([[-6, 2], [10, 14]], dtype=np.float32)
        planes = dict(zip(_CHANNELS, (red, green_red, green_blue, -red)))
        rgb = sensor.demosaic(planes, "RGGB")
        np.testing.assert_array_equal(
            rgb[:, :, 0],
            [
                [-8, -6, -4, -4],
                [-2, 0, 2, 2],
                [4, 6, 8, 8],
                [4, 6, 8, 8],
            ],
        )
        np.testing.assert_array_equal(
            rgb[:, :, 2],
            [
                [8, 8, 6, 4],
                [8, 8, 6, 4],
                [2, 2, 0, -2],
                [-4, -4, -6, -8],
            ],
        )
        self.assertAlmostEqual(rgb[0, 0, 1], -3)
        self.assertAlmostEqual(rgb[0, 2, 1], 2)
        self.assertAlmostEqual(rgb[2, 2, 1], 9)
        self.assertAlmostEqual(rgb[3, 3, 1], 13)

    def test_edge_chooses_smoother_axis_and_uses_bilinear_on_ties(self):
        for neighbors, expected_bilinear, expected_edge in (
            ((-5, -5, -8, 4), -3.5, -5),
            ((-8, 4, -5, -5), -3.5, -5),
            ((-2, 0, 2, 4), 1, 1),
        ):
            with self.subTest(neighbors=neighbors):
                cfa = "RGGB"
                planes = {
                    name: np.zeros((3, 3), dtype=np.float32) for name in _CHANNELS
                }
                left, right, up, down = neighbors
                planes["Gr"][1, :2] = left, right
                planes["Gb"][:2, 1] = up, down
                self.assertEqual(
                    sensor.demosaic(planes, cfa)[2, 2, 1], expected_bilinear
                )
                self.assertEqual(
                    sensor.demosaic(planes, cfa, "edge")[2, 2, 1], expected_edge
                )

    def test_tile_averages_distinct_green_planes(self):
        values = ([-10, 9], [-4, 6], [2, 10], [3, -9])
        planes = {name: np.array([pair]) for name, pair in zip(_CHANNELS, values)}
        for cfa in _LAYOUTS:
            np.testing.assert_array_equal(
                sensor.demosaic(planes, cfa, "tile"), [[[-10, -1, 3], [9, 8, -9]]]
            )

    def test_rejects_malformed_planes_layout_and_method(self):
        valid = {name: np.zeros((2, 3), dtype=np.float32) for name in _CHANNELS}
        for planes, cfa, method in (
            ({}, "RGGB", "bilinear"),
            (dict(valid, G=valid["Gr"]), "RGGB", "edge"),
            (dict(valid, B=np.zeros((0, 3))), "RGGB", "tile"),
            (dict(valid, Gr=np.zeros((3, 2))), "RGGB", "edge"),
            ({name: np.zeros(3) for name in _CHANNELS}, "RGGB", "tile"),
            ({name: np.zeros((0, 3)) for name in _CHANNELS}, "RGGB", "tile"),
            (valid, "rgbg", "bilinear"),
            (valid, "RGGB", "nearest"),
        ):
            with self.subTest(cfa=cfa, method=method), self.assertRaises(ValueError):
                sensor.demosaic(planes, cfa, method)
        with self.assertRaises(TypeError):
            sensor.demosaic(dict(valid, R=np.full((2, 3), "0")), "RGGB")
