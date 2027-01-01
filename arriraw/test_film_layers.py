"""Controls for the 500T / 2383 paired sensor experiment."""

import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

import numpy as np
import OpenEXR
from PIL import Image

from . import develop
from . import film_layers as film
from . import pipeline as pipe


class PairContract(unittest.TestCase):
    def setUp(self):
        self.info = {"cfa": "RGGB", "black_al": 256, "max_al": 5119, "frame": 0}
        self.options = pipe.defaults(self.info, "spektrafilm")
        codes = np.random.default_rng(42).integers(
            120, 2601, (128, 160), dtype=np.uint16
        )
        self.engine = pipe.Developer(codes, self.info)

    def test_decoding_is_shared_and_unfitted(self):
        for method in ("tile", "bilinear", "edge"):
            opts = dict(self.options, method=method, ev=1, ei=1600)
            stages = dict(self.engine.taps(opts))
            self.assertEqual(list(stages)[-1], "expose")
            np.testing.assert_array_equal(stages["normalize"] * 4, stages["expose"])
            for key in ("balance", "normalize", "black", "response", "matrix"):
                bypass = list(set(opts["bypass"]) ^ {key})
                with self.assertRaises(ValueError):
                    pipe.validate(dict(opts, bypass=bypass))

    def test_external_records_never_use_the_alexa_comparison(self):
        info = {
            "coding": "rgb",
            "format": "EXR",
            "black_counts": [0] * 4,
            "white_counts": 1,
            "wb_gains": [1] * 3,
        }
        dev = pipe.Developer(np.ones((8, 8, 3), dtype="f"), info)
        config = develop.config(dev, {})
        self.assertFalse(config["hasSpektrafilm"])
        self.assertNotIn("spektrafilm", config["presets"])
        with self.assertRaises(ValueError):
            develop.paired_preview(dev, self.options, "sf_input", "fit")

    def test_negative_mask_is_taken_before_the_exposure_floor(self):
        rgb = np.array([[[0.4, 0.6, 0.04], [-0.01, 0.4, 0.3]]], dtype="f")
        for route in film.COMPARISONS:
            stage = film.render(rgb, route, "sf_input")["sf_input"]
            expected = rgb if route == "round" else rgb @ pipe.FIT.T
            np.testing.assert_allclose(stage, expected, atol=1e-7)
            mask = film.render(rgb, route, "sf_mask")["sf_mask"]
            np.testing.assert_array_equal(mask, expected < 0)
        self.assertLess((rgb @ pipe.FIT.T)[0, 0, 2], 0)
        with self.assertRaises(ValueError):
            film.render(rgb, "unknown")
        with self.assertRaises(ValueError):
            film.render(rgb, "fit", "dye")

    @unittest.skipUnless(film.available(), film.INSTALL)
    def test_real_model_agrees_with_ordinary_spektrafilm_on_the_fit(self):
        from colour.models import eotf_inverse_BT1886
        from spektrafilm.runtime.api import digest_params, init_params
        from spektrafilm.runtime.pipeline import SimulationPipeline

        params = init_params("kodak_vision3_500t", "kodak_2383")
        params.debug.lut_mode = True
        params.io.input_color_space = "ARRI Wide Gamut 4"
        params.io.output_color_space = "ITU-R BT.709"
        params.io.input_cctf_decoding = params.io.output_cctf_encoding = False
        reference = SimulationPipeline(digest_params(params))
        rgb = self.engine.stage(self.options, "expose")
        awg4 = rgb @ pipe.FIT.astype("f").T
        expected = eotf_inverse_BT1886(reference.process(awg4))
        actual = film.render(rgb, "fit", "all")
        np.testing.assert_allclose(actual["spektrafilm"], expected, atol=2e-6)
        for key, tap in (("sf_negative", "cmy_film"), ("sf_print", "cmy_print")):
            np.testing.assert_allclose(
                actual[key], reference.process(awg4, collect=tap), atol=2e-6
            )

    @unittest.skipUnless(film.available(), film.INSTALL)
    def test_channel_injection_and_round_trip(self):
        stops = 0.18 * 2.0 ** np.arange(-8, 9)
        ramp = np.repeat(stops[None, :, None], 3, axis=2)
        sweep = np.stack([stops, 0.02 * stops, -0.01 * stops], axis=-1)[None]
        rgb = np.concatenate((ramp, sweep)).astype("f")
        native = film.render(rgb, "native", "all")
        layers = native["sf_layers"]
        self.assertTrue(np.all(layers[1, :, 2] == 0))
        np.testing.assert_allclose(layers[0, 1:], 2 * layers[0, :-1], atol=1e-6)
        np.testing.assert_array_equal(layers[0, :, 0], layers[1, :, 0])
        runtime, _ = film.model()
        grey = runtime.process(np.full((1, 1, 3), 0.18), collect="log_e_film")
        np.testing.assert_allclose(layers[0, 8], (10**grey).ravel(), atol=1e-6)
        expected = runtime.process(
            np.log10(layers.astype(float) + 1e-10), inject="log_e_film"
        )
        np.testing.assert_allclose(
            native["spektrafilm"], expected ** (1 / 2.4), atol=2e-6
        )
        back = film.render(rgb, "round")["spektrafilm"]
        np.testing.assert_allclose(native["spektrafilm"], back, atol=2e-6)
        matrix = film.render(rgb, "matrix")["spektrafilm"]
        self.assertGreater(np.max(np.abs(matrix - native["spektrafilm"])), 0.01)

    @unittest.skipUnless(film.available(), film.INSTALL)
    def test_pair_preview_and_export_replay(self):
        opts = self.options
        frame = self.engine.stage(opts, "expose")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "pair"
            files = self.engine.export(folder, opts, "all", comparison="fit")
            self.assertEqual(len(files), 2 * len(film.STAGES))
            recipe = json.loads((folder / "recipe.json").read_text())
            self.assertEqual(recipe["comparison"], "fit")
            self.assertEqual(pipe.restore_recipe(recipe["settings"]), opts)
            for name in ("sf_input", "sf_layers", "spektrafilm"):
                preview = develop.paired_preview(self.engine, opts, name, "fit")
                outputs = []
                for path, key in (("native", "native"), ("fit", "other")):
                    exr = OpenEXR.File(str(folder / f"{path}_{name}.exr"))
                    output = exr.channels()["RGB"].pixels
                    expected = film.render(frame, path, name)[name]
                    np.testing.assert_array_equal(output, expected)
                    outputs.append(output)
                    image = np.array(
                        Image.open(BytesIO(base64.b64decode(preview[key])))
                    )
                    codes = np.rint(255 * np.clip(film.monitor(output, name), 0, 1))
                    np.testing.assert_array_equal(image, codes)
                delta = np.abs(outputs[0] - outputs[1])
                self.assertAlmostEqual(preview["mae"], delta.mean(dtype=float))
                self.assertAlmostEqual(preview["peak"], delta.max())
            with self.assertRaises(FileExistsError):
                self.engine.export(folder, opts, "spektrafilm")
            detail = develop.paired_preview(
                self.engine, opts, "spektrafilm", "round", [0.5, 0.5]
            )
            self.assertLess(detail["peak"], 2e-6)
