"""Cross-source numerical checks. No external camera files required."""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import OpenEXR

from . import develop, inputs, pipeline


class Inputs(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.path = self.folder / "private.exr"
        self.rgb = np.broadcast_to(
            np.array([-0.125, 0.25, 4], dtype="f"), (31, 43, 3)
        ).copy()
        self.bayer = {
            "format": "DNG",
            "coding": "bayer",
            "cfa": "RGGB",
            "frame": 0,
            "black_counts": [1024, 1016, 1032, 1024],
            "white_counts": 16384,
            "wb_gains": [2, 1, 1.5],
        }

    def test_linear_bayer_preserves_counts_and_two_green_offsets(self):
        codes = np.full((32, 48), 1000, dtype=np.uint16)
        codes[0, :2] = [13000, 11500]
        dev = pipeline.Developer(codes, self.bayer)
        o = pipeline.defaults(self.bayer)
        self.assertEqual(o["scale"], 15360)
        self.assertEqual(o["wb"], [2, 1, 1.5])
        self.assertEqual(pipeline.defaults(self.bayer, "manual")["wb"], [1] * 3)
        stages = dict(dev.taps(dict(o, method="tile", output="expose")))
        np.testing.assert_array_equal(stages["linear"], codes)
        np.testing.assert_array_equal(
            stages["black"][2:4, :2], [[-24, -16], [-32, -24]]
        )
        np.testing.assert_allclose(
            stages["expose"][1, 1], np.array([-48, -24, -36]) / 15360
        )
        np.testing.assert_array_equal(stages["matrix"], stages["normalize"])
        self.assertTrue(develop.preview(dev, o, "codes")[0].startswith(b"\x89PNG"))
        dev.export(self.folder / "raw", o, "calibration")
        with OpenEXR.File(
            str(self.folder / "raw/planes.exr"), separate_channels=True
        ) as f:
            self.assertEqual(f.channels()["sensor.Gr"].pixels[1, 1], -16)

    def test_preview_cache_does_not_skip_requested_mosaic_or_changed_black(self):
        codes = np.full((32, 48), 1100, dtype=np.uint16)
        dev = pipeline.Developer(codes, self.bayer)
        o = pipeline.defaults(self.bayer)
        rgb = dev.stage(o, "reconstruct", preview=True)
        self.assertIs(dev.stage(dict(o, ev=1), "reconstruct", preview=True), rgb)
        self.assertEqual(dev.stage(o, "black", preview=True)[0, 0], 76)
        o["black"][0] += 5
        self.assertAlmostEqual(dev.stage(o, "reconstruct", preview=True)[0, 0, 0], 71)
        self.assertEqual(next(dev.taps(o, preview=True))[0], "codes")

    def test_float_exr_has_no_mosaic_or_camera_fit(self):
        pipeline.float_exr(self.path, self.rgb, "test")
        samples, info = inputs.read(self.path)
        dev = pipeline.Developer(samples, info)
        o = pipeline.defaults(info)
        stages = dict(dev.taps(o))
        self.assertEqual(next(iter(stages)), "reconstruct")
        np.testing.assert_array_equal(stages["expose"], self.rgb)
        self.assertEqual(develop.detail(dev, o, "reconstruct", [1, 1]).shape, (2, 2, 3))
        self.assertTrue(develop.thumbnails(dev, o))
        self.assertNotIn("codes", develop.config(dev, {})["labels"])
        self.assertNotIn("arri", develop.config(dev, {})["presets"])
        self.assertNotIn("black", dev.export(self.folder / "rgb", o))
        np.testing.assert_array_equal(
            inputs.read_rgb(self.folder / "rgb/expose.exr"), self.rgb
        )
        recipe = json.loads((self.folder / "rgb/recipe.json").read_text())
        self.assertNotIn(self.path.stem, json.dumps(recipe))
        inputs.check_recipe(recipe["metadata"], info)
        for mode in ("arri", "spektrafilm"):
            with self.assertRaises(ValueError):
                pipeline.defaults(info, mode)
        for output in ("log", "reveal", "spektrafilm"):
            with self.assertRaises(ValueError):
                dev.export(self.folder / "invalid", dict(o, output=output))
        self.assertFalse((self.folder / "invalid").exists())
        with self.assertRaises(ValueError):
            pipeline.Developer(samples, info, flat=np.ones_like(samples))

    def test_exr_channels_preserve_linear_values(self):
        planes = {
            k: np.full((2, 4), v / 1023, dtype="f")
            for k, v in zip("RGBA", [95, 420, 598, 0])
        }
        OpenEXR.File({}, planes).write(str(self.path))
        rgb, info = inputs.read(self.path, exr_transfer="linear")
        np.testing.assert_allclose(rgb[0, 0], np.array([95, 420, 598]) / 1023)
        self.assertEqual(info["exr_transfer"], "linear")
        half = self.rgb.astype("float16")
        OpenEXR.File({}, {"RGB": half}).write(str(self.path))
        np.testing.assert_array_equal(inputs.read_rgb(self.path), self.rgb)
        for data in (
            {"Y": planes["G"]},
            {"RGB": np.zeros_like(self.rgb, dtype="uint32")},
            {"RGB": np.full_like(self.rgb, np.nan)},
        ):
            OpenEXR.File({}, data).write(str(self.path))
            with self.assertRaises(ValueError):
                inputs.read_rgb(self.path)

    def test_frame_is_a_numeric_index_into_one_dng_sequence(self):
        for name in ("shot10.dng", "shot2.DNG", ".ignored.dng", "notes.txt"):
            (self.folder / name).touch()
        with patch.object(
            inputs.stills, "read", return_value=(None, self.bayer)
        ) as read:
            _, info = inputs.read(self.folder, 1)
            read.assert_called_once_with(self.folder / "shot10.dng")
            self.assertEqual(
                (info["frame"], info["frames"], info["sequence_number"]), (1, 2, 10)
            )
            with self.assertRaises(ValueError):
                inputs.read(self.folder, 2)
            for name in ("shot02.dng", "other3.dng", "single.dng"):
                p = self.folder / name
                p.touch()
                with self.assertRaises(ValueError):
                    inputs.read(self.folder)
                p.unlink()
            read.assert_called_once()

    def test_routes_additional_raw_stills_case_insensitively(self):
        samples = np.zeros((2, 2), dtype=np.uint16)
        with patch.object(
            inputs.stills, "read", return_value=(samples, self.bayer)
        ) as read:
            for suffix in ("SRF", "MRW", "SRW", "DCR", "PTX", "RWL", "CAP", "X3F"):
                with self.subTest(suffix=suffix):
                    path = self.folder / f"capture.{suffix}"
                    result, _ = inputs.read(path)
                    self.assertIs(result, samples)
                    read.assert_called_with(path)
            calls = read.call_count
            with self.assertRaises(ValueError):
                inputs.read(self.folder / "capture.SRF", frame=1)
            self.assertEqual(read.call_count, calls)

    def test_recipe_checks_sequence_number_unless_index_is_explicit(self):
        for name in ("shot2.dng", "shot10.dng"):
            (self.folder / name).touch()

        def fake_read(path):
            return np.full((16, 16), 1100, dtype=np.uint16), self.bayer.copy()

        def run(output, *flags):
            args = [
                "develop",
                str(self.folder),
                "--export",
                str(self.folder / output),
                "--stage",
                "codes",
                *flags,
            ]
            with patch.object(sys, "argv", args), patch("builtins.print"):
                develop.main()

        with patch.object(inputs.stills, "read", side_effect=fake_read):
            run("saved", "--frame", "1")
            recipe = str(self.folder / "saved/recipe.json")
            (self.folder / "shot3.dng").touch()
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                run("unexpected", "--recipe", recipe)
            self.assertEqual(error.exception.code, 2)
            self.assertFalse((self.folder / "unexpected").exists())
            for index, expected in ((1, 3), (2, 10)):
                run(str(index), "--recipe", recipe, "--frame", str(index))
                data = json.loads(
                    (self.folder / str(index) / "recipe.json").read_text()
                )
                self.assertEqual(data["metadata"]["sequence_number"], expected)

    def test_recipe_boundaries_and_input_flags(self):
        inputs.check_recipe({}, {"coding": "packed13"})
        inputs.check_recipe({"coding": "packed13"}, {"coding": "hde13"})
        for other in (
            {"coding": "packed13"},
            dict(self.bayer, cfa="BGGR"),
            dict(self.bayer, format="ARW"),
            dict(self.bayer, white_counts=4095),
        ):
            with self.assertRaises(ValueError):
                inputs.check_recipe(self.bayer, other)
        for args in (
            {"frame": -1},
            {"frame": 1},
            {"order": "lsb"},
        ):
            with self.assertRaises(ValueError):
                inputs.read(self.path, **args)
        with self.assertRaises(ValueError):
            inputs.read("image.arw", exr_transfer="linear")
        with self.assertRaises(ValueError):
            inputs.read("image.mp4")
