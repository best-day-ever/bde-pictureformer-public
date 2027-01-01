import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from . import dng_write, stills


class MetadataTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "-capture [test].dng"
        self.path.touch()

    def test_returns_capture_tags_without_private_fields(self):
        capture = {
            "Make": "Example Camera",
            "Model": "Camera 1",
            "ExposureTime": 0.004,
            "FNumber": 2.8,
            "ISO": 400,
            "LensModel": "50mm",
            "WhiteBalance": 1,
            "AsShotNeutral": [0.5, 1, 0.6],
            "DateTimeOriginal": "2026:12:21 17:00:00",
            "Orientation": 6,
        }
        source = dict(
            capture,
            SourceFile=str(self.path),
            GPSLatitude=12.34,
            Artist="Private Camera Owner",
            SerialNumber="camera-id",
            LensSerialNumber="lens-id",
            SubjectDistance=float("inf"),
            ColorTemperature={"OwnerName": "Private Camera Owner"},
        )
        with patch(
            "arriraw.exif.subprocess.run",
            return_value=Mock(stdout=json.dumps([source])),
        ) as run:
            result = stills.metadata(self.path)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), capture)
        command = run.call_args.args[0]
        self.assertEqual(command[-2:], ["--", str(self.path)])
        self.assertFalse(run.call_args.kwargs.get("shell", False))

    def test_returns_empty_dict_if_exiftool_cannot_read_the_file(self):
        for error in (
            FileNotFoundError("exiftool"),
            subprocess.CalledProcessError(1, ["exiftool"]),
            subprocess.TimeoutExpired(["exiftool"], 10),
        ):
            with (
                self.subTest(error=type(error)),
                patch("arriraw.exif.subprocess.run", side_effect=error),
            ):
                self.assertEqual(stills.metadata(self.path), {})
        for raw in (
            b"not JSON",
            b"[]",
            b'{"Make": "example"}',
            b'[{"Error": "no EXIF"}]',
        ):
            with (
                self.subTest(raw=raw),
                patch("arriraw.exif.subprocess.run", return_value=Mock(stdout=raw)),
            ):
                self.assertEqual(stills.metadata(self.path), {})
        self.assertEqual(stills.metadata(self.path.with_suffix(".missing")), {})

    @unittest.skipUnless(shutil.which("exiftool"), "ExifTool is optional")
    def test_reads_real_exiftool_output_for_a_generated_dng(self):
        self.path.write_bytes(
            dng_write.encode(
                np.full((32, 32), 1024, dtype=np.uint16),
                aperture=2.8,
                focal_length=50,
                lens="Example Lens",
                artist="Private Camera Owner",
                ei=400,
            )
        )
        report = stills.metadata(self.path)
        self.assertAlmostEqual(report["ExposureTime"], 1 / 48)
        self.assertEqual(report["FNumber"], 2.8)
        self.assertEqual(report["ISO"], 400)
        self.assertEqual(report["LensModel"], "Example Lens")
        self.assertEqual(report["FocalLength"], 50)
        self.assertEqual(report["Orientation"], 1)
        self.assertNotIn("Artist", report)
        self.assertNotIn("SourceFile", report)
