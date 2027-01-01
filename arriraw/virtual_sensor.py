"""Scene-linear RGB into virtual camera values. No display transform."""

import numpy as np
from scipy.ndimage import gaussian_filter

from . import dng_write

# Columns are RGB primaries scaled for D65. AP1 includes Bradford D60 to D65.
SRGB = np.linalg.inv(dng_write._XYZ_TO_SRGB)
AWG3 = np.array(
    [
        [0.638008, 0.214704, 0.097744],
        [0.291954, 0.823841, -0.115795],
        [0.002798, -0.067034, 1.153294],
    ]
)
ACESCG = SRGB @ [
    [1.70485868, -0.62171602, -0.08329937],
    [-0.13007682, 1.14073577, -0.0105598],
    [-0.02396407, -0.12897551, 1.15301402],
]
SPACES = {
    "linear-srgb": SRGB,
    "acescg": ACESCG,
    "awg3": AWG3,
    "camera": None,
}


def dng_matrix(settings):
    return np.diag(1 / np.array(settings.wb)) @ dng_write._XYZ_TO_SRGB


def mosaic(rgb, cfa):
    sites = np.empty(rgb.shape[:2], dtype="f")
    for k, color in enumerate(cfa):
        patch = np.s_[k // 2 :: 2, k % 2 :: 2]
        sites[patch] = rgb[patch + ("RGB".index(color),)]
    return sites


def prepare(rgb, s):
    """Return one raster and counts of values clipped at the recording limits."""
    space = SPACES[s.space]
    if s.blur:
        rgb = gaussian_filter(rgb, (s.blur, s.blur, 0), mode="reflect")
    transform = np.eye(3) if space is None else dng_matrix(s) @ space
    with np.errstate(over="raise", invalid="raise"):
        records = rgb @ (transform.T * 2**s.stops).astype("f")
        if not np.isfinite(records).all():
            raise ValueError("Non-finite virtual camera values")
        scale = (65535 - 256) * 2 ** (-s.headroom)
        v = mosaic(records, s.cfa) * scale
        low = int(np.count_nonzero(v < 0))
        high = int(np.count_nonzero(v > 65535 - 256))
        return np.rint(np.clip(v + 256, 256, 65535)).astype(np.uint16), low, high
