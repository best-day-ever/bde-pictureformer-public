"""Numerical and export checks independent of proprietary software and media."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import OpenEXR

from src.model import evaluate

from . import measure
from . import pipeline as pipe
from .develop import _export_frame, detail, preview


class DeveloperChecks(unittest.TestCase):
    def setUp(self):
        self.x = np.random.default_rng(42).integers(
            215, 2300, (128, 160), dtype=np.uint16
        )
        self.info = {"cfa": "RGGB", "black_al": 256, "max_al": 5119, "frame": 0}
        self.dev = pipe.Developer(self.x, self.info)
        self.o = pipe.defaults(self.info)

    def test_exact_model_and_bypass(self):
        self.o.update(ev=1.0, mix=0.27, flight=-0.4, contrast=1.2)
        original = self.x.copy()
        q = dict(self.dev.taps(self.o))
        np.testing.assert_array_equal(q["normalize"], q["matrix"])
        np.testing.assert_array_equal(q["expose"], q["matrix"] * 2)
        expected = evaluate(
            q["normalize"], pf_ev=1.0, pf_cross=0.27, pf_bend=-0.4, pf_slope=1.2
        )
        np.testing.assert_allclose(q["picture"], expected, rtol=2e-6, atol=2e-7)
        self.o["bypass"] = list(pipe.BYPASS)
        raw = self.dev.stage(self.o, "picture")
        np.testing.assert_array_equal(raw[..., 0], q["linear"][::2, ::2])
        np.testing.assert_array_equal(self.x, original)

    def test_per_site_calibration_and_negative_excursions(self):
        dark = np.zeros(self.x.shape, dtype="f")
        dark[0, 0] = 17
        self.x[0, 0] = 253
        dev = pipe.Developer(self.x, self.info, dark=dark, flat=np.full_like(dark, 2))
        self.o.update(gain=[0.5, 2, 1, 1])
        q = dict(dev.taps(self.o))
        self.assertEqual(q["black"][0, 0], -3)
        self.assertEqual(q["calibration"][0, 0], -20)
        self.assertEqual(q["reconstruct"][0, 0, 0], -20)
        self.assertEqual(q["calibration"][0, 1], q["black"][0, 1] * 4)
        self.assertTrue(np.isfinite(q["picture"]).all())
        with self.assertRaises(ValueError):
            pipe.Developer(self.x, self.info, flat=dark)

    def test_spectral_proxy_and_wb(self):
        mix = pipe.response_matrix([580, 550, 450], [45, 45, 33])
        self.assertTrue((mix >= 0).all())
        np.testing.assert_allclose(mix @ np.ones(3), 1, atol=1e-6)
        np.testing.assert_array_equal(pipe.illuminant(4920, -1), np.ones(3))
        self.o["bypass"].remove("response")
        self.o["kelvin"] = 3000
        q = dict(self.dev.taps(self.o))
        self.assertFalse(np.allclose(q["response"], q["normalize"]))
        self.assertGreater(pipe.illuminant(3000, -1)[2], 1.0)

    def test_local_gate_and_full_context_crop(self):
        self.o["bypass"].remove("local")
        self.o.update(local=0.3, radius=3)
        a = np.full((17, 17, 3), 0.18, dtype="f")
        np.testing.assert_allclose(pipe.local_mix(a, self.o), 0.14)
        a[8, 8] = 4.0
        self.assertGreater(
            pipe.local_mix(a, self.o)[8, 8], pipe.local_mix(a / 128, self.o)[8, 8]
        )
        for method in ("edge", "tile", "bilinear"):
            self.o["method"] = method
            full = self.dev.stage(self.o, "picture")
            crop = detail(self.dev, self.o, "picture", [0.5, 0.5])
            step = 2 if method == "tile" else 1
            np.testing.assert_allclose(
                crop, full[60 // step : 68 // step, 74 // step : 84 // step], atol=1e-6
            )

    def test_reference_branch_and_signed_log(self):
        values = np.linspace(-0.03, 6, 256)
        np.testing.assert_allclose(
            measure.decode(pipe.logc4(values)), values, atol=1e-7
        )
        options = pipe.defaults(self.info, "arri")
        encoded = self.dev.stage(options, "log")
        ref = pipe.Developer(self.x, self.info, resolve=encoded)
        np.testing.assert_array_equal(ref.stage(options, "error"), 0)
        with self.assertRaises(ValueError):
            ref.stage(options, "picture")
        with self.assertRaises(ValueError):
            self.dev.stage(options, "reference")
        np.testing.assert_allclose(
            ref.stage(self.o, "picture"), self.dev.stage(self.o, "picture")
        )

    def test_holdout_independent_of_fitted_matrix(self):
        rgb = np.random.default_rng(1).random((8, 8, 3))
        target = rgb @ pipe.FIT.T
        matrix, hold = measure.fit(rgb, target)
        np.testing.assert_allclose(matrix, pipe.FIT)
        target[hold] = 0
        np.testing.assert_array_equal(measure.fit(rgb, target)[0], matrix)
        with self.assertRaises(ValueError):
            measure.fit(np.ones_like(rgb), target)

    def test_interactive_export_publishes_only_complete_frames(self):
        class Interrupted:
            def export(_, folder, *args, **kwargs):
                folder.mkdir()
                (folder / "partial.exr").write_bytes(b"partial")
                self.assertFalse(dest.exists())
                raise OSError("Volume full")

        with tempfile.TemporaryDirectory() as work:
            dest = Path(work) / "Frame-test"
            with self.assertRaisesRegex(OSError, "Volume full"):
                _export_frame(Interrupted(), dest, self.o, "expose", "fit")
            self.assertEqual(list(Path(work).iterdir()), [])
            _export_frame(self.dev, dest, self.o, "expose", "fit")
            self.assertTrue((dest / "recipe.json").is_file())
            self.assertTrue((dest / "expose.exr").is_file())

    def test_export_and_replay(self):
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "out"
            files = self.dev.export(dest, self.o)
            recipe = json.loads((dest / "recipe.json").read_text())
            self.assertEqual(self.o, recipe["settings"])
            for name, a in self.dev.taps(self.o):
                read = (
                    OpenEXR.File(str(dest / (name + ".exr")))
                    .channels()["RGB" if a.ndim == 3 else "Y"]
                    .pixels
                )
                self.assertEqual(read.dtype, np.float32)
                np.testing.assert_array_equal(read, a)
                self.assertEqual(files[name], list(a.shape))
            planes = OpenEXR.File(
                str(dest / "planes.exr"), separate_channels=True
            ).channels()
            self.assertEqual(set(planes), {"sensor." + c for c in pipe.CHANNELS})
            with self.assertRaises(FileExistsError):
                self.dev.export(dest, self.o)

    def test_identical_references_survive_overview_reduction(self):
        x = np.tile(self.x[:8], (1, 13))
        options = pipe.defaults(self.info, "arri")
        encoded = pipe.Developer(x, self.info).stage(options, "log")
        dev = pipe.Developer(x, self.info, resolve=encoded)
        error = dev.stage(options, "error", preview=True)
        self.assertEqual(error.shape, (4, 1040, 3))
        np.testing.assert_array_equal(error, 0)
        np.testing.assert_array_equal(dict(dev.taps(options, preview=True))["error"], 0)
        encoded[:, ::2] += 0.125
        encoded[:, 1::2] -= 0.125
        np.testing.assert_allclose(
            dev.stage(options, "error", preview=True), 0.125, atol=1e-7
        )

    def test_preview_counts_after_normalization_bypass(self):
        self.o["bypass"].append("normalize")
        before = preview(self.dev, self.o, "balance")
        for stage in ("normalize", "response", "matrix", "expose"):
            self.assertEqual(preview(self.dev, self.o, stage), before)

    def test_preview_keeps_sensor_samples(self):
        original = self.x.copy()
        for stage in ("linear", "codes", "picture", "expose", "local"):
            png, lo, hi = preview(self.dev, self.o, stage)
            self.assertLessEqual(lo, hi)
            self.assertTrue(png.startswith(b"\x89PNG"))
        np.testing.assert_array_equal(original, self.x)
        for setting in (
            {"scale": 0},
            {"ev": float("nan")},
            {"wb": [1.0, 2.0]},
            {"output": "unknown"},
        ):
            with self.assertRaises(ValueError):
                self.dev.stage(dict(self.o, **setting), "picture")
