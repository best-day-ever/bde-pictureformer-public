"""Exercise the actual macOS backend against the independent CPU reader and float pipeline."""

import json
import sys
import unittest
from io import BytesIO
from unittest.mock import patch

import numpy as np
from PIL import Image

from . import develop, hde, metal, pipeline, playback, test_hde


def sensor(cfa="RGGB", width=80, height=48):
    rng = np.random.default_rng(42)
    codes = rng.integers(120, 3200, (height, width), dtype=np.uint16)
    info = {"frame": 11, "coding": "packed13", "cfa": cfa, "black_al": 256}
    return pipeline.Developer(codes, info), pipeline.defaults(info)


class Fallback(unittest.TestCase):
    def test_unavailable_device_retains_cpu_image(self):
        e, o = sensor()
        req = {"stage": "picture", "options": o}
        with patch.object(metal, "backend", return_value=(None, "CPU")):
            cpu = develop._render(e, "view", req)
            self.assertEqual(cpu, develop._render(e, "view", {**req, "metal": True}))
        self.assertTrue(cpu[0].startswith(b"\x89PNG"))

    def test_no_acceleration_for_calibration_maps_or_unrelated_sources(self):
        e, _ = sensor()
        e.dark = np.zeros_like(e.codes)
        self.assertFalse(metal.supported(e))
        e.dark = None
        e.info["coding"] = "cine_p10"
        self.assertFalse(metal.supported(e))


