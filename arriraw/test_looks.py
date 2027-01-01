"""Numerical behaviour of the creative controls, recipe transitions and contact sheet."""

import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import OpenEXR
from PIL import Image

from . import develop, looks, pipeline, stocks


class LookTests(unittest.TestCase):
    def setUp(self):
        info = {"cfa": "RGGB", "black_al": 256, "max_al": 5119, "frame": 40}
        codes = np.random.default_rng(42).integers(
            197, 2450, size=(96, 128), dtype=np.uint16
        )
        self.dev = pipeline.Developer(codes, info)
        self.options = pipeline.defaults(info)

    def test_preset_changes_preserve_raw_and_distinguish_looks(self):
        initial = pipeline.defaults(self.dev.info, "arri")
        initial.update(ev=1, undo=1, wb=[1.6, 1, 1.3], black=[230, 240, 250, 260])
        initial["bypass"].append("calibration")
        raw = self.dev.stage(initial, "expose")
        results = set()
        for key in looks.PRESETS:
            opt = looks.apply(initial, key)
            trace = dict(self.dev.taps(opt))
            np.testing.assert_array_equal(trace["expose"], raw)
            self.assertTrue(all(np.isfinite(a).all() for a in trace.values()))
            output = trace[opt["output"]]
            self.assertGreaterEqual(output.min(), 0)
            self.assertLessEqual(output.max(), 1)
            results.add(output.tobytes())
        self.assertEqual(len(results), len(looks.PRESETS))
        changed = looks.apply(initial, "pan")
        changed["filter"][0] = 0.99
        self.assertNotEqual(looks.apply(initial, "pan")["filter"][0], 0.99)

    def test_sheet_is_rendered_from_current_records(self):
        opts = self.options
        for ev in (0, -2):
            opts["ev"] = ev
            png = develop.thumbnails(self.dev, opts)
            strip = np.asarray(Image.open(io.BytesIO(png)))
            for key, frame in zip(looks.PRESETS, np.split(strip, len(looks.PRESETS))):
                o = looks.apply(opts, key)
                expected = self.dev.stage(o, o["output"])
                np.testing.assert_array_equal(
                    frame, np.rint(expected * 255).astype("uint8")
                )

    def test_ratio_preservation_and_monochrome_filter(self):
        rgb = np.array(
            [[[0, 0, 0], [0.2, 0.5, 1.1], [4, 10, 22], [-1, 0, 0]]], dtype="f"
        )

        def run(key, **values):
            return dict(
                self.dev.form(dict(looks.apply(self.options, key), **values), rgb, 1)
            )

        a = run("ratio")["ratio"] ** 2.4
        np.testing.assert_array_equal(a[0, [0, 3]], 0)
        np.testing.assert_allclose(
            a[0, 1:3] / a[0, 1:3, 2:], rgb[0, 1:3] / rgb[0, 1:3, 2:], rtol=1e-6
        )
        mono = run("pan", grain=0, filter=[1, 0, 0])
        np.testing.assert_array_equal(mono["filtered"], np.maximum(rgb[..., 0], 0))
        np.testing.assert_array_equal(np.ptp(mono["silver"], axis=-1), 0)
        np.testing.assert_array_equal(run("pan", filter=[0, 0, 0])["silver"], 0)
        self.assertGreater(np.ptp(run("split")["silver"], axis=-1).max(), 0)

    def test_stock_pivot_order_and_separation(self):
        ev = np.linspace(-10, 10, 401, dtype="f")
        rgb = np.repeat((0.18 * np.exp2(ev))[None, :, None], 3, axis=-1)
        curves = []
        for stock in range(1, len(stocks.NAMES)):
            o = dict(looks.apply(self.options, "print"), stock=stock, mix=0, coupling=0)
            neg = dict(self.dev.form(o, rgb, 1))["negative"][0]
            self.assertGreaterEqual(np.diff(neg, axis=0).min(), -1e-6)
            np.testing.assert_allclose(neg[200], 1.1, atol=1e-6)
            np.testing.assert_allclose(neg[0], 0, atol=1e-6)
            np.testing.assert_allclose(neg[-1], 2.2, atol=1e-6)
            curves.append(neg.tobytes())
        self.assertEqual(len(set(curves)), 4)
        for stock in [-1, 0.5, len(stocks.NAMES)]:
            with self.assertRaises(ValueError):
                pipeline.validate(dict(self.options, stock=stock))

    def test_full_frame_grain_matches_detail_and_recipe(self):
        for method in ["edge", "tile"]:
            o = dict(
                looks.apply(self.options, "500t"), spread=4, radius=3, method=method
            )
            step = 2 if method == "tile" else 1
            full = self.dev.stage(o, "dye")
            crop = develop.detail(self.dev, o, "dye", [0.5, 0.5])
            np.testing.assert_allclose(
                crop, full[44 // step : 50 // step, 60 // step : 68 // step], atol=3e-6
            )
            no_grain = dict(o, bypass=[*o["bypass"], "grain"])
            self.assertFalse(np.array_equal(self.dev.stage(no_grain, "dye"), full))
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "look"
                self.dev.export(folder, o, "dye")
                settings = pipeline.restore_recipe(
                    json.loads((folder / "recipe.json").read_text())["settings"]
                )
                data = OpenEXR.File(str(folder / "dye.exr")).channels()["RGB"].pixels
                np.testing.assert_array_equal(self.dev.stage(settings, "dye"), data)

    def test_film_reference_needs_awg4_and_never_touches_native_print(self):
        opt = pipeline.defaults(self.dev.info, "arri")
        reference = np.full((*self.dev.codes.shape, 3), 0.22, dtype="f")
        dev = pipeline.Developer(
            self.dev.codes, self.dev.info, resolve=reference, film=lambda a: a * 0.5
        )
        np.testing.assert_array_equal(
            dev.stage(opt, "film"), dev.stage(opt, "log") * 0.5
        )
        np.testing.assert_array_equal(dev.stage(opt, "reference_film"), reference * 0.5)
        with self.assertRaises(ValueError):
            dev.stage(dict(opt, undo=1), "film")
        opt["bypass"].append("matrix")
        with self.assertRaises(ValueError):
            dev.stage(opt, "film")
        np.testing.assert_array_equal(dev.stage(opt, "reference_film"), reference * 0.5)
        print_options = looks.apply(opt, "500t")
        np.testing.assert_array_equal(
            dev.stage(print_options, "dye"), self.dev.stage(print_options, "dye")
        )
        with self.assertRaises(ValueError):
            dev.stage(print_options, "film")

    def test_retention_and_older_print_recipes(self):
        opt = looks.apply(self.options, "bleach")
        q = dict(self.dev.taps(opt))
        diff = q["retention"] - q["print_density"]
        self.assertLess(np.ptp(diff, axis=-1).max(), 3e-7)
        opt["bypass"].append("retention")
        no = dict(self.dev.taps(opt))
        self.assertTrue(np.all(no["paper"] >= q["paper"] - 1e-6))
        self.assertNotIn("retention", no)
        opt = looks.apply(self.options, "print")
        old = {
            k: v for k, v in opt.items() if k not in {*looks.NEW, "stock", "retention"}
        }
        restored = pipeline.restore_recipe(old)
        np.testing.assert_array_equal(
            self.dev.stage(restored, "dye"), self.dev.stage(opt, "dye")
        )
        with self.assertRaises(ValueError):
            pipeline.restore_recipe(dict(old, stock=3))
