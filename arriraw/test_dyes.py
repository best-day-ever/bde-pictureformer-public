"""Checks of the synthetic dye stages without RAW media or display assets."""

import unittest
from unittest.mock import patch

import numpy as np

from . import dyes


def trace(rgb, **changes):
    return dict(dyes.taps(rgb, dict(dyes.DEFAULTS, **changes)))


def neutral(levels):
    return np.repeat(np.array(levels, dtype="f")[None, :, None], 3, axis=-1)


class DyeChecks(unittest.TestCase):
    def test_neutral_exposure_sweep(self):
        rgb = neutral(np.r_[0, 0.18 * np.exp2(np.linspace(-12, 12, 97))])
        result = trace(rgb)
        brighter_stages = ("negative", "paper", "dye")
        darker_stages = ("transmission", "print_light", "print_density")
        self.assertEqual(
            list(result),
            [
                "negative",
                "transmission",
                "print_light",
                "print_density",
                "paper",
                "dye",
            ],
        )
        for stage, a in result.items():
            with self.subTest(stage=stage):
                self.assertEqual(a.shape, rgb.shape)
                self.assertEqual(a.dtype, np.float32)
                np.testing.assert_allclose(
                    a, np.repeat(a[..., :1], 3, axis=-1), atol=1e-6
                )
        for stage in brighter_stages:
            self.assertGreaterEqual(np.diff(result[stage][0, :, 0]).min(), -1e-6)
        for stage in darker_stages:
            self.assertLessEqual(np.diff(result[stage][0, :, 0]).max(), 1e-6)
        self.assertAlmostEqual(float(result["dye"][0, 49, 0]), 0.41, delta=0.01)
        self.assertLess(float(result["dye"][0, 0, 0]), 0.1)
        self.assertGreater(float(result["dye"][0, 73, 0]), 0.9)
        self.assertLess(result["dye"][0, 73, 0], result["dye"][0, -1, 0])

    def test_signed_inputs_and_chunks(self):
        rng = np.random.default_rng(42)
        rgb = rng.uniform(-0.2, 1, (17, 15, 3)).astype("f")[::2, ::2]
        rgb[0, 0] = [-np.finfo(np.float32).max, 0, np.finfo(np.float32).max]
        original = rgb.copy()
        single = trace(rgb)
        with patch.object(dyes, "BAND_PIXELS", 19):
            split = trace(rgb)
        clamped = trace(np.maximum(rgb, 0))
        for stage, a in split.items():
            self.assertTrue(np.isfinite(a).all(), stage)
            np.testing.assert_allclose(a, single[stage], atol=1e-6)
            np.testing.assert_array_equal(single[stage], clamped[stage])
        np.testing.assert_array_equal(rgb, original)
        self.assertTrue(np.all(split["negative"][0, 0, :2] > 0))
        np.testing.assert_array_equal(trace(rgb, coupling=0)["negative"][0, 0, :2], 0)

    def test_negative_and_paper_are_spectral_transmissions(self):
        rgb = np.array([[[0.83, 0.23, 0.06], [0.18, 0.18, 0.18]]], dtype="f")
        result = trace(rgb)
        absorption = dyes.absorption_curves(dyes.DEFAULTS)
        stages = [("negative", "transmission"), ("print_density", "paper")]
        for density, light in stages:
            expected = 10.0 ** (-result[density] @ absorption.T) @ dyes.RGB_BANDS
            np.testing.assert_allclose(result[light], expected, atol=1e-6)

    def test_colour_separation_and_coupling(self):
        rgb = (0.03 + np.eye(3, dtype="f") * 0.9)[None, ...]
        result = trace(rgb)
        np.testing.assert_array_equal(
            result["transmission"][0].argmin(axis=1), np.arange(3)
        )
        np.testing.assert_array_equal(result["dye"][0].argmax(axis=1), np.arange(3))
        ordered = np.sort(result["dye"][0], axis=1)
        self.assertTrue(np.all(ordered[:, 2] - ordered[:, 1] > 0.2), result["dye"])

        separate = trace(rgb, coupling=0)["negative"]
        coupled = trace(rgb, coupling=0.5)["negative"]
        np.testing.assert_allclose(
            coupled.mean(axis=-1), separate.mean(axis=-1), atol=1e-6
        )
        self.assertTrue(np.all(np.ptp(coupled, axis=-1) < np.ptp(separate, axis=-1)))

        stronger_cyan = trace(rgb, dye_gain=[1.5, 1.0, 1.0])
        np.testing.assert_allclose(
            stronger_cyan["negative"][..., 0], result["negative"][..., 0] * 1.5
        )
        np.testing.assert_array_equal(
            stronger_cyan["negative"][..., 1:], result["negative"][..., 1:]
        )
        self.assertTrue(
            np.all(
                stronger_cyan["transmission"][..., 0] < result["transmission"][..., 0]
            )
        )

    def test_printer_exposure_flash_and_display_levels(self):
        rgb = neutral([0.06, 0.18, 0.72])
        result = trace(rgb)
        red_light = trace(rgb, printer=[1, 0, 0])
        brighter = trace(rgb, print_ev=1)
        flashed = trace(rgb, flash=0.031)
        for alternative in (red_light, brighter, flashed):
            np.testing.assert_array_equal(
                alternative["transmission"], result["transmission"]
            )
        np.testing.assert_allclose(
            red_light["print_light"][..., 0], 2 * result["transmission"][..., 0] + 0.001
        )
        np.testing.assert_array_equal(
            red_light["print_light"][..., 1:], result["print_light"][..., 1:]
        )
        self.assertTrue(
            np.all(red_light["print_density"][..., 0] > result["print_density"][..., 0])
        )
        self.assertTrue(np.all(red_light["dye"][..., 0] < red_light["dye"][..., 1]))
        np.testing.assert_allclose(
            brighter["print_light"], 2 * result["transmission"] + 0.001
        )
        np.testing.assert_allclose(flashed["print_light"], result["print_light"] + 0.03)
        self.assertTrue(np.all(brighter["dye"] < result["dye"]))
        self.assertTrue(np.all(flashed["dye"] < result["dye"]))

        levels = trace(rgb, paper_black=0.05, paper_white=0.8)
        np.testing.assert_array_equal(levels["paper"], result["paper"])
        linear = levels["dye"] ** 2.4
        self.assertTrue(np.all((linear >= 0.05) & (linear <= 0.8)))

    def test_range_extremes_remain_finite(self):
        rgb = np.array([[[0, -0.5, 2], [0.00001, 0.18, 1000]]], dtype="f")
        self.assertEqual(set(dyes.RANGES), set(dyes.DEFAULTS))
        variants = [{"dye_peak": [680] * 3, "dye_width": [10] * 3}]
        for key, (lo, hi, _, *size) in dyes.RANGES.items():
            for value in (lo, hi):
                variants.append({key: [value] * size[0] if size else value})
        for variant in variants:
            with self.subTest(variant=variant):
                options = dict(dyes.DEFAULTS, **variant)
                curves = dyes.absorption_curves(options)
                self.assertTrue(np.all(curves > 0))
                np.testing.assert_allclose(curves.sum(axis=1), 1, atol=1e-6)
                result = trace(rgb, **variant)
                for stage, a in result.items():
                    self.assertTrue(np.isfinite(a).all(), stage)
                    self.assertTrue(np.all(a >= 0), stage)
                for stage in ("transmission", "paper", "dye"):
                    self.assertTrue(np.all(result[stage] <= 1), stage)
