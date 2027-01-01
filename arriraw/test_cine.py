import hashlib
import json
import struct
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import OpenEXR

from . import develop, inputs, p10, pipeline
from .cine import read_frame, unpack10

_BITMAP = 48
_SETUP = 96
_SETUP_LENGTH = 10_392
_TABLE = _SETUP + _SETUP_LENGTH + 16


def _pack_codes(codes):
    bits = "".join(f"{int(code):010b}" for code in codes)
    return int(bits, 2).to_bytes(len(bits) // 8, "big")


def _cine(frames, width=4, height=2, cfa=3):
    """Construct an in-memory CINE with optional text between the size fields."""
    data = bytearray(_TABLE + len(frames) * 8)
    struct.pack_into("<2sHHH", data, 0, b"CI", 44, 2, 1)
    struct.pack_into(
        "<iIiIIII", data, 8, -24, 100, -11, len(frames), _BITMAP, _SETUP, _TABLE
    )
    image_size = width * height * 5 // 4
    struct.pack_into(
        "<IiiHHII", data, _BITMAP, 40, width, height, 1, 16, 256, image_size
    )
    struct.pack_into("<2sH", data, _SETUP + 140, b"ST", _SETUP_LENGTH)
    struct.pack_into("<I", data, _SETUP + 768, 1650)
    struct.pack_into("<I", data, _SETUP + 808, cfa)
    struct.pack_into("<I", data, _SETUP + 896, 10)
    struct.pack_into("<I", data, _SETUP + 1568, 65000)
    struct.pack_into("<ii", data, _SETUP + 5732, 18, 900)
    offsets = []
    for frame, (codes, annotation) in enumerate(frames):
        offset = len(data)
        offsets.append(offset)
        struct.pack_into("<Q", data, _TABLE + 8 * frame, offset)
        payload = _pack_codes(codes)
        data.extend(struct.pack("<I", 8 + len(annotation)))
        data.extend(annotation)
        data.extend(struct.pack("<I", len(payload)))
        data.extend(payload)
    return data, offsets


class Unpack10Tests(unittest.TestCase):
    def test_all_codes(self):
        codes = np.arange(1024) * 537 % 1024
        result = unpack10(_pack_codes(codes), 64, 16)
        self.assertEqual(result.dtype, np.uint16)
        np.testing.assert_array_equal(result, codes.reshape(16, 64))

    def test_bad_geometry_and_payload_length(self):
        for width, height, size in (
            (-4, 2, 10),
            (6, 2, 15),
            (4, 3, 15),
            (4.0, 2, 10),
            (4, False, 10),
            (4, 2, 9),
            (4, 2, 11),
            (50_000_004, 2, 0),
        ):
            with (
                self.subTest(width=width, height=height, size=size),
                self.assertRaises(ValueError),
            ):
                unpack10(bytes(size), width, height)


class ReadFrameTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "fixture.cine"
        self.frames = [
            ([1023, 0, 1022, 7, 33, 543, 56, 1], b""),
            ([2, 25, 77, 132, 243, 19, 756, 455], b"synthetic metadata"),
            ([103, 82, 21, 97, 82, 22, 678, 86], b"test"),
        ]
        self.data, self.offsets = _cine(self.frames)

    def _read(self, data, frame=0):
        self.path.write_bytes(data)
        return read_frame(self.path, frame)

    def test_selects_nonsequential_frames_with_variable_annotations(self):
        for frame in (2, 0, 1):
            with self.subTest(frame=frame):
                codes, info = self._read(self.data, np.int64(frame))
                np.testing.assert_array_equal(
                    codes, np.reshape(self.frames[frame][0], (2, 4))
                )
                self.assertEqual(codes.dtype, np.uint16)
                self.assertEqual(
                    json.loads(json.dumps(info)),
                    {
                        "width": 4,
                        "height": 2,
                        "frame": frame,
                        "frames": 3,
                        "cfa": "GBRG",
                        "first_image_no": -11,
                        "capture_fps": 1650,
                        "shutter_ns": 65000,
                        "black_code": 18,
                        "white_code": 900,
                    },
                )

    def test_single_frame_rggb(self):
        data, _ = _cine(self.frames[:1], cfa=4)
        self.path.write_bytes(data)
        codes, info = read_frame(self.path)
        np.testing.assert_array_equal(codes.reshape(-1), self.frames[0][0])
        self.assertEqual(info["cfa"], "RGGB")
        self.assertEqual(info["frames"], 1)

    def test_bad_frame_indices(self):
        for frame in (-1, 3, 0.0, True, "0"):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                self._read(self.data, frame)

    def test_rejects_unsupported_or_corrupt_headers(self):
        cases = (
            (0, "2s", b"IC"),  # Magic
            (2, "H", 43),  # File header size
            (4, "H", 0),  # File compression
            (6, "H", 2),  # CINE version
            (20, "I", 0),  # Frame count
            (20, "I", 2**32 - 1),
            (24, "I", 43),  # Bitmap overlaps the file header
            (28, "I", _BITMAP + 39),  # SETUP overlaps the bitmap
            (32, "I", _SETUP + 143),  # Table overlaps the SETUP marker
            (32, "I", len(self.data)),  # Table extends beyond EOF
            (_BITMAP, "I", 36),  # Bitmap header size
            (_BITMAP + 4, "i", 6),  # Bitmap width
            (_BITMAP + 4, "i", 50_000_004),
            (_BITMAP + 8, "i", 0),  # Bitmap height
            (_BITMAP + 8, "i", -2),
            (_BITMAP + 12, "H", 2),  # Planes
            (_BITMAP + 14, "H", 10),  # Bitmap storage bit count
            (_BITMAP + 16, "I", 0),  # Bitmap compression
            (_BITMAP + 20, "I", 16),  # Bitmap image size
            (_SETUP + 140, "2s", b"TS"),  # SETUP marker
            (_SETUP + 142, "H", 5739),  # SETUP length through WhiteLevel
            (_SETUP + 142, "H", _TABLE - _SETUP + 1),
            (_SETUP + 808, "I", 0),  # Monochrome CFA
            (_SETUP + 808, "I", 3 | (1 << 31)),  # CFA flags
            (_SETUP + 896, "I", 12),  # RealBPP
            (_SETUP + 5732, "i", -1),  # BlackLevel
            (_SETUP + 5732, "i", 900),
            (_SETUP + 5736, "i", 1024),  # WhiteLevel
        )
        for offset, layout, value in cases:
            with (
                self.subTest(offset=offset, value=value),
                self.assertRaises(ValueError),
            ):
                data = self.data.copy()
                struct.pack_into("<" + layout, data, offset, value)
                self._read(data)

    def test_rejects_invalid_selected_record_and_neighbour_offsets(self):
        first, selected, following = self.offsets
        cases = (
            (_TABLE, "Q", _TABLE),  # Previous frame overlaps table
            (_TABLE, "Q", selected),  # Previous offset repeats selected offset
            (_TABLE + 8, "Q", first),  # Selected offset repeats previous offset
            (_TABLE + 8, "Q", 2**63 + selected),  # Full 64-bit offset outside file
            (_TABLE + 16, "Q", selected + 9),  # Insufficient room for payload
            (_TABLE + 16, "Q", len(self.data)),  # Next frame starts at EOF
            (selected, "I", 7),  # Annotation must hold both size fields
            (
                selected,
                "I",
                following - selected - 9,
            ),  # Annotation overlaps next record
            (selected, "I", 2**32 - 1),
            (selected + 4 + len(self.frames[1][1]), "I", 9),  # Frame image size
        )
        for offset, layout, value in cases:
            with (
                self.subTest(offset=offset, value=value),
                self.assertRaises(ValueError),
            ):
                data = self.data.copy()
                struct.pack_into("<" + layout, data, offset, value)
                self._read(data, 1)

    def test_truncated_header_table_and_last_frame(self):
        for length in (0, 43, _SETUP + 800, _TABLE + 16, len(self.data) - 1):
            with self.subTest(length=length), self.assertRaises(ValueError):
                self._read(self.data[:length], 2)


class DevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "example.CINE"
        self.codes = [0, 64, 256, 512, 768, 1014, 1015, 1023]
        self.linear = np.array([[2, 64, 290, 998], [2267, 4064, 4095, 4095]], dtype="f")
        self.data, _ = _cine([([11] * 8, b""), (self.codes, b"private annotation")])
        struct.pack_into("<ii", self.data, _SETUP + 5732, 64, 1014)
        self.path.write_bytes(self.data)

    def test_expand_then_subtract_black_and_preserve_signed_gbrg(self):
        codes, info = inputs.read(self.path, 1)
        self.assertEqual(info["black_counts"], [64] * 4)
        self.assertEqual(info["white_counts"], 4064)
        settings = pipeline.defaults(info, "manual")
        self.assertEqual(settings["scale"], 4000)
        self.assertIn("matrix", settings["bypass"])
        dev = pipeline.Developer(codes, info)
        np.testing.assert_array_equal(dev.stage(settings, "codes").ravel(), self.codes)
        np.testing.assert_array_equal(dev.stage(settings, "linear"), self.linear)
        np.testing.assert_array_equal(dev.stage(settings, "black"), self.linear - 64)
        # GBRG positions: top-left Gb, top-right B, lower-left R, lower-right Gr.
        rgb = dev.stage(settings, "reconstruct")
        for y, x, c in ((0, 0, 1), (0, 1, 2), (1, 0, 0), (1, 1, 1)):
            np.testing.assert_array_equal(rgb[y, x::2, c], self.linear[y, x::2] - 64)
        self.assertEqual(dev.stage(settings, "expose")[0, 0, 1], np.float32(-62 / 4000))
        settings["black"] = [1, 2, 3, 4]
        np.testing.assert_array_equal(
            dev.stage(settings, "black")[:, :2], self.linear[:, :2] - [[3, 4], [1, 2]]
        )

    def test_curve_bounds_and_packed_calibration(self):
        curve = p10.expand(np.arange(1024))
        self.assertTrue(np.all(curve[1:] >= curve[:-1]))
        self.assertEqual(len(np.unique(curve)), 1007)
        # Vision Research, Phantom Cine File Format, Appendix 1, all 1024 entries.
        self.assertEqual(
            hashlib.sha256(curve.astype("<u2").tobytes()).hexdigest(),
            "0bbeacd109d805facf267ddbb943f1f6bf96520ee8069085301fc83436b52993",
        )
        for codes in ([-1], [1024], [1.5], [True]):
            with self.assertRaises(ValueError):
                p10.expand(codes)
        struct.pack_into("<ii", self.data, _SETUP + 5732, 18, 900)
        self.path.write_bytes(self.data)
        _, info = inputs.read(self.path, 1)
        self.assertEqual(info["black_counts"], [21] * 4)
        self.assertEqual(info["white_counts"], 3159)
        struct.pack_into("<ii", self.data, _SETUP + 5732, 1015, 1016)
        self.path.write_bytes(self.data)
        with self.assertRaises(ValueError):
            inputs.read(self.path, 1)

    def test_cine_recipe_rejects_other_inputs_before_opening_remote(self):
        _, info = inputs.read(self.path, 1)
        recipe = self.root / "recipe.json"
        recipe.write_text(
            json.dumps({"metadata": info, "settings": pipeline.defaults(info)})
        )
        with (
            patch("arriraw.remote.read_only", side_effect=AssertionError) as remote,
        ):
            for args in (
                ["other.exr"],
                ["other.mxf"],
                ["/other.mxf", "--ssh", "example"],
                ["/clip.cine", "--ssh", "example"],
            ):
                with (
                    self.subTest(args=args),
                    patch.object(
                        sys, "argv", ["develop", *args, "--recipe", str(recipe)]
                    ),
                    patch.object(sys, "stderr"),
                    self.assertRaises(SystemExit) as exc,
                ):
                    develop.main()
                self.assertEqual(exc.exception.code, 2)
            remote.assert_not_called()

    def test_native_export_replay_and_privacy(self):
        def run(*argv):
            with patch.object(
                sys, "argv", ["develop", str(self.path), *map(str, argv)]
            ):
                develop.main()

        first = self.root / "original"
        second = self.root / "replay"
        run("--frame", 1, "--stage", "codes", "--export", first)
        recipe = first / "recipe.json"
        saved = recipe.read_text()
        self.assertNotIn(str(self.path.name), saved)
        self.assertNotIn("private annotation", saved)
        self.assertNotIn(str(self.root), saved)
        meta = json.loads(saved)["metadata"]
        self.assertEqual(meta["frame"], 1)
        self.assertEqual(meta["format"], "Phantom CINE")
        with self.assertRaises(ValueError):
            inputs.check_recipe(dict(meta, white_code=1000), meta, frame_override=True)
        run("--recipe", recipe, "--stage", "linear", "--export", second)
        for path, expected in (
            (first / "codes.exr", np.reshape(self.codes, (2, 4))),
            (second / "linear.exr", self.linear),
        ):
            with OpenEXR.File(str(path)) as exr:
                y = exr.channels()["Y"].pixels
                self.assertEqual(y.dtype, np.float32)
                np.testing.assert_array_equal(y, expected)
        for kwargs in (
            {"exr_transfer": "linear"},
            {"order": "lsb"},
        ):
            with self.assertRaises(ValueError):
                inputs.read(self.path, 0, **kwargs)


if __name__ == "__main__":
    unittest.main()
