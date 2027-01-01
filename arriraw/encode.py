# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "OpenEXR>=3.3,<4", "pillow>=10", "scipy>=1.11", "opencolorio>=2.5,<3", "rawpy==0.28.0"]
# ///
# This product includes DNG technology under license by Adobe.
"""Encode one scene-linear RGB EXR or a numbered sequence as CinemaDNG."""

import argparse
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arriraw import dng_write, inputs, virtual_sensor


def parser():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    p.add_argument(
        "source", type=Path, help="EXR file or a directory of numbered frames"
    )
    p.add_argument("output", type=Path, help="new output folder, must not exist")
    p.add_argument("--format", choices=("dng",), default="dng")
    p.add_argument(
        "--space",
        choices=virtual_sensor.SPACES,
        default="linear-srgb",
        help="linear RGB input space, camera skips the colour model",
    )
    p.add_argument(
        "--stops", type=float, default=0, help="exposure offset before encoding"
    )
    p.add_argument(
        "--blur", type=float, default=0, help="optical Gaussian sigma in pixels"
    )
    p.add_argument("--ei", type=int, default=800, help="metadata ISO")
    p.add_argument(
        "--wb",
        nargs=3,
        type=float,
        metavar=("R", "G", "B"),
        help="DNG development gains",
    )
    p.add_argument("--headroom", type=float, help="DNG stops above 1.0, default 3")
    p.add_argument(
        "--cfa",
        choices=("GRBG", "RGGB", "BGGR", "GBRG"),
        help="DNG filter pattern, default GRBG",
    )
    p.add_argument(
        "--fps",
        type=Fraction,
        default=Fraction(24),
        help="integer 1–30 or 24000/1001 or 30000/1001",
    )
    p.add_argument("--timecode", default="01:00:00:00", help="non-drop HH:MM:SS:FF")
    p.add_argument(
        "--shutter", type=float, default=180, help="shutter angle in degrees"
    )
    p.add_argument("--focal-length", type=float, default=50, help="millimetres")
    p.add_argument("--aperture", type=float, default=2.8, help="lens stop")
    p.add_argument("--focus", type=float, help="focus distance in metres")
    p.add_argument(
        "--keyframes", type=Path, help="JSON camera changes by zero-based frame number"
    )
    for key, default in {
        "reel": "SYN001",
        "scene": "1",
        "take": "1",
        "lens": "Virtual",
        "artist": "",
        "project": "Synthetic",
        "description": "",
    }.items():
        p.add_argument("--" + key, default=default, help=f"synthetic {key}")
    return p


def _start(s):
    if not re.fullmatch(r"[0-9]{2}(:[0-9]{2}){3}", s.timecode):
        raise ValueError("Use non-drop timecode HH:MM:SS:FF")
    hh, mm, ss, ff = map(int, s.timecode.split(":"))
    rate = math.ceil(s.fps)
    if hh >= 24 or max(mm, ss) >= 60 or ff >= rate:
        raise ValueError("Invalid timecode for this frame rate")
    return ((hh * 60 + mm) * 60 + ss) * rate + ff


def _tc(index, fps):
    sec, ff = divmod(index, math.ceil(fps))
    mins, ss = divmod(sec, 60)
    hh, mm = divmod(mins, 60)
    return hh % 24, mm, ss, ff


def settings(argv):
    s = parser().parse_args(argv)
    if s.fps not in (*range(1, 31), Fraction(24000, 1001), Fraction(30000, 1001)):
        raise ValueError("Use an integer 1–30 or 24000/1001 or 30000/1001")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,7}", s.reel):
        raise ValueError("Reel must be 1–7 letters, digits, underscores or hyphens")
    for k in ("project", "artist", "description", "scene", "take", "lens"):
        value = getattr(s, k)
        if len(value.encode()) > 4096 or (value and not value.isprintable()):
            raise ValueError(f"{k} must be printable text up to 4096 UTF-8 bytes")
    s.cfa = s.cfa or "GRBG"
    if s.wb is None:
        s.wb = [1.0, 1.0, 1.0]
    if not all(0.01 <= v <= 16 for v in s.wb):
        raise ValueError("Use gains from 0.01 to 16")
    # LibRaw normalizes the gains to green and can discard invalid neutrals.
    if not all(0.010001 <= v / s.wb[1] <= 16 for v in s.wb):
        raise ValueError("Green-relative white balance must be in 0.010001..16")
    if max(s.wb) / min(s.wb) > 99.99:
        raise ValueError(
            "LibRaw requires a DNG gain ratio below 100 to preserve white balance"
        )
    if s.headroom is None:
        s.headroom = 3
    if not 0 <= s.headroom <= 12:
        raise ValueError("DNG headroom must be 0–12 stops")
    _check_camera(s)
    _start(s)
    return s


_CONTROLS = {
    "ei": (25, 25600),
    "stops": (-20, 20),
    "blur": (0, 16),
    "shutter": (0.1, 360),
    "focal_length": (0.1, 5000),
    "aperture": (1, 128),
    "focus": (0.001, 4294),
}


