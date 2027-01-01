"""Controls for lossless Bayer extraction without photographic inputs."""

import hashlib
import json
import struct
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from arriraw import native_plates as native
from arriraw.light_cases import CASES


def sample(flip=0):
    # The visible origin can have a different phase from raw_pattern.
    pattern = np.array([[3, 2], [0, 1]], dtype=np.uint8)
    colors = np.tile(pattern, (4, 5))
    image = np.arange(80, dtype=np.uint16).reshape(8, 10) * 257
    image[2, 2] = 65535
    image[2, 3] = 0
    return SimpleNamespace(
        raw_pattern=np.array([[0, 1], [3, 2]]),
        raw_image_visible=image,
        raw_colors_visible=colors,
        color_desc=b"RGBG",
        black_level_per_channel=(100, 120, 150, 200),
        white_level=1100,
        camera_white_level_per_channel=(800, 0, 1200, 900),
        camera_whitebalance=(0.5, 2, 4, 3),
        rgb_xyz_matrix=np.full((4, 3), 0.3),
        sizes=SimpleNamespace(flip=flip),
    )


class NativePlateTests(unittest.TestCase):
    def test_exact_unsigned_codes_and_owned_little_endian_storage(self):
        raw = sample()
        original = raw.raw_image_visible[2:6, 2:6].copy()
        mosaic, info = native.native_crop(raw, (2, 2, 4, 4), "GBRG")
        self.assertEqual(info["crop"], [2, 2, 4, 4])
        self.assertEqual(mosaic.dtype.str, "<u2")
        self.assertTrue(mosaic.flags.c_contiguous)
        self.assertEqual(mosaic.tobytes(), struct.pack("<16H", *original.ravel()))
        raw.raw_image_visible.fill(0)
        np.testing.assert_array_equal(mosaic, original)
        self.assertEqual(mosaic[0, 0], 65535)
        self.assertEqual(mosaic[0, 1], 0)

    def test_upright_orientation_and_tile_order(self):
        for flip, turns, cfa, tile in (
            (0, 0, "GBRG", (3, 2, 0, 1)),
            (3, 2, "GRBG", (1, 0, 2, 3)),
            (5, 1, "BGGR", (2, 1, 3, 0)),
            (6, 3, "RGGB", (0, 3, 1, 2)),
        ):
            with self.subTest(flip=flip):
                raw = sample(flip)
                mosaic, info = native.native_crop(raw, (2, 2, 4, 6), cfa)
                expected = np.rot90(raw.raw_image_visible, turns)[2:8, 2:6]
                np.testing.assert_array_equal(mosaic, expected)
                self.assertEqual(info["turns"], turns)
                self.assertEqual(info["cfa"], cfa)
                self.assertEqual(info["black"], [raw.black_level_per_channel[c] for c in tile])
                self.assertEqual(info["white"], [(800, 1100, 1100, 900)[c] for c in tile])
                self.assertEqual(info["scale"], 1000)

    def test_inclusive_per_site_thresholds_are_diagnostic_only(self):
        raw = sample()
        raw.raw_image_visible.fill(65535)
        raw.raw_image_visible[2:6, 2:6] = 100
        raw.raw_image_visible[2:4, 2:4] = [[900, 1101], [800, 1100]]
        first, info = native.native_crop(raw, (2, 2, 4, 4), "GBRG")
        self.assertEqual(info["atWhite"], 4)
        raw.camera_white_level_per_channel = None
        second, info = native.native_crop(raw, (2, 2, 4, 4), "GBRG")
        self.assertEqual(info["atWhite"], 2)
        np.testing.assert_array_equal(first, second)

    def test_rejects_bad_crop_phase_bounds_and_cfa(self):
        for crop in ((1, 0, 4, 4), (0, 1, 4, 4), (0, 0, 3, 4), (0, 0, 4, 3),
                     (-2, 0, 4, 4), (0, 0, 12, 4), (0, 0, 4, 10), (0, 0, 0, 4)):
            with self.subTest(crop=crop), self.assertRaises(ValueError):
                native.native_crop(sample(), crop, "GBRG")
        with self.assertRaisesRegex(ValueError, "Expected upright RGGB CFA"):
            native.native_crop(sample(), (0, 0, 4, 4), "RGGB")
        raw = sample()
        raw.raw_colors_visible[2, 2] = 0
        with self.assertRaisesRegex(ValueError, "does not repeat"):
            native.native_crop(raw, (0, 0, 4, 4), "GBRG")

    def test_raw_and_utf8_metadata_are_deterministic(self):
        case = dict(next(case for case in CASES if case["file"] == "53031.arw"))
        original = b"synthetic camera file"
        case["sha"] = hashlib.sha256(original).hexdigest()
        raw = sample()
        crop = (2, 2, 4, 4)
        expected = struct.pack("<16H", *raw.raw_image_visible[2:6, 2:6].ravel())
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / case["file"]).write_bytes(original)
            first, second = folder / "first", folder / "second"
            plates = {"seoul": (case["file"], crop, "GBRG")}
            with patch.object(native, "PLATES", plates), patch.object(native, "CASES", [case]), \
                    patch.object(native.rawpy, "imread", return_value=nullcontext(raw)):
                native.extract(folder, first)
                native.extract(folder, second)
            self.assertEqual((first / "seoul.raw").read_bytes(), expected)
            self.assertEqual((second / "seoul.raw").read_bytes(), expected)
            data = (first / "sources.json").read_bytes()
            self.assertEqual(data, (second / "sources.json").read_bytes())
            self.assertIn("lucas facó".encode("utf-8"), data)
            manifest = json.loads(data)
            self.assertEqual(list(manifest), ["seoul"])
            record = manifest["seoul"]
            self.assertEqual(set(record), {
                "camera", "credit", "url", "license", "changes", "rawFile", "rawSHA256",
                "crop", "turns", "cfa", "black", "white", "scale", "atWhite", "digest",
            })
            self.assertEqual(record["camera"], "Sony α7R III")
            self.assertEqual(record["credit"], "lucas facó")
            self.assertEqual(record["url"], "https://discuss.pixls.us/t/" + case["topic"])
            self.assertEqual(record["license"], native.LICENSE)
            self.assertEqual(record["rawFile"], case["file"])
            self.assertEqual(record["rawSHA256"], case["sha"])
            self.assertEqual(record["digest"], hashlib.sha256(expected).hexdigest())
            self.assertTrue(record["changes"])

    def test_wrong_digest_prevents_decode_and_output_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "33920.ARW").write_bytes(b"not the pinned photograph")
            output = folder / "output"
            with patch.object(native.rawpy, "imread") as decoder:
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    native.extract(folder, output)
                decoder.assert_not_called()
            self.assertFalse(output.exists())

    def test_existing_output_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            output = folder / "output"
            output.mkdir()
            with self.assertRaises(FileExistsError):
                native.extract(folder, output)
            self.assertEqual(list(output.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
