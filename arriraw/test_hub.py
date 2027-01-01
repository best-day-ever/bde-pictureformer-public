"""End-to-end, local camera and development tests on synthetic signals."""

import io
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np
import OpenEXR

from . import hub, inputs, jobs, movie, sources
from . import pipeline as pipe
from .options import Options
from .test_cine import _cine
from .test_legacy import mini
from .test_packed import pack_lsb
from .test_sensor import _frame_file, _klv


class Hub(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "sequence"
        self.folder.mkdir()
        self.output = self.root / "out"
        self.rgb = np.random.default_rng(42).uniform(-0.1, 2, (32, 64, 3)).astype("f")
        for i in range(3):
            pipe.float_exr(self.folder / f"test.{i + 10}.exr", self.rgb + i, "private")

    def command(self, *args, ok=True):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["pictureformer", *map(str, args)]),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            status = hub.main()
        self.assertEqual(status, 0 if ok else 1, err.getvalue())
        return json.loads(err.getvalue() or out.getvalue())

    def test_ui_replays_sequence_index_and_transfer(self):
        self.command(
            "convert",
            self.folder,
            "--frame",
            1,
            "--exr-transfer",
            "linear",
            "--set",
            "ev=1",
            "-o",
            self.output,
        )
        recipe = self.output / "recipe.0000001.json"
        with (
            patch("arriraw.develop.serve") as serve,
            patch.object(
                sys,
                "argv",
                ["pictureformer", "ui", str(self.folder), "--recipe", str(recipe)],
            ),
        ):
            self.assertEqual(hub.main(), 0)
        engine, initial, *_ = serve.call_args.args
        self.assertEqual(engine.info["exr_transfer"], "linear")
        self.assertEqual(engine.info["sequence_number"], 11)
        self.assertEqual(initial["options"]["ev"], 1)

    def test_ui_neutral_is_sampled_only_on_the_starting_frame(self):
        grey = np.full_like(self.rgb, 0.18)
        grey[..., 0] *= 0.5
        pipe.float_exr(self.folder / "test.10.exr", grey, "fixture")
        pipe.float_exr(self.folder / "test.11.exr", np.zeros_like(grey), "fixture")
        with (
            patch("arriraw.develop.serve") as serve,
            patch.object(
                sys,
                "argv",
                ["pictureformer", "ui", str(self.folder), "--neutral", "0.5", "0.5"],
            ),
        ):
            self.assertEqual(hub.main(), 0)
        settings = serve.call_args.args[1]["options"]
        self.assertAlmostEqual(settings["wb"][0], 2)
        black = serve.call_args.kwargs["load"](1)
        self.assertEqual(black.info["sequence_number"], 11)
        self.assertFalse(black.codes.any())
        self.assertAlmostEqual(settings["wb"][0], 2)

    def test_incompatible_still_recipe_is_rejected(self):
        old = {"format": "DNG", "coding": "rgb"}
        linear = {**old, "layout": "linear DNG"}
        mono = {**old, "layout": "monochrome"}
        inputs.check_recipe(old, linear)
        for saved, new in ((old, mono), (linear, mono), (mono, linear)):
            with self.assertRaisesRegex(ValueError, "layout"):
                inputs.check_recipe(saved, new)

    def test_keep_going_includes_expansion_failures(self):
        folder = self.root / "empty"
        folder.mkdir()
        result = self.command(
            "convert",
            folder,
            self.folder / "test.10.exr",
            "--batch",
            "--keep-going",
            "-o",
            self.output,
            ok=False,
        )
        self.assertEqual((result["failed"], result["frames"]), (1, 1))
        self.assertEqual(result["clips"][0]["source"], "empty")
        self.assertEqual(len(list(self.output.glob("*/*.exr"))), 1)

    def test_controls_and_overrides(self):
        result = self.command(
            "controls",
            self.folder,
            "--mode",
            "manual",
            "--look",
            "500t",
            "--timing",
            "Warm",
            "--enable",
            "matrix",
            "--bypass",
            "balance",
            "--set",
            "ev=1",
            "--set",
            "method=tile",
            "--set",
            "wb=[2,1,1.3]",
        )
        o = result["initial"]["options"]
        self.assertEqual(o["method"], "tile")
        self.assertEqual(o["output"], "dye")
        self.assertEqual(o["printer"], pipe.PRINTS["Warm"]["printer"])
        self.assertEqual(o["wb"], [2, 1, 1.3])
        self.assertNotIn("matrix", o["bypass"])
        self.assertIn("balance", o["bypass"])
        self.assertNotIn("codes", result["labels"])
        self.assertEqual(result["info"]["sequence_number"], 10)
        default = self.command("controls")
        self.assertIn("cr3", default["stills"])
        self.assertTrue(
            set(o) - {"method", "bypass", "output"} <= default["ranges"].keys()
        )

    def test_cli_batch_float_identity_and_replay(self):
        result = self.command(
            "convert",
            self.folder,
            "--frames",
            "0:3:2",
            "--set",
            "ev=1",
            "--stage",
            "expose",
            "--jobs",
            2,
            "-o",
            self.output,
        )
        self.assertEqual(result["frames"], 2)
        for i in (0, 2):
            a = inputs.read_rgb(self.output / f"expose.{i:07d}.exr")
            np.testing.assert_array_equal(a, (self.rgb + i) * 2)
        self.assertFalse((self.output / "expose.0000001.exr").exists())
        recipe = self.output / "recipe.0000002.json"
        replay = self.root / "second"
        self.command(
            "convert",
            self.folder,
            "--recipe",
            recipe,
            "--stage",
            "expose",
            "-o",
            replay,
        )
        np.testing.assert_array_equal(inputs.read_rgb(replay / "expose.0000002.exr"), a)
        (self.folder / "test.12.exr").rename(self.folder / "test.13.exr")
        self.command(
            "convert",
            self.folder,
            "--recipe",
            recipe,
            "--stage",
            "expose",
            "-o",
            self.root / "fail",
            ok=False,
        )
        self.assertFalse((self.root / "fail").exists())

    def test_parallel_independent_files_and_failure_boundaries(self):
        (self.folder / "test.11.exr").write_bytes(b"bad")
        with self.assertRaises(jobs.ERRORS):
            jobs.convert([self.folder], self.output, batch=True, jobs=2)
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.root.iterdir()), [self.folder])
        result = self.command(
            "convert",
            self.folder,
            "--batch",
            "--keep-going",
            "--jobs",
            "2",
            "-o",
            self.output,
            ok=False,
        )
        self.assertEqual((result["frames"], result["failed"]), (2, 1))
        self.assertIn("error", result["clips"][1])
        self.assertEqual(len(list(self.output.glob("*/*.exr"))), 2)
        old = (self.output / "manifest.json").read_bytes()
        with self.assertRaises(FileExistsError):
            jobs.convert([self.folder], self.output)
        self.assertEqual(old, (self.output / "manifest.json").read_bytes())

    def test_invalid_data_never_publishes(self):
        for spec in ("-1", "1:1", "1:4", ":2:0", "3", "xx", "4:2", "1.1"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                jobs.convert([self.folder], self.output, frames=spec)
        for overrides in (
            {"evil": 1},
            {"wb": [0, 1, 1]},
            {"ev": float("nan")},
            {"method": "magic"},
        ):
            with self.assertRaises(ValueError):
                jobs.convert(
                    [self.folder], self.output, options=Options(settings=overrides)
                )
        with self.assertRaisesRegex(ValueError, "display"):
            jobs.convert(
                [self.folder],
                self.output,
                fmt="prores",
                options=Options(stage="expose"),
            )
        (self.folder / "test.11.exr").unlink()
        with self.assertRaisesRegex(ValueError, "gap"):
            jobs.convert([self.folder], self.output, fmt="ffv1", frames="all")
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.root.iterdir()), [self.folder])

    def test_metadata_without_picture_decode(self):
        clip = self.root / "capture.cine"
        clip.write_bytes(_cine([(np.arange(8), b"")])[0])
        with (
            patch("arriraw.cine.unpack10", side_effect=AssertionError),
            patch("arriraw.inputs.read_rgb", side_effect=AssertionError),
        ):
            result = self.command("inspect", clip, self.folder, "--no-exif")
        c, x = result["clips"]
        self.assertEqual(c["metadata"][0]["capture_fps"], 1650)
        self.assertEqual((x["frames"], x["metadata"][0]["width"]), (3, 64))
        self.assertEqual(set(x["metadata"][0]["channels"]), set("RGB"))

    def test_indexed_mxf_captures_follow_the_picture(self):
        path = self.root / "source.mxf"
        x = np.arange(32, dtype=np.uint16) + 256
        data, _ = _frame_file([pack_lsb(x)])
        from . import mxf

        def capture(k):
            tag = _klv(
                bytes.fromhex("060e2b340101010e0e1701020e050000"), struct.pack(">H", k)
            )
            return _klv(
                bytes.fromhex("060e2b34010201010d01030117010f00"),
                _klv(bytes.fromhex("060e2b34020101010e1701020e000000"), tag),
            )

        path.write_bytes(
            data
            + capture(3200)
            + _klv(
                mxf.PICTURE + bytes.fromhex("011c00"), b"PRE" + pack_lsb(x + 10) + b"T"
            )
            + capture(5100)
        )
        src = sources.Source(path)
        with patch("arriraw.sensor.unpack13", side_effect=AssertionError):
            self.assertEqual([src.metadata(i)["kelvin"] for i in (1, 0)], [5100, 3200])
        jobs.convert(
            [path],
            self.output,
            frames="all",
            jobs=2,
            options=Options(stage="calibration"),
        )
        for i in range(2):
            with OpenEXR.File(str(self.output / f"calibration.{i:07d}.exr")) as image:
                np.testing.assert_array_equal(
                    image.channels()["Y"].pixels,
                    (x.astype(float) + 10 * i - 1026).reshape(4, 8),
                )
            self.assertTrue((self.output / f"planes.{i:07d}.exr").is_file())
        path.write_bytes(mini(x[:16], x[16:]))
        actual, info = sources.Source(path).read(path, 1)
        np.testing.assert_array_equal(actual.ravel(), x[16:])
        self.assertEqual(info["frame"], 1)

    def test_parallel_bands_match_reference_and_keep_input(self):
        rgb = np.tile(self.rgb, (17, 14, 1))
        mix = np.full(rgb.shape[:2], 0.2, dtype="f")
        copy = rgb.copy()
        o = {"contrast": 1.1, "flight": 0.2}
        for name in ("Integrate", "Foot", "Finish"):
            a = np.maximum(rgb, 0) if name == "Finish" else rgb
            expected = pipe.PF[name](a, pf_cross=mix, pf_slope=1.1, pf_bend=0.2)
            np.testing.assert_array_equal(
                pipe.pf_stage(name, a, mix, o), expected.astype("f")
            )
        np.testing.assert_array_equal(rgb, copy)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg"
    )
    def test_ffmpeg_stream_keeps_frame_order_rate_and_quantized_rgb(self):
        result = jobs.convert(
            [self.folder],
            self.output,
            fmt="ffv1",
            fps="24000/1001",
            frames="all",
            jobs=2,
        )
        path = self.output / result["clips"][0]["movie"]
        probe = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
            )
        )
        stream = probe["streams"][0]
        self.assertEqual(
            (stream["codec_name"], stream["r_frame_rate"]), ("ffv1", "24000/1001")
        )
        decoded = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(path),
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb48le",
                "pipe:1",
            ]
        )
        pixels = np.frombuffer(decoded, "<u2").reshape(3, *self.rgb.shape)
        for i in range(3):
            rgb, info = inputs.read(self.folder / f"test.{10 + i}.exr")
            expected = pipe.Developer(rgb, info).stage(pipe.defaults(info), "picture")
            np.testing.assert_array_equal(pixels[i], movie.pixels(expected))
