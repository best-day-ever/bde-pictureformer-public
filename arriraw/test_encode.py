"""Synthetic-only tests for the render-to-RAW path."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import OpenEXR

from arriraw import encode, inputs, pipeline, virtual_sensor


class EncodeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.dest = self.root / "result"

    def options(self, fmt, *args):
        return encode.settings(
            [str(self.source), str(self.dest), "--format", fmt, *args]
        )

    def image(self, name="private.001.exr", value=0.18, shape=(32, 64)):
        p = self.source / name
        rgb = np.full((*shape, 3), value, "f")
        OpenEXR.File({"comments": "PRIVATE EXR METADATA"}, {"RGB": rgb}).write(str(p))
        return p

    def test_numeric_order_and_no_source_metadata(self):
        self.image("private.10.exr", 0)
        self.image("private.9.exr")
        result = encode.run(self.options("dng", "--fps", "24000/1001",
                                         "--timecode", "23:59:59:23"))
        self.assertEqual(result["frames"], 2)
        self.assertEqual(json.loads((self.dest / "manifest.json").read_text()), result)
        frames = sorted(self.dest.glob("*.dng"))
        self.assertEqual(len(frames), 2)
        for file in self.dest.iterdir():
            data = file.read_bytes()
            self.assertNotIn(b"private", data)
            self.assertNotIn(b"PRIVATE EXR METADATA", data)
            self.assertNotIn(str(self.root).encode(), data)
        self.assertGreater(inputs.read(frames[0])[0].min(), 256)
        np.testing.assert_array_equal(inputs.read(frames[1])[0], 256)

    def test_unsupported_format_rejected_before_output(self):
        from contextlib import redirect_stderr
        import io
        self.image()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.options("unknown")
        self.assertFalse(self.dest.exists())

    def test_record_space_manual_bypasses_colour_and_balance(self):
        rgb = np.broadcast_to(np.array([0.25, 0.5, 0.75], "f"), (32, 32, 3))
        opts = self.options(
            "dng",
            "--space",
            "camera",
            "--wb",
            "2",
            "1",
            "4",
            "--headroom",
            "1",
            "--stops",
            "1",
            "--cfa",
            "RGGB",
        )
        v, lo, hi = virtual_sensor.prepare(rgb, opts)
        np.testing.assert_array_equal(
            v[:2, :2], np.rint(256 + 65279 * np.array([[0.25, 0.5], [0.5, 0.75]]))
        )
        self.assertEqual((lo, hi), (0, 0))
        opts.space = "linear-srgb"
        v, lo, hi = virtual_sensor.prepare(rgb, opts)
        np.testing.assert_allclose(
            v[:2, :2], 256 + 65279 * np.array([[0.125, 0.5], [0.5, 0.1875]]), atol=0.51
        )

    def test_clipping_report_and_file_input(self):
        p = self.image(value=[-1, 0.25, 4])
        opts = self.options("dng", "--headroom", "0", "--space", "camera")
        opts.source = p
        report = encode.run(opts)
        self.assertEqual((report["below_black"], report["above_white"]), (512, 512))
        sites, info = inputs.read(next(self.dest.glob("*.dng")))
        np.testing.assert_array_equal(sites[:2, :2], [[16576, 256], [65535, 16576]])
        self.assertEqual(info["cfa"], "GRBG")

    def test_optical_filter(self):
        for space in ("linear-srgb", "acescg", "awg3"):
            s = self.options("dng", "--space", space, "--blur", "1")
            rgb = np.full((64, 64, 3), 0.18, "f")
            rgb[32, 32] = 1
            counts, _, _ = virtual_sensor.prepare(rgb, s)
            self.assertAlmostEqual(int(counts[0, 0]), 1725, delta=1)
            self.assertGreater(counts[32, 34], counts[0, 0])

    def test_incomplete_or_mixed_inputs_leave_no_output(self):
        self.image()
        for name in (
            "private.003.exr",
            "another.002.exr",
            "private.1.exr",
            "private.002.exr",
        ):
            path = self.image(name, shape=(64, 32))
            with self.assertRaises(ValueError):
                encode.run(self.options("dng"))
            self.assertEqual(list(self.root.iterdir()), [self.source])
            path.unlink()

    def test_step_keys_change_lens_and_exposure(self):
        for i in range(3):
            self.image(f"shot.{1001 + i}.exr")
        path = self.root / "private-camera.json"
        keys = {
            "0": {"focus": 1.25},
            "1": {"focal_length": 85, "aperture": 4, "stops": -1},
            "2": {"focus": 2},
        }
        path.write_text(json.dumps(keys))
        opts = self.options("dng", "--keyframes", str(path))
        result = encode.run(opts)
        self.assertEqual(result["settings"]["keyframes"], keys)
        self.assertNotIn(path.name, json.dumps(result))
        frames = sorted(self.dest.glob("*.dng"))
        self.assertEqual(len(frames), 3)
        for i, frame in enumerate(frames):
            self.assertEqual(inputs.read(frame)[0][0, 0], 1725 if not i else 990)

    def test_invalid_keyframes_are_rejected_before_output(self):
        self.image()
        path = self.root / "changes.json"
        for bad in [
            {"1": {}},
            {"0": {"reel": "SWAP"}},
            {"0": {"ei": True}},
            {"0": {"focus": -1}},
            {"0": {"shutter": 0}},
            {"0": {"stops": "2"}},
            [],
        ]:
            path.write_text(json.dumps(bad))
            with self.assertRaises((ValueError, TypeError)):
                encode.run(self.options("dng", "--keyframes", str(path)))
            self.assertFalse(self.dest.exists())
        path.write_text('{"0":{"ei":400},"0":{"ei":800}}')
        with self.assertRaises(ValueError):
            encode.run(self.options("dng", "--keyframes", str(path)))

    def test_moving_render_regions_cannot_silently_change_framing(self):
        for i, x in enumerate((0, 48)):
            path = self.source / f"patch.{i}.exr"
            windows = {
                "dataWindow": ((x, 0), (x + 63, 31)),
                "displayWindow": ((0, 0), (1919, 1079)),
            }
            OpenEXR.File(windows, {"RGB": np.full((32, 64, 3), 0.2, "f")}).write(
                str(path)
            )
            self.assertEqual(inputs.read_rgb(path).shape, (32, 64, 3))
        with self.assertRaises(ValueError):
            encode.run(self.options("dng"))
        self.assertFalse(self.dest.exists())
        self.image("patch.0.exr")
        with self.assertRaises(ValueError):
            encode.run(self.options("dng"))
        self.assertFalse(self.dest.exists())

    def test_stored_white_balance_reopens_in_developer_range(self):
        self.image()
        for wb in (("10", "0.5", "1"), ("0.02", "2", "1"), ("0.16", "1", "16")):
            with self.assertRaises(ValueError):
                self.options("dng", "--wb", *wb)
        opts = self.options("dng", "--wb", "0.1601", "1", "16")
        encode.run(opts)
        _, info = inputs.read(next(opts.output.glob("*.dng")))
        pipeline.validate(pipeline.defaults(info))
        np.testing.assert_allclose(info["wb_gains"], opts.wb, rtol=1e-5)

    def test_no_overwrites(self):
        self.image()
        self.dest.mkdir()
        mark = self.dest / "existing"
        mark.write_bytes(b"untouched")
        with self.assertRaises(FileExistsError):
            encode.run(self.options("dng"))
        self.assertEqual(mark.read_bytes(), b"untouched")
        self.assertEqual(list(self.dest.iterdir()), [mark])

    def test_invalid_metadata(self):
        for args in [
            ("dng", "--timecode", "12:59:11:24"),
            ("dng", "--fps", "0"),
            ("dng", "--reel", "../bad"),
            ("dng", "--wb", "0", "2", "1"),
            ("dng", "--ei", "0"),
            ("dng", "--aperture", "nan"),
            ("dng", "--headroom", "inf"),
            ("dng", "--artist", "x\0y"),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.options(*args)
