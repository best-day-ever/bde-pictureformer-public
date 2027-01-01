"""Opt-in capture metadata from the local ExifTool executable."""

import json
import math
import subprocess
import sys
from pathlib import Path

_TAGS = (
    "EXIF:Make",
    "EXIF:Model",
    "EXIF:ExposureTime",
    "EXIF:FNumber",
    "EXIF:ISO",
    "EXIF:ExposureCompensation",
    "EXIF:ExposureProgram",
    "EXIF:ExposureMode",
    "EXIF:MeteringMode",
    "EXIF:Flash",
    "EXIF:LensMake",
    "EXIF:LensModel",
    "EXIF:LensInfo",
    "Composite:LensID",
    "EXIF:FocalLength",
    "EXIF:FocalLengthIn35mmFormat",
    "EXIF:SubjectDistance",
    "EXIF:WhiteBalance",
    "EXIF:LightSource",
    "EXIF:AsShotNeutral",
    "MakerNotes:ColorTemperature",
    "MakerNotes:WB_RGGBLevelsAsShot",
    "MakerNotes:WB_RGBLevelsAsShot",
    "EXIF:DateTimeOriginal",
    "EXIF:SubSecTimeOriginal",
    "EXIF:Orientation",
)


def _scalar(value):
    return type(value) in (str, int) or (type(value) is float and math.isfinite(value))


def bundled_tool():
    if bundle := getattr(sys, "_pictureformer", None):
        return Path(bundle) / "Resources/ExifTool/exiftool"
    return None


def metadata(path) -> dict:
    """Return available capture tags under their ExifTool names, or an empty dict."""
    path = Path(path).absolute()
    try:
        if not path.is_file():
            return {}
        script = bundled_tool()
        command = ["/usr/bin/perl", str(script)] if script else ["exiftool"]
        command.extend(["-config", "", "-j", "-n"])
        command.extend(f"-{tag}" for tag in _TAGS)
        command.extend(("--", str(path)))
        result = subprocess.run(
            command,
            capture_output=True,
            check=True,
            timeout=10,
        )
        entries = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    if not (
        isinstance(entries, list) and len(entries) == 1 and isinstance(entries[0], dict)
    ):
        return {}
    tags = entries[0]
    allowed = {}
    for tag in _TAGS:
        key = tag.split(":", 1)[1]
        value = tags.get(key)
        if _scalar(value) or (
            isinstance(value, list) and value and all(_scalar(item) for item in value)
        ):
            allowed[key] = value
    return allowed
