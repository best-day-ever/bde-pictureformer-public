"""Cross-stage and legacy checks for the native-to-print experiment."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import OpenEXR

from . import dyes
from . import pipeline as pipe
from .develop import detail, preview


class FormationTests(unittest.TestCase):
    def setUp(self):
        self.info = {"cfa": "RGGB", "black_al": 256, "max_al": 5119}
        codes = np.random.default_rng(42).integers(
            180, 2601, size=(256, 384), dtype=np.uint16
        )
        self.dev = pipe.Developer(codes, self.info)
        self.o = pipe.defaults(self.info, "dye")

    def test_native_fitted_and_inverse(self):
        native = dict(self.dev.taps(self.o))
        self.assertNotIn("picture", native)
        np.testing.assert_array_equal(native["matrix"], native["normalize"])
        np.testing.assert_array_equal(native["below_zero"], native["expose"] < 0)
        self.assertGreater(native["below_zero"].sum(), 0)
        self.o["bypass"].remove("matrix")
        self.o["matrix"] = pipe.FIT.ravel().tolist()
        matrix = dict(self.dev.taps(self.o))
        self.assertGreater(np.abs(matrix["dye"] - native["dye"]).mean(), 0.001)
        self.o["undo"] = 1
        back = dict(self.dev.taps(self.o))
        np.testing.assert_allclose(
            back["inverse"], native["normalize"], atol=1e-6, rtol=4e-7
        )
        np.testing.assert_allclose(back["dye"], native["dye"], atol=2e-6)
        self.o["matrix"] = [1] * 9
        with self.assertRaises(ValueError):
            pipe.validate(self.o)

    def test_print_bypasses_and_colour_presets(self):
        self.o.update(
            stock=4, neg_slope=0.83, neg_max=1.99, coupling=0.21, dye_width=[38, 46, 22]
        )
        original = self.dev.stage(self.o, "negative")
        for preset in pipe.PRINTS.values():
            trace = dict(self.dev.taps(dict(self.o, **preset)))
            with self.subTest(preset=preset["print_slope"]):
                np.testing.assert_array_equal(trace["negative"], original)
                self.assertTrue(np.isfinite(trace["dye"]).all())
                self.assertLessEqual(trace["dye"].max(), 1)
        self.o["bypass"].extend(["dyes", "printer"])
        self.o.update(printer=[0.1, 0.2, 0.3], dye_gain=[0.8, 1.3, 1.2])
        trace = dict(self.dev.taps(self.o))
        np.testing.assert_allclose(
            trace["transmission"], 10 ** -trace["negative"], atol=1e-6
        )
        np.testing.assert_array_equal(trace["print_light"], trace["transmission"])
        np.testing.assert_allclose(
            trace["paper"], 10 ** -trace["print_density"], atol=1e-6
        )

    def test_scatter_redistribution_and_detail_context(self):
        a = np.full((67, 67, 3), 0.18, dtype="f")
        np.testing.assert_array_equal(pipe.scatter(a, self.o, 1), a)
        a[30, 30] = 100
        scattered = pipe.scatter(a, self.o, 1)
        self.assertGreater(scattered[31, 30, 0], scattered[31, 30, 1])
        self.assertLess(scattered[30, 30, 0], a[30, 30, 0])
        np.testing.assert_allclose(
            scattered.sum((0, 1), dtype=float), a.sum((0, 1), dtype=float), atol=0.0001
        )
        self.o["bypass"].remove("scatter")
        self.o["bypass"].remove("local")
        self.o.update(spread=12, radius=5)
        for method in ("tile", "edge"):
            self.o["method"] = method
            step = 2 if method == "tile" else 1
            full = self.dev.stage(self.o, "dye")
            crop = detail(self.dev, self.o, "dye", [0.5, 0.5])
            np.testing.assert_allclose(
                crop,
                full[120 // step : 136 // step, 180 // step : 204 // step],
                atol=2e-6,
            )

    def test_legacy_defaults_and_isolated_presets(self):
        orig = pipe.defaults(self.info)
        old = {
            k: v
            for k, v in orig.items()
            if k not in dyes.DEFAULTS and k not in pipe.EXPERIMENT
        }
        old["bypass"] = ["response", "local", "matrix"]
        upgraded = pipe.restore_recipe(old)
        np.testing.assert_array_equal(
            self.dev.stage(orig, "picture"), self.dev.stage(upgraded, "picture")
        )
        self.assertEqual(len(old["bypass"]), 3)
        upgraded["dye_peak"][1] = 600
        self.assertEqual(orig["dye_peak"][1], 540)
        del upgraded["neg_max"]
        with self.assertRaises(ValueError):
            pipe.restore_recipe(upgraded)

    def test_density_exr_is_data_and_replays(self):
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "dye"
            self.o.update(pipe.PRINTS["Warm"])
            self.dev.export(dest, self.o, "all")
            o = pipe.restore_recipe(
                json.loads((dest / "recipe.json").read_text())["settings"]
            )
            for name in (
                "below_zero",
                "negative",
                "transmission",
                "print_light",
                "print_density",
                "paper",
                "dye",
            ):
                data = (
                    OpenEXR.File(str(dest / (name + ".exr"))).channels()["RGB"].pixels
                )
                self.assertEqual(data.dtype, np.float32)
                np.testing.assert_array_equal(data, self.dev.stage(o, name))
                png, *_ = preview(self.dev, o, name)
                self.assertTrue(png.startswith(b"\x89PNG"))
            self.assertGreater(self.dev.stage(o, "negative").max(), 1)
