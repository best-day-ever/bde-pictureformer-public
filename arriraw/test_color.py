"""Signed pixel, camera transform, replay and display-view contracts."""

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import OpenEXR
import PyOpenColorIO as ocio

from . import color, develop, inputs, jobs, pipeline, rawtoaces, sources
from .options import Options, Recipe
from .test_packed import pack_lsb
from .test_sensor import _frame_file


class Color(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "input.exr"
        self.output = self.root / "output"
        self.rgb = np.random.default_rng(42).uniform(-0.2, 3, (32, 64, 3)).astype("f")
        pipeline.float_exr(self.path, self.rgb, "fixture")
        self.cfg = ocio.Config.CreateFromBuiltinConfig(color.STUDIO)

    def convert(self, **kwargs):
        return jobs.convert(
            [self.path], self.output, options=Options(ocio_config="studio", **kwargs)
        )

    def test_signed_float_role_exposure_and_replay(self):
        self.convert(
            input_space="aces_interchange",
            output_space="scene_linear",
            settings={"ev": 1},
        )
        frame = self.output / "ocio.0000000.exr"
        out = inputs.read_rgb(frame)
        expected = self.rgb * 2
        self.cfg.getProcessor("ACES2065-1", "ACEScg").getDefaultCPUProcessor().applyRGB(
            expected
        )
        np.testing.assert_array_equal(out, expected)
        self.assertLess(out.min(), 0)
        self.assertGreater(out.max(), 1)
        with OpenEXR.File(str(frame), header_only=True) as image:
            h = image.header()
            self.assertEqual(h["ocio:ColorSpace"], "ACEScg")
            np.testing.assert_allclose(h["chromaticities"], color.PRIMARIES["ACEScg"])
            self.assertNotIn("acesImageContainerFlag", h)
        recipe = self.output / "recipe.0000000.json"
        replay = self.root / "replay"
        jobs.convert([self.path], replay, options=Options(recipe=str(recipe)))
        np.testing.assert_array_equal(inputs.read_rgb(replay / frame.name), out)
        jobs.convert(
            [frame],
            self.root / "inverse",
            options=Options(ocio_config="studio", output_space="ACES2065-1"),
        )
        np.testing.assert_allclose(
            inputs.read_rgb(self.root / "inverse" / frame.name), self.rgb * 2, atol=2e-6
        )
        saved = json.loads(recipe.read_text())
        for field in ("processor", "revision", "config"):
            bad = {**saved, "ocio": {**saved["ocio"], field: "/ignored/other.ocio"}}
            recipe.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                jobs.convert(
                    [self.path], self.root / "bad", options=Options(recipe=str(recipe))
                )
            self.assertFalse((self.root / "bad").exists())

    def test_replay_preserves_inspection_stage_and_refuses_legacy_launcher(self):
        self.convert(input_space="ACEScct", output_space="ACEScg", stage="expose")
        saved = str(self.output / "recipe.0000000.json")
        destination = self.root / "legacy"
        with (
            patch.object(
                sys,
                "argv",
                [
                    "develop",
                    str(self.path),
                    "--recipe",
                    saved,
                    "--export",
                    str(destination),
                ],
            ),
            patch.object(sys, "stderr", io.StringIO()),
            self.assertRaises(SystemExit) as exc,
        ):
            develop.main()
        self.assertEqual(exc.exception.code, 2)
        self.assertFalse(destination.exists())
        jobs.convert([self.path], destination, options=Options(recipe=saved))
        np.testing.assert_array_equal(
            inputs.read_rgb(destination / "expose.0000000.exr"),
            inputs.read_rgb(self.output / "expose.0000000.exr"),
        )

    def test_log_input_decodes_before_stops(self):
        self.convert(input_space="ACEScct", output_space="ACEScg", settings={"ev": -2})
        want = self.rgb.copy()
        self.cfg.getProcessor("ACEScct", "ACEScg").getDefaultCPUProcessor().applyRGB(
            want
        )
        np.testing.assert_allclose(
            inputs.read_rgb(self.output / "ocio.0000000.exr"), want / 4, rtol=1e-6
        )

    def test_view_matches_direct_ocio_and_never_chains_a_look(self):
        display = self.cfg.getDefaultDisplay()
        view = self.cfg.getDefaultView(display)
        self.convert(input_space="ACEScg", view=view)
        frame = self.output / "ocio.0000000.exr"
        want = self.rgb.copy()
        self.cfg.getProcessor(
            "ACEScg", display, view, ocio.TRANSFORM_DIR_FORWARD
        ).getDefaultCPUProcessor().applyRGB(want)
        np.testing.assert_allclose(inputs.read_rgb(frame), want, atol=1e-6)
        with OpenEXR.File(str(frame), header_only=True) as image:
            self.assertEqual(image.header()["pictureformer:view"], view)
            self.assertNotIn("ocio:ColorSpace", image.header())

    def test_preview_select_and_crop_leave_input_untouched(self):
        engine, settings, _ = Recipe(
            Options(
                ocio_config="studio", input_space="ACEScg", output_space="ACES2065-1"
            )
        ).prepare(sources.Source(self.path), 0)
        for center in (None, [0.2, 0.7]):
            self.assertTrue(develop.preview(engine, settings, "ocio", center)[0])
        engine.ocio = engine.ocio.select(dest="ACEScct")
        self.assertEqual(engine.ocio.header()["ocio:ColorSpace"], "ACEScct")
        np.testing.assert_array_equal(engine.stage(settings, "expose"), self.rgb)

    def test_ambiguous_routes_are_rejected(self):
        for opts in (
            {"output_space": "ACEScg"},
            {"input_space": "Raw", "output_space": "ACEScg"},
            {"input_space": "ACEScg", "output_space": "unknown"},
            {"input_space": "ACEScg", "output_space": "ACES2065-1", "look": "500t"},
            {"input_space": "ACEScg", "output_space": "ACEScg", "view": "Raw"},
            {"input_space": "ACEScg", "display": "unknown", "view": "unknown"},
            {
                "input_space": "ACEScg",
                "output_space": "ACEScg",
                "exr_transfer": "invalid",
            },
            {"input_space": "ACEScg", "output_space": "ACEScg", "rta_headroom": 1},
        ):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.convert(**opts)
            self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(ValueError, "display view"):
            jobs.convert(
                [self.path],
                self.output,
                fmt="ffv1",
                options=Options(
                    ocio_config="studio", input_space="ACEScg", output_space="ACEScg"
                ),
            )

    def test_calibration_replay_preserves_both_files(self):
        self.path = self.root / "source.mxf"
        data, _ = _frame_file([pack_lsb(np.arange(32, dtype=np.uint16) + 1024)])
        self.path.write_bytes(data)
        self.convert(output_space="ACEScg", mode="arri", stage="calibration")
        receipt = self.output / "recipe.0000000.json"
        replay = self.root / "again"
        jobs.convert([self.path], replay, options=Options(recipe=str(receipt)))
        self.assertEqual(
            {p.name for p in replay.glob("*.exr")},
            {"calibration.0000000.exr", "planes.0000000.exr"},
        )
        for frame in replay.glob("*.exr"):
            self.assertEqual(
                frame.read_bytes(), (self.output / frame.name).read_bytes()
            )

    def test_fit_requires_active_matrix(self):
        self.path = self.root / "camera.mxf"
        self.path.write_bytes(
            _frame_file([pack_lsb(np.arange(32, dtype=np.uint16) + 1024)])[0]
        )
        with self.assertRaisesRegex(ValueError, "primaries"):
            self.convert(output_space="ACEScg")
        with self.assertRaisesRegex(ValueError, "active"):
            self.convert(output_space="ACEScg", mode="arri", bypass=["matrix"])
        engine, settings, _ = Recipe(
            Options(ocio_config="studio", mode="arri", output_space="ACEScg")
        ).prepare(sources.Source(self.path), 0)
        settings["bypass"].append("matrix")
        with self.assertRaisesRegex(ValueError, "active"):
            engine.export(self.output, settings)
        self.assertFalse(self.output.exists())
        self.convert(output_space="ACEScg", mode="arri")
        r = json.loads((self.output / "recipe.0000000.json").read_text())
        self.assertEqual(r["ocio"]["input_space"], "Linear ARRI Wide Gamut 4")
        self.assertEqual(r["ocio"]["origin"], "ALEXA 35 fit")

    def test_official_cli_contract_and_batch(self):
        self.path = self.root / "camera"
        self.path.mkdir()
        for i in [3, 4]:
            (self.path / f"photo{i}.CR3").touch()
        directories = set()

        def run(argv, env):
            if argv[1] == "--version":
                return "2.3.0"
            self.assertEqual(argv[argv.index("--mat-method") + 1], "auto")
            self.assertEqual(argv[argv.index("--headroom") + 1], "3.0")
            self.assertEqual(argv[argv.index("--crop-mode") + 1], "hard")
            folder = Path(argv[argv.index("--output-dir") + 1])
            directories.add(folder)
            self.assertEqual(Path(argv[-1]).parent.resolve(), self.path.resolve())
            h = {
                "acesImageContainerFlag": 1,
                "chromaticities": rawtoaces.AP0,
                "rta:AppliedScale": 3.0,
                "rta:AppliedColourTransformMatrix": np.eye(4, dtype="f"),
            }
            OpenEXR.File(h, {"RGB": self.rgb.astype("f2")}).write(
                str(folder / "output.exr")
            )
            return "Info: Falling back to metadata matrix method"

        with (
            patch.object(rawtoaces, "executable", return_value="rawtoaces"),
            patch.object(rawtoaces, "_run", side_effect=run),
        ):
            jobs.convert(
                [self.path],
                self.output,
                frames="all",
                jobs=2,
                options=Options(
                    ocio_config="studio", output_space="ACES2065-1", rta_headroom=3.0
                ),
            )
            recipe = self.output / "recipe.0000001.json"
            meta = json.loads(recipe.read_text())["metadata"]
            self.assertEqual(meta["sequence_number"], 4)
            self.assertEqual(meta["rawtoaces"]["method"], "metadata")
            self.assertEqual(meta["rawtoaces"]["diagnostics"]["AppliedScale"], 3.0)
            jobs.convert(
                [self.path], self.root / "replay", options=Options(recipe=str(recipe))
            )
            np.testing.assert_array_equal(
                inputs.read_rgb(self.root / "replay/ocio.0000001.exr"),
                self.rgb.astype("f2"),
            )
        self.assertEqual(len(directories), 3)
        self.assertFalse(any(f.exists() for f in directories))

    def test_no_guessing_or_fallback_on_converter_error(self):
        self.path = self.root / "unavailable.nef"
        self.path.touch()
        with (
            patch.object(rawtoaces, "executable", return_value=None),
            self.assertRaisesRegex(RuntimeError, "RAWtoACES"),
        ):
            self.convert(output_space="ACEScg")

        def fake(argv, env):
            if argv[1] == "--version":
                return "2.3.0"
            folder = Path(argv[argv.index("--output-dir") + 1])
            shutil.copyfile(self.root / "input.exr", folder / "arbitrary.exr")
            return ""

        with (
            patch.object(rawtoaces, "executable", return_value="rawtoaces"),
            patch.object(rawtoaces, "_run", side_effect=fake),
            self.assertRaisesRegex(ValueError, "ACES2065-1"),
        ):
            self.convert(output_space="ACEScg")
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(rawtoaces.executable(), "requires RAWtoACES 2.3+")
    def test_against_standalone_rawtoaces_and_ocio(self):
        from . import dng_write

        self.path = self.root / "synthetic.dng"
        counts = np.arange(128 * 256, dtype=np.uint16).reshape(128, 256)
        self.path.write_bytes(dng_write.encode(counts, wb=(2.0, 1.0, 1.5)))
        self.convert(output_space="ACEScg", rta_matrix="metadata")
        subprocess.run(
            [
                rawtoaces.executable(),
                "--crop-mode",
                "hard",
                "--mat-method",
                "metadata",
                "--wb-method",
                "metadata",
                "--output-dir",
                str(self.root),
                str(self.path),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        reference = inputs.read_rgb(self.root / "synthetic_aces.exr")
        self.cfg.getProcessor("ACES2065-1", "ACEScg").getDefaultCPUProcessor().applyRGB(
            reference
        )
        np.testing.assert_array_equal(
            inputs.read_rgb(self.output / "ocio.0000000.exr"), reference
        )

    def test_input_parameters_are_data_only(self):
        for invalid in (
            {"illuminant": "../../file"},
            {"illuminant": "D55", "wb": [1] * 4},
            {"headroom": float("nan")},
            {"highlight": 10},
            {"matrix": "custom", "custom_matrix": [0] * 8},
            {"custom_matrix": [1] * 9},
            {"wb": [1, 0, 1, 1]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                rawtoaces.Settings(**invalid).arguments()
