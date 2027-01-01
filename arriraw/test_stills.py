import json
import sys
import tempfile
import unittest
from contextlib import nullcontext
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

import numpy as np

from arriraw import stills


class FakeLibRawError(Exception):
    pass


class Raw:
    def __init__(self, image, *, pattern=((0, 1), (3, 2)), top=0, left=0):
        self.raw_image_visible = image
        self.raw_pattern = np.asarray(pattern) if pattern is not None else None
        self.sizes = SimpleNamespace(top_margin=top, left_margin=left, flip=6)
        self.color_desc = b"RGBG"
        self.num_colors = 3
        self.black_level_per_channel = [64, 65, 66, 67]
        self.white_level = 1023
        self.camera_whitebalance = [8, 4, 6, 4]
        self.other = SimpleNamespace(artist="Private Camera Owner")
        self.postprocess = Mock(side_effect=AssertionError("Unexpected postprocess"))

    def raw_color(self, y, x):
        return int(self.raw_pattern[y % 2, x % 2])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        # Simulate the invalidated view of a buffer owned by LibRaw.
        self.raw_image_visible.fill(0)


class ReadStillsTests(unittest.TestCase):
    def setUp(self):
        self.rawpy = SimpleNamespace(
            imread=Mock(),
            LibRawError=FakeLibRawError,
            NotSupportedError=NotImplementedError,
            ColorSpace=SimpleNamespace(raw=object()),
        )
        self.enterContext(patch.dict(sys.modules, {"rawpy": self.rawpy}))
        self.enterContext(
            patch(
                "arriraw.exif.subprocess.run",
                side_effect=AssertionError("Unexpected EXIF"),
            )
        )

    def read(self, raw, path="/test/private.Nef"):
        self.rawpy.imread.return_value = raw
        return stills.read(path)

    def test_bayer_has_visible_phase_and_color_ordered_black_levels(self):
        for top, left, expected_cfa in [
            (0, 0, "RGGB"),
            (0, 1, "GRBG"),
            (1, 0, "GBRG"),
            (1, 1, "BGGR"),
        ]:
            with self.subTest(top=top, left=left):
                counts = np.arange(35, dtype=np.uint16).reshape(5, 7) + 32
                raw = Raw(counts.copy(), top=top, left=left)
                mosaic, info = self.read(raw)
                np.testing.assert_array_equal(mosaic, counts[:4, :6])
                self.assertEqual(mosaic.dtype, np.uint16)
                self.assertEqual(info["cfa"], expected_cfa)
                self.assertEqual(info["coding"], "bayer")
                self.assertEqual(info["black_counts"], [64, 65, 67, 66])
                self.assertEqual(info["white_counts"], 1023)
                self.assertEqual(info["wb_gains"], [2.0, 1.0, 1.5])
                self.assertEqual((info["height"], info["width"]), (4, 6))
                self.assertEqual(info["format"], "NEF")
                self.assertEqual(info["frame"], 0)
                self.assertEqual(info["orientation"], 6)
                self.assertEqual(info["sensor"], "")
                self.assertEqual(len(info["notes"]), 2)
                report = json.dumps(info, allow_nan=False)
                self.assertNotIn("private", report)
                self.assertNotIn("Camera Owner", report)
                raw.postprocess.assert_not_called()

    def test_white_balance_falls_back_to_unity(self):
        for wb in ([0, 1, 1, 0], [1, float("nan"), 1, 0], None):
            with self.subTest(wb=wb):
                raw = Raw(np.zeros((2, 2), dtype=np.uint16))
                raw.camera_whitebalance = wb
                _, info = self.read(raw)
                self.assertEqual(info["wb_gains"], [1.0, 1.0, 1.0])
                self.assertEqual(len(info["notes"]), 1)

    def test_reads_linear_dng_without_processing_the_stack(self):
        codes = np.array(
            [[[64, 65, 66, 999], [1023, 1023, 1023, 1000], [60, 1100, 512, 123]]],
            dtype=np.uint16,
        )
        raw = Raw(codes, pattern=None)
        rgb, info = self.read(raw, "/test/linear.dng")
        expected = [[[0, 0, 0], [1, 1, 1], [-4 / 959, 1035 / 958, 446 / 957]]]
        np.testing.assert_allclose(rgb, expected, rtol=1e-6)
        self.assertEqual(rgb.dtype, np.float32)
        self.assertEqual((info["coding"], info["cfa"]), ("rgb", None))
        self.assertEqual((info["height"], info["width"]), (1, 3))
        self.assertEqual((info["black_counts"], info["white_counts"]), ([0] * 4, 1))
        self.assertEqual(info["wb_gains"], [2.0, 1.0, 1.5])
        raw.postprocess.assert_not_called()

    def test_demosaics_xtrans_as_linear_camera_rgb(self):
        pattern = [
            [1, 1, 0, 1, 1, 2],
            [1, 1, 2, 1, 1, 0],
            [2, 0, 1, 0, 2, 1],
            [1, 1, 2, 1, 1, 0],
            [1, 1, 0, 1, 1, 2],
            [0, 2, 1, 2, 0, 1],
        ]
        raw = Raw(np.zeros((6, 6), dtype=np.uint16), pattern=pattern)
        raw.postprocess = Mock(
            return_value=np.array([[[0, 32768, 65535]]], dtype=np.uint16)
        )
        rgb, info = self.read(raw, "/test/xtrans.raf")
        np.testing.assert_allclose(rgb, [[[0, 32768 / 65535, 1]]])
        self.assertEqual(rgb.dtype, np.float32)
        self.assertEqual((info["coding"], info["cfa"]), ("rgb", None))
        self.assertEqual(info["wb_gains"], [2.0, 1.0, 1.5])
        self.assertEqual((info["width"], info["height"]), (1, 1))
        opts = raw.postprocess.call_args.kwargs
        self.assertEqual(opts["user_wb"], [1, 1, 1, 1])
        self.assertEqual(opts["output_color"], self.rawpy.ColorSpace.raw)
        self.assertEqual(opts["gamma"], (1, 1))
        self.assertEqual(opts["output_bps"], 16)
        self.assertEqual(opts["user_flip"], 0)
        self.assertTrue(opts["no_auto_bright"])
        self.assertFalse(opts["use_camera_wb"])
        self.assertFalse(opts["use_auto_wb"])

    def test_reads_monochrome_without_mosaic_or_gains(self):
        raw = Raw(
            np.array([[60, 64, 1023, 1100, 512]], dtype=np.uint16), pattern=((6,),)
        )
        raw.num_colors = 1
        rgb, info = self.read(raw, "/test/mono.dng")
        expected = np.array([[-4, 0, 959, 1036, 448]], dtype=np.float32) / 959
        np.testing.assert_allclose(rgb, np.repeat(expected[:, :, None], 3, axis=2))
        self.assertEqual(rgb.dtype, np.float32)
        self.assertEqual((info["coding"], info["cfa"]), ("rgb", None))
        self.assertEqual(info["wb_gains"], [1.0] * 3)
        self.assertEqual((info["height"], info["width"]), (1, 5))
        raw.postprocess.assert_not_called()

    def test_develops_non_dng_stacks_through_libraw(self):
        for channels in (3, 4):
            with self.subTest(channels=channels):
                raw = Raw(np.zeros((1, 2, channels), dtype=np.uint16), pattern=None)
                raw.postprocess = Mock(
                    return_value=np.array(
                        [[[0, 32768, 65535], [0, 0, 0]]], dtype=np.uint16
                    )
                )
                rgb, info = self.read(raw, "/test/stack.x3f")
                np.testing.assert_allclose(rgb, [[[0, 32768 / 65535, 1], [0, 0, 0]]])
                self.assertEqual(rgb.dtype, np.float32)
                self.assertEqual((info["coding"], info["cfa"]), ("rgb", None))
                self.assertEqual(info["wb_gains"], [1.0] * 3)
                raw.postprocess.assert_called_once()

    def test_rejects_an_unsupported_pattern_or_stack_channels(self):
        for raw in (
            Raw(np.zeros((4, 4), dtype=np.uint16), pattern=np.zeros((4, 4))),
            Raw(np.zeros((4, 4), dtype=np.uint16), pattern=None),
            Raw(np.zeros((1, 2, 2), dtype=np.uint16), pattern=None),
        ):
            with self.subTest(
                shape=raw.raw_image_visible.shape, pattern=raw.raw_pattern
            ):
                with self.assertRaises(ValueError):
                    self.read(raw, "/test/unsupported.x3f")
                raw.postprocess.assert_not_called()

    def test_rejects_non_rgb_or_low_precision_stack_output(self):
        for image in (
            np.zeros((1, 2, 3), dtype=np.uint8),
            np.zeros((1, 2, 4), dtype=np.uint16),
            np.zeros((0, 2, 3), dtype=np.uint16),
        ):
            with self.subTest(shape=image.shape, dtype=image.dtype):
                raw = Raw(np.zeros((1, 2, 3), dtype=np.uint16), pattern=None)
                raw.postprocess = Mock(return_value=image)
                with self.assertRaisesRegex(ValueError, "16-bit RGB"):
                    self.read(raw, "/test/stack.x3f")

    def test_rejects_non_bayer_rgb_patterns(self):
        for pattern, desc in [
            (((0, 1), (3, 2)), b"RGBE"),
            (((0, 2), (1, 3)), b"RGBG"),
        ]:
            with self.subTest(desc=desc, pattern=pattern):
                raw = Raw(np.zeros((2, 2), dtype=np.uint16), pattern=pattern)
                raw.color_desc = desc
                with self.assertRaisesRegex(ValueError, "Unsupported RAW CFA"):
                    self.read(raw)
                raw.postprocess.assert_not_called()

    def test_rejects_invalid_counts_or_levels(self):
        for image, white in [
            (np.zeros((2, 2), dtype=float), 1023),
            (np.zeros((1, 2), dtype=np.uint16), 1023),
            (np.zeros((2, 2), dtype=np.uint16), 64),
        ]:
            with self.subTest(shape=image.shape, dtype=image.dtype, white=white):
                raw = Raw(image)
                raw.white_level = white
                with self.assertRaises(ValueError):
                    self.read(raw)

    def test_converts_libraw_errors_to_readable_failures(self):
        self.rawpy.imread.side_effect = FakeLibRawError("unsupported format")
        with self.assertRaisesRegex(ValueError, "LibRaw could not decode CR2"):
            stills.read("/test/bad.cr2")

    def test_rejects_unsupported_libraw_buffer_without_downconversion(self):
        raw = Raw(np.zeros((1, 2, 3), dtype=np.uint16), pattern=None)
        self.rawpy.imread.return_value = nullcontext(raw)
        with (
            patch.object(
                Raw,
                "raw_image_visible",
                new_callable=PropertyMock,
                create=True,
                side_effect=RuntimeError("unsupported raw data"),
            ),
            self.assertRaisesRegex(ValueError, "visible 16-bit RAW buffer"),
        ):
            stills.read("/test/float.dng")
        raw.postprocess.assert_not_called()


