import importlib.util
import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from arriraw import dng_write, stills


class DngWriteTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("rawpy"), "requires rawpy")
    def test_round_trip_all_bayer_phases(self):
        import rawpy

        # Big-endian, non-contiguous counts with samples below black and at white.
        height, width = 32, 66
        source = np.arange(height * width, dtype=">u2").reshape(height, width)[:, ::-1]
        source[1, 0] = 65535
        source[0, 0] = 0
        expected = source.copy()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.dng"
            for cfa in ("GRBG", "RGGB", "GBRG", "BGGR"):
                with self.subTest(cfa=cfa):
                    path.write_bytes(
                        dng_write.encode(source, cfa=cfa, wb=(3.0, 1.5, 2.25))
                    )
                    with rawpy.imread(str(path)) as raw:
                        np.testing.assert_array_equal(raw.raw_image_visible, expected)
                        self.assertEqual(raw.raw_image_visible.dtype, np.uint16)
                        self.assertEqual(raw.sizes.flip, 0)
                        self.assertEqual(raw.white_level, 65535)
                        self.assertEqual(raw.black_level_per_channel, [256] * 4)
                    counts, info = stills.read(path)
                    np.testing.assert_array_equal(counts, expected)
                    self.assertEqual(info["cfa"], cfa)
                    self.assertEqual(info["coding"], "bayer")
                    self.assertEqual(info["black_counts"], [256] * 4)
                    self.assertEqual(info["white_counts"], 65535)
                    np.testing.assert_allclose(info["wb_gains"], [2.0, 1.0, 1.5])
        np.testing.assert_array_equal(source, expected)

    def test_rejects_invalid_mosaics(self):
        for sites in (
            [[0]],
            np.zeros((32, 32), dtype=np.int16),
            np.zeros((32, 32, 1), dtype=np.uint16),
            np.zeros((31, 32), dtype=np.uint16),
            np.zeros((32, 33), dtype=np.uint16),
            np.zeros((32, 8194), dtype=np.uint16),
        ):
            with (
                self.subTest(type=type(sites), shape=getattr(sites, "shape", None)),
                self.assertRaisesRegex(ValueError, "sites"),
            ):
                dng_write.encode(sites)

    def test_rejects_invalid_metadata(self):
        sites = np.zeros((32, 32), dtype=np.uint16)
        for name, value in (
            ("cfa", "RGBG"),
            ("wb", (1, 0, 1)),
            ("wb", (1, np.inf, 1)),
            ("wb", (1, 1, 1j)),
            ("wb", (1, 1, 1e20)),
            ("wb", (1, 2)),
            ("matrix", np.eye(2)),
            ("matrix", np.ones((3, 3))),
            ("matrix", np.eye(3) * 1e-20),
            ("matrix", np.eye(3) * (1 << 31)),
            ("baseline_exposure", float("nan")),
            ("fps", (24.0, 1)),
            ("fps", (24, 0)),
            ("fps", (24, 1 << 31)),
            ("fps", (31, 1)),
            ("timecode", (24, 0, 0, 0)),
            ("timecode", (1, 60, 0, 0)),
            ("timecode", (1, 0, 60, 0)),
            ("timecode", (1, 0, 0, 24)),
            ("timecode", None),
            ("ei", 65536),
            ("shutter", 0),
            ("shutter", 361),
            ("focal_length", -1),
            ("aperture", float("inf")),
            ("reel", "a\x00b"),
            ("scene", "ä" * 2049),
        ):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                dng_write.encode(sites, **{name: value})


