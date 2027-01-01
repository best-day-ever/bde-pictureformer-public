"""Relative negative response from sparse readings of Kodak's published plots."""

from functools import lru_cache

import numpy as np
from scipy.interpolate import PchipInterpolator

# Approximate R/G/B density, every two camera stops from -8 to +8.
# Rounded by eye and by tracing page 3 of the four data sheets linked in
# README.md. Endpoints are read just inside the chart. These are not dye
# spectra. Never add the orange base density to the synthetic print.
NAMES = ("Synthetic S curve", "50D · 5203", "250D · 5207", "200T · 5213", "500T · 5219")
DENSITIES = (
    (
        [0.17, 0.18, 0.34, 0.65, 0.94, 1.23, 1.53, 1.77, 1.89],
        [0.58, 0.59, 0.76, 1.11, 1.46, 1.81, 2.16, 2.45, 2.62],
        [0.86, 0.87, 1.05, 1.37, 1.69, 2.04, 2.39, 2.67, 2.82],
    ),
    (
        [0.17, 0.20, 0.34, 0.60, 0.89, 1.17, 1.45, 1.69, 1.84],
        [0.58, 0.60, 0.75, 1.06, 1.40, 1.73, 2.07, 2.36, 2.54],
        [0.84, 0.86, 1, 1.31, 1.64, 1.96, 2.28, 2.56, 2.73],
    ),
    (
        [0.18, 0.19, 0.30, 0.57, 0.86, 1.14, 1.43, 1.68, 1.81],
        [0.58, 0.59, 0.71, 1.02, 1.36, 1.70, 2.03, 2.33, 2.51],
        [0.85, 0.86, 0.98, 1.28, 1.60, 1.92, 2.24, 2.53, 2.69],
    ),
    (
        [0.18, 0.22, 0.35, 0.61, 0.90, 1.18, 1.47, 1.70, 1.85],
        [0.58, 0.61, 0.76, 1.08, 1.41, 1.74, 2.08, 2.37, 2.55],
        [0.84, 0.86, 1.00, 1.32, 1.64, 1.96, 2.29, 2.57, 2.74],
    ),
)


@lru_cache(maxsize=4)
def _curves(stock):
    # Shape-preserving interpolation. Normalize each channel to 0 and 1
    # at the two limits and 0.5 at the nominal grey exposure.
    table = np.array(DENSITIES[stock - 1])
    ev = np.linspace(-8, 8, 2049)
    density = PchipInterpolator(np.arange(-8, 9, 2), table, axis=1)(ev)
    relative = np.clip((density - table[:, :1]) / (table[:, -1:] - table[:, :1]), 0, 1)
    grey = relative[:, 1024:1025]
    k = grey / (1 - grey)
    return ev, relative / (relative + k * (1 - relative))


def develop(log_exposure, stock, slope):
    ev, curves = _curves(stock)
    result = np.empty_like(log_exposure)
    for i, curve in enumerate(curves):
        result[..., i] = np.interp(log_exposure[..., i] * (slope / 0.6), ev, curve)
    return result
