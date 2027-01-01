"""Numerical controls for the RAW and analytic studies. No sample files needed."""

import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import numpy as np

from arriraw import film_layers as film
from arriraw import light_study as lab
from arriraw import pipeline


class StudyTests(unittest.TestCase):
    def test_matrix_selection_and_inverse_are_local_to_call(self):
        pixel = np.array([[[0.02, 0.05, 0.8]]], dtype="f")
        fit = np.array([[1.1, 0, -0.1], [0.0, 1.3, -0.3], [0, 0, 1.0]])
        for route, target in [
            ("native", pixel),
            ("fit", pixel @ fit.T),
            ("matrix", pixel @ fit.T),
            ("round", pixel),
        ]:
            data = film.render(pixel, route, "sf_input", camera_fit=fit)
            np.testing.assert_allclose(data["sf_input"], target, atol=1e-7)
        self.assertTrue((data["sf_input"] > 0).all())
        default = film.render(pixel, "fit", "sf_input")["sf_input"]
        np.testing.assert_allclose(default, pixel @ pipeline.FIT.T, atol=1e-7)
        for bad in (np.eye(4), np.zeros((3, 3)), np.full((3, 3), np.nan)):
            with self.assertRaises(ValueError):
                film.render(pixel, "matrix", "sf_input", camera_fit=bad)

    @unittest.skipUnless(find_spec("colour"), "Optional colour-science")
    def test_camera_fit_direction_and_neutral(self):
        import colour

        awg = colour.RGB_COLOURSPACES["ARRI Wide Gamut 4"]
        to_sensor = np.array([[0.75, 0.25, 0], [0, 0.8, 0.2], [0.1, 0, 0.9]])
        sensor_from_xyz = np.diag([0.8, 1, 0.6]) @ to_sensor @ awg.matrix_XYZ_to_RGB
        fit = lab.camera_fit(sensor_from_xyz)
        np.testing.assert_allclose(fit @ np.ones(3), np.ones(3), atol=1e-6)
        np.testing.assert_allclose(fit @ to_sensor, np.eye(3), atol=1e-6)

    @unittest.skipUnless(
        find_spec("rawpy") and find_spec("colour"), "Optional RAW dependencies"
    )
    def test_binning_signed_black_wb_orientation_and_saturation(self):
        from contextlib import nullcontext
        from types import SimpleNamespace

        class Sample:
            raw_pattern = np.array([[0, 1], [3, 2]])
            raw_colors_visible = np.tile(raw_pattern, (2, 4))
            raw_image_visible = np.tile(
                np.array([[120, 220], [430, 110]], dtype="uint16"), (2, 4)
            )
            raw_image_visible[0, 4] = 1100
            raw_image_visible[1:4:2, 5:8:2] = 80
            color_desc = b"RGBG"
            black_level_per_channel = (100, 120, 100, 130)
            white_level = 1100
            camera_white_level_per_channel = None
            camera_whitebalance = (4.0, 2.0, 6.0, 2.0)
            sizes = SimpleNamespace(flip=5)
            rgb_xyz_matrix = np.eye(3)

        with patch("rawpy.imread", return_value=nullcontext(Sample())):
            rgb, sat, _, _ = lab.decode("test")
            Sample.camera_white_level_per_channel = (1000, 0, 1000, 430)
            corrected, clipped, _, info = lab.decode("test")
            self.assertEqual(info["clip_thresholds"], [1000, 1100, 1000, 430])
            self.assertTrue(clipped.all())
            np.testing.assert_array_equal(corrected, rgb)
        np.testing.assert_array_equal(sat, [[True], [False]])
        np.testing.assert_allclose(
            rgb[1, 0], [0.04, (100 / 980 + 300 / 970) / 2, 0.03], atol=1e-7
        )
        np.testing.assert_allclose(
            rgb[0, 0], [(1 + 3 * 0.02) / 4 * 2, rgb[1, 0, 1], -0.06], atol=1e-7
        )

    def test_signed_contrast_ranges_and_bounds(self):
        y = np.tile(np.linspace(0.1, 0.9, 9), (6, 1))
        scan = np.repeat((y ** (1 / 2.4))[..., None], 3, axis=-1)
        boxes = [(1, 2, 1, 1), (7, 2, 1, 1)]
        self.assertAlmostEqual(lab.contrast(scan, boxes), -0.6)
        self.assertAlmostEqual(lab.contrast(scan, boxes[::-1]), 0.6)
        np.testing.assert_allclose(lab.sensitivity(scan, boxes), [-0.8, -0.4])
        with self.assertRaises(ValueError):
            lab.window(scan, (-1, 0, 1, 1))
        with self.assertRaises(ValueError):
            lab.contrast(scan * 0, boxes)

    def test_haze_changes_only_where_an_object_channel_would_go_negative(self):
        scan = np.array(
            [[[0.0, 0.0, 0.0], [0.55, 0.55, 0.55], [0, 0, 0.95], [0.1, 0.9, 0.4]]]
        )
        a, b, breach = lab.veil(scan)
        self.assertAlmostEqual(breach, 0.5)
        np.testing.assert_allclose(a[:, :2], b[:, :2])
        self.assertGreaterEqual(a.min() ** 2.4, 0.12 - 1e-8)
        self.assertLess(b.min() ** 2.4, 0.12)

    @unittest.skipUnless(find_spec("colour"), "Optional colour-science")
    def test_zero_crossing_needs_floor_to_make_plateau(self):
        _, signed, floor = lab.blue_ramp(0)
        self.assertTrue(signed[0] < 0 < signed[-1])
        self.assertTrue((np.diff(signed) > 0).all())
        self.assertEqual(int((np.diff(floor) == 0).sum()), 173)
        _, signed, floor = lab.blue_ramp(-2)
        np.testing.assert_array_equal(signed, floor)

    def test_unrelated_file_never_enters_raw_decoder(self):
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d) / "file"
            raw.write_bytes(b"other photo")
            with patch.object(lab, "decode") as decoder:
                with self.assertRaises(ValueError):
                    lab.photo(lab.CASES[0], raw, Path(d))
                decoder.assert_not_called()


if __name__ == "__main__":
    unittest.main()