@unittest.skipUnless(
    find_spec("rawpy") and find_spec("tifffile"), "requires RAW and TIFF support"
)
class LibRawLayoutTests(unittest.TestCase):
    def test_reads_monochrome_dng_with_no_cfa(self):
        import tifffile

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mono.dng"
            codes = np.full((32, 66), 64, dtype=np.uint16)
            codes[0, :3] = 60, 1023, 1100
            tifffile.imwrite(
                path,
                codes,
                photometric=34892,  # LinearRaw
                metadata=None,
                extratags=[
                    (271, "s", 0, "Test", False),  # Make
                    (272, "s", 0, "Mono", False),  # Model
                    (50706, "B", 4, (1, 4, 0, 0), False),  # DNGVersion
                    (50707, "B", 4, (1, 1, 0, 0), False),  # DNGBackwardVersion
                    (50708, "s", 0, "Test Mono", False),  # UniqueCameraModel
                    (50714, "2I", 1, (64, 1), False),  # BlackLevel
                    (50717, "I", 1, 1023, False),  # WhiteLevel
                ],
            )
            samples, info = stills.read(path)
        expected = (codes.astype(np.float32) - 64) / (1023 - 64)
        np.testing.assert_array_equal(
            samples, np.repeat(expected[:, :, None], 3, axis=2)
        )
        self.assertEqual((info["coding"], info["cfa"]), ("rgb", None))


if __name__ == "__main__":
    unittest.main()
