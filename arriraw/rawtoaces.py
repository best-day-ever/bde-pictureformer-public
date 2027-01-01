"""Use the Academy's installed CLI for still-camera input transforms."""

import math
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

import numpy as np
import OpenEXR

from . import inputs

AP0 = (0.7347, 0.2653, 0.0, 1.0, 0.0001, -0.077, 0.32168, 0.33767)
LOCAL = Path.home() / ".local/share/pictureformer/rawtoaces-2.3.0"
MATRICES = ("auto", "spectral", "metadata", "Adobe", "custom")
DEMOSAICS = ("linear", "VNG", "PPG", "AHD", "DCB", "DHT", "AAHD")


def is_ap0(header):
    return header.get("acesImageContainerFlag") == 1 and np.allclose(
        header.get("chromaticities", 0), AP0, atol=1e-6, rtol=0
    )


def executable():
    if bundle := getattr(sys, "_pictureformer", None):
        return str(Path(bundle) / "MacOS/rawtoaces")
    private = LOCAL / "bin/rawtoaces"
    return str(private) if private.is_file() else shutil.which("rawtoaces")


def _vector(values, count, positive=False):
    if (
        not isinstance(values, (tuple, list))
        or len(values) != count
        or not all(
            type(x) in (float, int) and math.isfinite(x) and (not positive or x > 0)
            for x in values
        )
    ):
        raise ValueError(
            f"Expected {count} finite coefficients"
            + (" above zero" if positive else "")
        )
    return list(map(str, values))


@dataclass(frozen=True)
class Settings:
    matrix: str = "auto"
    illuminant: str | None = None
    wb: list[float] | None = None
    custom_matrix: list[float] | None = None
    headroom: float = 6.0
    demosaic: str = "AHD"
    highlight: int = 0

    def arguments(self):
        if self.matrix not in MATRICES or self.demosaic not in DEMOSAICS:
            raise ValueError("Unknown RAWtoACES matrix method or demosaic")
        if type(self.highlight) is not int or not 0 <= self.highlight <= 9:
            raise ValueError("RAWtoACES highlight mode must be 0–9")
        args = [
            "--mat-method",
            self.matrix,
            "--headroom",
            *_vector([self.headroom], 1, True),
            "--highlight-mode",
            str(self.highlight),
            "--demosaic",
            self.demosaic,
        ]
        if self.matrix == "custom":
            args.extend(["--custom-mat", *_vector(self.custom_matrix, 9)])
        elif self.custom_matrix is not None:
            raise ValueError(
                "Choose the custom matrix method for a camera-to-AP0 matrix"
            )
        if self.illuminant is not None:
            if self.wb is not None or not re.fullmatch(
                r"[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,47}", self.illuminant
            ):
                raise ValueError(
                    "Choose one named illuminant (e.g. D55) or four custom WB gains"
                )
            args.extend(["--wb-method", "illuminant", "--illuminant", self.illuminant])
        elif self.wb is not None:
            args.extend(
                ["--wb-method", "custom", "--custom-wb", *_vector(self.wb, 4, True)]
            )
        else:
            args.extend(["--wb-method", "metadata"])
        return args


def _run(command, env):
    with TemporaryFile() as log:
        try:
            result = subprocess.run(
                command,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("RAWtoACES exceeded five minutes for one frame") from exc
        log.seek(0)
        message = log.read(8192).decode(errors="replace")
        if result.returncode:
            raise RuntimeError(
                f"RAWtoACES failed ({result.returncode}). Check spectral coverage, camera support and settings. "
                + message[-512:]
            )
        return message


class Converter:
    def __init__(self, settings):
        self.settings = settings
        self.args = settings.arguments()
        self.exe = executable()
        if not self.exe:
            raise RuntimeError(
                "Install RAWtoACES 2.3+ to convert stills to ACES. Omit colour options for native development."
            )
        self.env = os.environ.copy()
        database = LOCAL / "share/rawtoaces/data"
        if bundle := getattr(sys, "_pictureformer", None):
            resources = Path(bundle) / "Resources"
            self.env["RAWTOACES_DATA_PATH"] = str(resources / "rawtoaces")
            self.env["OIIO_LIBRARY_PATH"] = str(resources / "oiio")
        elif self.exe == str(LOCAL / "bin/rawtoaces") and database.is_dir():
            self.env["RAWTOACES_DATA_PATH"] = str(database)
        self.version = _run([self.exe, "--version"], self.env).strip()
        match = re.fullmatch(r"(\d+)\.(\d+)\.\d+[^\n]*", self.version)
        if not match or tuple(map(int, match.groups())) < (2, 3):
            raise RuntimeError("RAWtoACES 2.3+ required")

    def read(self, file):
        with TemporaryDirectory(prefix="pictureformer-aces-") as directory:
            message = _run(
                [
                    self.exe,
                    "--output-dir",
                    directory,
                    "--crop-mode",
                    "hard",
                    "--keep-diagnostic-attributes",
                    *self.args,
                    str(file.resolve(strict=True)),
                ],
                self.env,
            )
            files = [p for p in Path(directory).iterdir() if p.suffix.lower() == ".exr"]
            if len(files) != 1:
                raise RuntimeError(
                    "RAWtoACES did not return one EXR. Check camera support and spectral data."
                )
            with OpenEXR.File(str(files[0]), header_only=True) as image:
                h = image.header()
                if not is_ap0(h):
                    raise ValueError(
                        "RAWtoACES output has no valid ACES2065-1 declaration"
                    )
                diag = {}
                for key in (
                    "AppliedColourTransformMatrix",
                    "AppliedWhiteBalance",
                    "AppliedScale",
                    "FoundIlluminant",
                    "AppliedCrop",
                ):
                    value = h.get("rta:" + key)
                    if value is not None:
                        diag[key] = (
                            value.tolist() if isinstance(value, np.ndarray) else value
                        )
                model = h.get("cameraModel", "")
            rgb = inputs.read_rgb(files[0], full_frame=True)
        method = self.settings.matrix
        if method == "auto":
            if "Falling back to metadata matrix method" in message:
                method = "metadata"
            elif "FoundIlluminant" in diag:
                method = "spectral"
            else:
                method = "unconfirmed"
        return rgb, {
            "format": file.suffix[1:].upper(),
            "decoder": "RAWtoACES " + self.version,
            "coding": "rgb",
            "sensor": model,
            "cfa": None,
            "black_counts": [0] * 4,
            "white_counts": 1,
            "wb_gains": [1.0] * 3,
            "height": rgb.shape[0],
            "width": rgb.shape[1],
            "input_color_space": "ACES2065-1",
            "rawtoaces": {
                "settings": asdict(self.settings),
                "method": method,
                "diagnostics": diag,
            },
            "notes": [
                "RAWtoACES developed RGB, hard crop, linear ACES2065-1. Further adjustments operate after the camera transform."
            ],
        }