@unittest.skipUnless(
    importlib.util.find_spec("tifffile"), "requires tifffile for TIFF tag inspection"
)
class DngTagTests(unittest.TestCase):
    def test_tiff_cinemadng_exif_and_xmp(self):
        import tifffile

        sites = np.arange(34 * 36, dtype=np.uint16).reshape(34, 36)
        color = ((1, -0.5, 0), (0, 1, 0.125), (0, 0, 1))
        data = dng_write.encode(
            sites,
            cfa="BGGR",
            matrix=color,
            wb=(2.0, 1.0, 4.0),
            fps=(24000, 1001),
            timecode=(12, 34, 56, 17),
            baseline_exposure=-1.25,
            ei=640,
            shutter=90,
            focal_length=35,
            focus=1.25,
            aperture=2.8,
            reel="SYN042",
            scene="2B",
            take="7",
            lens="Synthetic 35 mm",
            artist="Münster",
            project="Test & Project",
            description="Shot <42>",
        )
        with tifffile.TiffFile(io.BytesIO(data)) as tiff:
            self.assertEqual(len(tiff.pages), 1)
            page = tiff.pages[0]
            self.assertEqual(page.compression, 1)
            self.assertEqual(page.photometric, 32803)
            self.assertEqual(page.bitspersample, 16)
            self.assertEqual(page.samplesperpixel, 1)
            np.testing.assert_array_equal(page.asarray(), sites)
            tags = page.tags
            self.assertEqual(tags[33421].value, (2, 2))
            self.assertEqual(bytes(tags[33422].value), bytes((2, 1, 1, 0)))
            self.assertEqual(tags[50714].value, (256, 1))
            self.assertEqual(tags[50717].value, 65535)
            self.assertEqual(tags[50720].value, (36, 34))
            self.assertEqual(tags[50829].value, (0, 0, 34, 36))
            self.assertEqual(tags[50778].value, 21)
            self.assertEqual(tags[50730].value, (-5, 4))
            self.assertEqual(tags[50728].value, (1, 2, 1, 1, 1, 4))
            matrix = np.array(tags[50721].value).reshape(3, 3, 2)
            np.testing.assert_array_equal(matrix[:, :, 0] / matrix[:, :, 1], color)
            self.assertEqual(tags[51044].value, (24000, 1001))
            self.assertEqual(bytes(tags[51043].value), b"\x17\x56\x34\x12\0\0\0\0")
            self.assertEqual(tags[51081].value, "SYN042")
            self.assertEqual(tags[34665].value["SubjectDistance"], (5, 4))
            for tag in (270, 271, 272, 305, 50708):
                self.assertIn("Synthetic", tags[tag].value)
            exif = tags[34665].value
            self.assertEqual(exif["ExposureTime"], (1001, 96000))
            self.assertEqual(exif["FNumber"], (14, 5))
            self.assertEqual(exif["ISOSpeedRatings"], 640)
            self.assertEqual(exif["FocalLength"], (35, 1))
            self.assertEqual(exif["LensModel"], "Synthetic 35 mm")
            xmp = ET.fromstring(tags[700].value)
            dm = "{http://ns.adobe.com/xmp/1.0/DynamicMedia/}"
            for field, value in (
                ("tapeName", "SYN042"),
                ("scene", "2B"),
                ("takeNumber", "7"),
                ("artist", "Münster"),
                ("projectName", "Test & Project"),
                ("logComment", "Shot <42>"),
            ):
                self.assertEqual(xmp.findtext(f".//{dm}{field}"), value)

    def test_default_d65_matrix_and_maximum_width(self):
        import tifffile

        sites = np.zeros((32, 8192), dtype=np.uint16)
        sites[0, -1], sites[-1, 0] = 54321, 256
        with tifffile.TiffFile(io.BytesIO(dng_write.encode(sites))) as tiff:
            page = tiff.pages[0]
            np.testing.assert_array_equal(page.asarray(), sites)
            matrix = np.array(page.tags[50721].value).reshape(3, 3, 2)
            xyz_to_camera = matrix[:, :, 0] / matrix[:, :, 1]
            srgb_to_xyz = np.array(
                [
                    [0.4123908, 0.35758434, 0.18048079],
                    [0.21263901, 0.71516868, 0.07219232],
                    [0.01933082, 0.11919478, 0.95053215],
                ]
            )
            np.testing.assert_allclose(
                xyz_to_camera @ srgb_to_xyz, np.eye(3), atol=1e-7
            )

    def test_high_rate_timecode_preserves_frame_pair_phase(self):
        import tifffile

        sites = np.zeros((32, 32), dtype=np.uint16)
        for fps, frames, encoded_time in (
            ((48, 1), 46, b"\x23\x12\x00\x01"),
            ((50, 1), 47, b"\x23\x12\x00\x81"),
            ((60000, 1001), 59, b"\x29\x92\x00\x01"),
        ):
            with self.subTest(fps=fps):
                data = dng_write.encode(sites, fps=fps, timecode=(1, 0, 12, frames))
                with tifffile.TiffFile(io.BytesIO(data)) as tiff:
                    tags = tiff.pages[0].tags
                    self.assertEqual(tags[51044].value, fps)
                    self.assertEqual(bytes(tags[51043].value), encoded_time + bytes(4))


if __name__ == "__main__":
    unittest.main()