def _check_camera(s):
    for key, (lo, hi) in _CONTROLS.items():
        value = getattr(s, key)
        if key == "focus" and value is None:
            continue
        if type(value) not in (int, float) or not lo <= value <= hi:
            raise ValueError(f"{key} must be in {lo}..{hi}")
    if type(s.ei) is not int:
        raise ValueError("EI must be an integer")


def _unique(items):
    mapping = dict(items)
    if len(mapping) != len(items):
        raise ValueError("Duplicate frame index or camera setting")
    return mapping


def _animation(s, count):
    """Validate all step keys before opening the first render."""
    if s.keyframes is None:
        return {}
    data = json.loads(
        s.keyframes.read_text(encoding="utf-8"), object_pairs_hook=_unique
    )
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON object of frame numbers and settings")
    for index, changes in data.items():
        if not re.fullmatch(r"0|[1-9][0-9]*", index) or int(index) >= count:
            raise ValueError(f"Invalid frame index {index}")
        if not isinstance(changes, dict) or changes.keys() - _CONTROLS.keys():
            raise ValueError(f"Expected changes to {', '.join(_CONTROLS)}")
        _check_camera(argparse.Namespace(**(vars(s) | changes)))
    return data


def _sources(path):
    if path.is_file() and path.suffix.lower() == ".exr":
        return [path]
    if not path.is_dir():
        raise ValueError("Choose an EXR or a sequence folder")
    found = {}
    prefix = None
    for f in path.iterdir():
        if f.name.startswith(".") or f.suffix.lower() != ".exr" or not f.is_file():
            continue
        match = re.fullmatch(r"(.*?)([0-9]+)", f.stem)
        if (
            not match
            or (prefix is not None and prefix != match[1])
            or int(match[2]) in found
        ):
            raise ValueError("Expected a single numbered EXR sequence")
        prefix = match[1]
        found[int(match[2])] = f
    if not found or max(found) - min(found) + 1 != len(found):
        raise ValueError("Expected a non-empty, contiguous EXR sequence")
    return [found[i] for i in sorted(found)]


def _dng(s, sites, tc):
    return dng_write.encode(
        sites,
        cfa=s.cfa,
        wb=s.wb,
        matrix=virtual_sensor.dng_matrix(s),
        fps=s.fps.as_integer_ratio(),
        timecode=tc,
        ei=s.ei,
        shutter=s.shutter,
        focal_length=s.focal_length,
        aperture=s.aperture,
        focus=s.focus,
        reel=s.reel,
        scene=s.scene,
        take=s.take,
        lens=s.lens,
        artist=s.artist,
        project=s.project,
        description=s.description,
        baseline_exposure=s.headroom,
    )


def run(s):
    if s.output.exists() or s.output.is_symlink():
        raise FileExistsError("Choose a new output directory")
    paths = _sources(s.source)
    start = _start(s)
    name = s.reel + "_C001"
    params = {
        k: v
        for k, v in vars(s).items()
        if k not in ("source", "output", "keyframes") and v is not None
    }
    params["fps"] = str(s.fps)
    keys = _animation(s, len(paths))
    if keys:
        params["keyframes"] = keys
    manifest = {
        "synthetic": True,
        "settings": params,
        "frames": len(paths),
        "below_black": 0,
        "above_white": 0,
    }
    # Stage the whole clip beside its destination. On error leave no partial sequence.
    with TemporaryDirectory(prefix=".pictureformer-", dir=s.output.parent) as tmp:
        folder = Path(tmp)
        first = inputs.read_rgb(paths[0], full_frame=True)
        h, w, _ = first.shape
        manifest.update(width=w, height=h)
        camera = argparse.Namespace(**vars(s))
        for i, path in enumerate(paths):
            vars(camera).update(keys.get(str(i), {}))
            rgb = first if i == 0 else inputs.read_rgb(path, full_frame=True)
            first = None
            if rgb.shape != (h, w, 3):
                raise ValueError("Sequence changed dimensions")
            values, lo, hi = virtual_sensor.prepare(rgb, camera)
            del rgb
            manifest["below_black"] += lo
            manifest["above_white"] += hi
            data = _dng(camera, values, _tc(start + i, s.fps))
            (folder / f"{name}.{i:07d}.dng").write_bytes(data)
            del data, values
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if s.output.exists() or s.output.is_symlink():
            raise FileExistsError("Output directory already exists")
        folder.rename(s.output)
    return manifest


def main():
    try:
        s = settings(None)
        info = run(s)
    except (ValueError, TypeError, OSError, RuntimeError, ArithmeticError) as e:
        raise SystemExit(f"Encoding failed. {e}") from e
    print(f"Wrote {info['frames']} synthetic CinemaDNG frame(s) to {s.output}")
    print(
        f"Clipped {info['below_black']} low and {info['above_white']} high. See manifest.json."
    )


if __name__ == "__main__":
    main()
