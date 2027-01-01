"""Fit and evaluate a scene-linear matrix against a matching Resolve LogC4 export."""

import argparse
import json
from pathlib import Path

import numpy as np
import OpenEXR

from . import pipeline as pipe
from . import sensor


def decode(rgb):
    return np.where(
        rgb <= 0,
        (rgb - 0.158956336522) / 8.803033210332,
        (np.exp2((np.minimum(rgb, 2) + 0.295908392683) / 0.064795419634) - 64)
        / 2231.82630906769,
    )


def blocks(a, n):
    h, w = a.shape[:2]
    return (
        a[: h // n * n, : w // n * n]
        .reshape(h // n, n, w // n, n, 3)
        .mean((1, 3), dtype=float)
    )


def fit(rgb, target):
    """Use checkerboard-even tile means for the fit and keep the odd tiles aside."""
    if rgb.shape != target.shape or rgb.ndim != 3 or rgb.shape[-1] != 3:
        raise ValueError("Mismatched camera and reference grids")
    mask = np.indices(rgb.shape[:2]).sum(axis=0) % 2 == 0
    lhs = rgb[mask]
    if (
        not np.isfinite(rgb).all()
        or not np.isfinite(target).all()
        or np.linalg.matrix_rank(lhs) < 3
        or np.linalg.cond(lhs) > 1000
    ):
        raise ValueError(
            "This frame does not contain enough independent colour variation"
        )
    return np.linalg.lstsq(lhs, target[mask], rcond=None)[0].T, ~mask


def measure(codes, info, ref, card, black=None):
    if (
        ref.shape != (*codes.shape, 3)
        or min(codes.shape) < 96
        or not np.isfinite(ref).all()
    ):
        raise ValueError("Use matching, finite, full-resolution LogC4 RGB")
    settings = pipe.defaults(info, "arri")
    if black is not None:
        settings["black"] = [black] * 4
    x, y, w, h = card
    if (
        min(x, y) < 0
        or min(w, h) < 2
        or any(i % 2 for i in card)
        or x + w > codes.shape[1]
        or y + h > codes.shape[0]
    ):
        raise ValueError(
            "Choose an in-frame grey patch with even coordinates and dimensions"
        )
    p = sensor.planes(codes, info["cfa"], settings["black"])
    rgb = sensor.demosaic(p, info["cfa"], "tile")
    scale = (
        rgb[y // 2 : (y + h) // 2, x // 2 : (x + w) // 2].mean((0, 1), dtype=float)
        / 0.18
    )
    if np.min(scale) <= 0:
        raise ValueError("Choose an illuminated neutral grey patch")
    matrix, hold = fit(blocks(rgb, 16) / scale, blocks(decode(ref), 32))
    settings.update(
        matrix=matrix.ravel().tolist(),
        wb=(scale[1] / scale).tolist(),
        kelvin=4920,
        tint=-1.0,
        ei=800,
        scale=float(scale[1]),
    )
    pipe.validate(settings)
    test = pipe.Developer(codes, info).stage(settings, "log")
    delta = np.abs(test - ref)
    result = {
        "held_blocks": int(hold.sum()),
        "fit_blocks": int((~hold).sum()),
        "held_pixel_mae": float(blocks(delta, 32)[hold].mean()),
        "held_block_mae": float(
            np.abs(blocks(test, 32) - blocks(ref, 32))[hold].mean()
        ),
        "frame_mae": float(delta.mean(dtype=float)),
        "frame_p95": float(np.percentile(delta, 95)),
        "frame_max": float(delta.max()),
    }
    return settings, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mxf")
    parser.add_argument(
        "reference", help="Ungraded full-range LogC4 EXR at stored dimensions"
    )
    parser.add_argument("--frame", type=int, default=0)
    parser.add_argument("--black", type=float, help="Override black in linear counts")
    parser.add_argument(
        "--card",
        type=int,
        nargs=4,
        required=True,
        metavar=("X", "Y", "WIDTH", "HEIGHT"),
    )
    parser.add_argument("--save", type=Path, help="New recipe file for the developer")
    args = parser.parse_args()
    codes, info = sensor.read_frame(args.mxf, args.frame)
    if info["coding"] not in ("packed13", "hde13"):
        parser.error("The AWG4 fit requires 13-bit ALEXA 35 input")
    if args.black is None and info["black_al"] is None:
        parser.error(
            "No black level in metadata. Specify --black for this calibration."
        )
    ref = OpenEXR.File(args.reference).channels()["RGB"].pixels.astype("f")
    settings, metrics = measure(codes, info, ref, args.card, args.black)
    print(
        json.dumps(
            {
                "metrics": metrics,
                "matrix": settings["matrix"],
                "wb": settings["wb"],
                "scale": settings["scale"],
            },
            indent=2,
        )
    )
    if args.save:
        with args.save.open("x") as f:
            json.dump(
                {
                    "settings": settings,
                    "metadata": info,
                    "metrics": metrics,
                    "flat": False,
                    "dark": False,
                },
                f,
                indent=2,
            )


if __name__ == "__main__":
    main()
