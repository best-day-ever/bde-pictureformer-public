"""Synthetic CMY negative and optical print for three native camera records."""

import numpy as np

from . import stocks

RANGES = {
    "stock": (0, len(stocks.NAMES) - 1, 1),
    "retention": (0, 1, 0.01),
    "neg_slope": (0.1, 2.5, 0.01),
    "neg_max": (0.15, 4, 0.01),
    "coupling": (0, 0.5, 0.01),
    "dye_peak": (420, 680, 1, 3),
    "dye_width": (10, 100, 1, 3),
    "dye_gain": (0, 2, 0.01, 3),
    "printer": (-3, 3, 0.05, 3),
    "print_ev": (-4, 4, 0.05),
    "flash": (0, 0.15, 0.001),
    "print_slope": (0.1, 3, 0.01),
    "print_max": (0.15, 4, 0.01),
    "paper_black": (0, 0.06, 0.001),
    "paper_white": (0.5, 1, 0.01),
}
DEFAULTS = {
    "stock": 0,
    "retention": 0.0,
    "neg_slope": 0.6,
    "neg_max": 2.2,
    "coupling": 0.06,
    "dye_peak": [620, 540, 460],
    "dye_width": [36, 32, 30],
    "dye_gain": [1.0, 1.0, 1.0],
    "printer": [0.0, 0.0, 0.0],
    "print_ev": 0.0,
    "flash": 0.001,
    "print_slope": 1.5,
    "print_max": 1.8,
    "paper_black": 0.001,
    "paper_white": 1.0,
}

WAVELENGTHS = np.arange(400, 701, 20, dtype="f")
BAND_PIXELS = 65_536


def _gaussians(centers, widths, axis):
    centers = np.asarray(centers, dtype="f")
    widths = np.asarray(widths, dtype="f")
    distance = (WAVELENGTHS[:, None] - centers) / widths
    exponent = -0.5 * distance**2
    # Keep rows with distant peaks and narrow widths from losing all support.
    exponent -= exponent.max(axis=axis, keepdims=True)
    weights = np.exp(np.maximum(exponent, -80))
    return weights / weights.sum(axis=axis, keepdims=True)


RGB_BANDS = _gaussians([620, 540, 460], [25, 23, 22], axis=0)


def absorption_curves(o):
    """Return the relative C, M and Y absorption at each sampled wavelength."""
    return _gaussians(o["dye_peak"], o["dye_width"], axis=1)


def _sensitometry(exposure, pivot, slope, maximum, gain, coupling=0, stock=0):
    """Develop a bounded S curve in log exposure into complementary dye layers."""
    density = np.empty(exposure.shape, dtype="f")
    rows = max(1, BAND_PIXELS // max(1, exposure.shape[1]))
    for start in range(0, len(exposure), rows):
        source = exposure[start : start + rows]
        band = density[start : start + rows]
        np.maximum(source, np.finfo(np.float32).tiny, out=band)
        np.log2(band, out=band)
        band -= np.float32(np.log2(pivot))
        if stock:
            band[:] = stocks.develop(band, stock, slope) * maximum
        else:
            band *= -slope
            np.clip(band, -36, 36, out=band)
            np.exp2(band, out=band)
            band += 1
            np.divide(maximum, band, out=band)
        band[source <= 0] = 0
        if coupling:
            shared = band.mean(axis=-1, keepdims=True)
            band *= 1 - coupling
            band += coupling * shared
        band *= gain
    return density


def _transmission(density, absorption):
    """Attenuate a flat light spectrum by 10**(-D) before RGB projection."""
    if absorption is None:
        return np.power(np.float32(10), -density)
    flat = density.reshape(-1, 3)
    result = np.empty_like(flat)
    for start in range(0, len(flat), BAND_PIXELS):
        band = slice(start, start + BAND_PIXELS)
        spectral = flat[band] @ absorption
        np.exp(spectral, out=spectral)
        np.matmul(spectral, RGB_BANDS, out=result[band])
    np.clip(result, 0, 1, out=result)
    return result.reshape(density.shape)


def taps(rgb, o):
    """Yield CMY density, RGB transmission and print stages from linear records.

    The peak/width triplets define relative absorption in C, M, Y order. Their
    sum is one at each wavelength, so equal dye densities give a flat spectrum.
    The same synthetic dye set is used for the negative and print. RGB bands
    serve as proxies for printer sensitivity and viewed paper transmission.
    """
    skip = o.get("bypass", ())
    if "dyes" in skip:
        absorption = None
        gain = 1.0
    else:
        absorption = absorption_curves(o)
        absorption = np.ascontiguousarray(absorption.T * np.float32(-np.log(10)))
        gain = np.asarray(o["dye_gain"], dtype="f")

    stage = _sensitometry(
        rgb, 0.18, o["neg_slope"], o["neg_max"], gain, o["coupling"], o["stock"]
    )
    yield "negative", stage
    stage = _transmission(stage, absorption)
    yield "transmission", stage

    if "printer" not in skip:
        lights = np.exp2(np.asarray(o["printer"], dtype="f") + o["print_ev"])
        stage = stage * lights
        stage += o["flash"]
    yield "print_light", stage
    stage = _sensitometry(stage, 0.081, o["print_slope"], o["print_max"], gain)
    yield "print_density", stage
    if o["retention"] and "retention" not in skip:
        # Achromatic silver over the dyes, proportional to developed density.
        stage = stage + o["retention"] * stage.mean(axis=-1, keepdims=True)
        yield "retention", stage
    stage = _transmission(stage, absorption)
    yield "paper", stage

    # Map the nominal maximum print density and clear paper to the display levels.
    floor = np.float32(10 ** -o["print_max"])
    display = stage - floor
    display /= 1 - floor
    np.clip(display, 0, 1, out=display)
    display *= o["paper_white"] - o["paper_black"]
    display += o["paper_black"]
    np.power(display, 1 / 2.4, out=display)
    yield "dye", display