@unittest.skipUnless(sys.platform == "darwin", "requires macOS")
class MetalPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not metal.backend()[0]:
            raise unittest.SkipTest("requires a Metal device and native compiler")

    @classmethod
    def tearDownClass(cls):
        metal.release()

    def test_dials_return_signed_rgb_before_balance_and_exposure(self):
        e, o = sensor()
        rgb = e.stage(o, "reconstruct", preview=True)
        o.update(ev=3.0, wb=[1.0, 2.0, 0.6])
        req = {"stage": "picture", "options": o, "metal": True, "dials": True}
        data, headers = develop._render(e, "view", req)
        w, h = json.loads(headers["X-RGB"])
        self.assertEqual((h, w, 3), rgb.shape)
        np.testing.assert_allclose(
            np.frombuffer(data, "<f4").reshape(h, w, 3), rgb, atol=0.01, rtol=3e-5
        )
        self.assertNotEqual(
            develop._preview_key("view", req),
            develop._preview_key("view", dict(req, dials=False)),
        )
        req["dials"] = False
        self.assertTrue(develop._render(e, "view", req)[0].startswith(b"BM"))

    def compare(self, e, o, name, tolerance=4e-5):
        expected = e.stage(o, name, preview=True)
        actual, rgba, _ = metal.render(e, o, name)
        np.testing.assert_allclose(actual, expected, rtol=3e-5, atol=tolerance)
        pixels = np.asarray(Image.open(BytesIO(metal.bitmap(rgba))))
        reference = np.asarray(Image.open(BytesIO(develop.preview(e, o, name)[0])))
        if reference.ndim == 2:
            reference = np.repeat(reference[..., None], 3, axis=-1)
        self.assertLessEqual(np.abs(pixels.astype(int) - reference).max(), 1)

    def test_cfa_edges_reduction_and_normalized_camera_controls(self):
        for cfa in ("RGGB", "GBRG", "BGGR", "GRBG"):
            e, o = sensor(cfa, width=2012, height=18)
            o.update(
                black=[243, 257, 280, 211],
                gain=[0.8, 1, 1.1, 1.4],
                kelvin=5920,
                tint=1.1,
                ev=-1.25,
                ei=1250,
                bypass=["scatter", "local"],
                matrix=pipeline.FIT.ravel().tolist(),
                undo=1,
            )
            for method in ("tile", "bilinear", "edge"):
                o["method"] = method
                with self.subTest(cfa=cfa, method=method):
                    self.compare(e, o, "reconstruct")
                    self.compare(e, o, "picture")
        for stage in (
            "balance",
            "normalize",
            "response",
            "matrix",
            "inverse",
            "expose",
            "integrate",
            "foot",
            "local",
        ):
            with self.subTest(stage=stage):
                self.compare(e, o, stage)
        o["output"] = "log"
        self.compare(e, o, "log")

    def test_reuse_depends_only_on_upstream_settings(self):
        e, o = sensor()
        self.assertFalse(metal.render(e, o, "picture")[2])
        for setting, value in (("ev", 2), ("mix", 0.31), ("kelvin", 3000)):
            o[setting] = value
            self.assertTrue(metal.render(e, o, "picture")[2])
        o["black"][2] += 1
        self.assertFalse(metal.render(e, o, "picture")[2])
        o["bypass"].append("calibration")
        o["gain"][0] = 2
        self.assertTrue(metal.render(e, o, "picture")[2])
        self.assertIsNone(metal.render(e, o, "ocio"))
        self.assertIsNone(metal.render(e, o, "negative"))
        self.assertIsNone(metal.render(e, o, "codes"))

    def test_spilled_reconstruction_supports_grade_and_reloads_for_sensor_edits(self):
        reads = []

        def load(i):
            reads.append(i)
            engine, _ = sensor(width=2000, height=350)
            engine.info.update(frame=i, frames=4)
            return engine

        initial = load(0)
        cache = playback.Cache(initial, load, mb=16)
        o = pipeline.defaults(initial.info)
        req = {"stage": "picture", "metal": True, "options": o}

        def render(item):
            return develop._render(item, "view", req)

        for i in [0, 1]:
            cache.preview(i, "first", render, reuse=render)
        key = metal.reconstruction_key(o, "picture")
        self.assertEqual(cache.reconstructed(key), [0])
        self.assertEqual(cache.reconstructed(()), [])
        self.assertEqual(cache.resident(), [1])
        o["ev"] = 1
        data, headers, _ = cache.preview(0, "ev", render, reuse=render)
        self.assertEqual(headers["X-Reconstruction"], "hit")
        self.assertEqual(reads, [0, 1])
        self.assertEqual(data, render(initial)[0])
        o["gain"][0] = 1.5
        data, headers, _ = cache.preview(0, "gain", render, reuse=render)
        self.assertEqual(headers["X-Reconstruction"], "miss")
        self.assertEqual(reads, [0, 1, 0])
        self.assertEqual(data, render(initial)[0])
        self.assertLessEqual(
            cache.stats()["frame_bytes"], cache.stats()["frame_budget"]
        )
        cache.preview(1, "gain", render, reuse=render)
        self.assertEqual(reads, [0, 1, 0, 1])
        self.assertEqual(
            cache.reconstructed(metal.reconstruction_key(o, "picture")), [0]
        )
        # A previous bitmap survives even though the available reconstruction
        # now contains the other gain. Warming must restore compatible records.
        self.assertEqual(cache.reconstructed(key), [])
        o["gain"][0] = 1
        self.assertTrue(cache.preview(0, "ev", render, reuse=render)[2])
        self.assertFalse(cache.preview(0, "ev", render, reuse=render, warm=key)[2])
        self.assertEqual(reads, [0, 1, 0, 1, 0])
        self.assertEqual(cache.stats()["previews"], 5)
        cache.clear()
        self.assertEqual(cache.stats()["rgb_bytes"], 0)

    def test_formation_spatial_grain_and_film_print(self):
        e, o = sensor()
        o.update(
            bypass=["response", "matrix"],
            stock=4,
            retention=0.17,
            grain=0.1,
            printer=[0.7, -0.3, 1.2],
            print_ev=-0.25,
            output="dye",
            radius=61,
            spread=26,
        )
        for stage in (
            "below_zero",
            "scatter",
            "local",
            "grain",
            "negative",
            "transmission",
            "print_light",
            "print_density",
            "retention",
            "paper",
            "dye",
        ):
            with self.subTest(stage=stage):
                self.compare(e, o, stage)
        for stock in range(5):
            o["stock"] = stock
            self.compare(e, o, "dye")
        o["bypass"] += [
            "scatter",
            "local",
            "dyes",
            "printer",
            "foot",
            "grain",
            "integrate",
        ]
        self.compare(e, o, "dye")
        for output in ("picture", "ratio", "silver"):
            o.update(output=output, shadows=0.3, lights=-0.2)
            self.compare(e, o, output)
        self.compare(e, o, "filtered")

    def test_hde_native_rows_validate_before_returning(self):
        with (
            metal.accelerated(),
            patch.object(hde, "_decode_rows", side_effect=AssertionError),
        ):
            for name in (
                "test_both_interleaves_place_planes_in_raster_order",
                "test_reordered_and_wide_differentials_with_absolute_resets",
                "test_rows_reset_predictor_and_padding_is_ignored",
                "test_12_bit_groups_reset_predictor_for_both_interleaves",
            ):
                test_hde.TestHde(name).debug()
        with metal.accelerated():
            for groups in (
                b"\xff",
                b"\x08\x00\x00",
                b"\x00",
                b"\x03" + test_hde._packed(1, [1] * 16),
            ):
                with self.assertRaises(ValueError):
                    hde.decode(test_hde._same_row(32, groups), 32, 2, "RGGB")
