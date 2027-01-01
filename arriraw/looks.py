"""Editable picture formation presets, independent of the RAW decode."""

from copy import deepcopy

import numpy as np

from . import dyes

RANGES = {
    "grain": (0, 0.6, 0.005),
    "size": (1, 8, 0.1),
    "filter": (0, 1, 0.01, 3),
    "shadows": (-1, 1, 0.01),
    "lights": (-1, 1, 0.01),
}
NEW = {
    "grain": 0.0,
    "size": 1.5,
    "filter": [0.30, 0.55, 0.15],
    "shadows": 0.0,
    "lights": 0.0,
}
DEFAULTS = {
    **NEW,
    **dyes.DEFAULTS,
    "bloom": 0.12,
    "halation": 0.18,
    "spread": 24,
    "knee": 1.0,
    "mix": 0.14,
    "flight": 0.35,
    "contrast": 1.0,
    "local": 0.12,
    "radius": 24,
    "threshold": 0.0,
    "output": "picture",
}
BYPASS = (
    "local",
    "scatter",
    "dyes",
    "printer",
    "retention",
    "integrate",
    "foot",
    "grain",
    "picture",
    "silver",
)


def _look(family, label, note, *, spatial=False, diffusion=False, **values):
    skip = []
    if not spatial:
        skip.append("local")
    if not diffusion:
        skip.append("scatter")
    return {
        "family": family,
        "label": label,
        "note": note,
        "settings": deepcopy(dict(DEFAULTS, **values, bypass=skip)),
    }


def _stock(label, index, note, **values):
    return _look(
        "Stocks", label, note, output="dye", stock=index, diffusion=True, **values
    )


def _mono(label, note, weights, **values):
    return _look(
        "Silver", label, note, output="silver", filter=weights, mix=0, **values
    )


PRESETS = {
    "original": _look(
        "Records", "Original", "Pictureformer 01 with exposure-dependent interaction."
    ),
    "separate": _look(
        "Records",
        "Independent",
        "No interaction. Each channel reaches the shoulder on its own.",
        mix=0,
    ),
    "ratio": _look(
        "Records",
        "Hold ratios",
        "One shoulder on the peak channel scales the three records together.",
        output="ratio",
        mix=0,
    ),
    "glow": _look(
        "Records",
        "Hot light",
        "Bright local contrast increases sharing. Halation spreads red light.",
        spatial=True,
        diffusion=True,
        mix=0.25,
        flight=0.78,
        local=0.23,
        radius=46,
        threshold=1.5,
        bloom=0.22,
        halation=0.36,
        spread=52,
    ),
    "print": _look(
        "Prints",
        "Contact",
        "The standard overlapping dye negative and optical print.",
        output="dye",
    ),
    "chrome": _look(
        "Prints",
        "Hard chrome",
        "Steeper dyes and less overlap push colour separation.",
        output="dye",
        mix=0.045,
        coupling=0.01,
        neg_slope=0.72,
        dye_width=[27, 26, 22],
        print_slope=1.72,
        print_max=2.06,
        print_ev=-0.21,
    ),
    "fog": _look(
        "Prints",
        "Rose fog",
        "Flashed paper, diffuse edges and a warm printer bias.",
        output="dye",
        diffusion=True,
        bloom=0.27,
        halation=0.29,
        spread=42,
        neg_slope=0.49,
        printer=[-0.27, 0.01, 0.14],
        paper_black=0.013,
        flash=0.005,
        print_slope=1.28,
        print_ev=-0.12,
        grain=0.045,
    ),
    "bleach": _look(
        "Prints",
        "Bleach skip",
        "Retain neutral silver in the print. Reduce printer exposure to compensate.",
        output="dye",
        retention=0.76,
        print_ev=-0.55,
        grain=0.135,
        size=2.4,
        coupling=0.24,
        print_slope=1.27,
    ),
    "50d": _stock(
        "50D · 5203",
        1,
        "Fine texture and a clear, cool print.",
        grain=0.022,
        size=1.1,
        bloom=0.035,
        halation=0.055,
        printer=[0.05, 0, -0.045],
        mix=0.08,
        print_slope=1.64,
    ),
    "250d": _stock(
        "250D · 5207",
        2,
        "Warm midtones with a little paper lift.",
        grain=0.06,
        size=1.6,
        printer=[-0.145, 0, 0.135],
        paper_black=0.003,
        print_slope=1.43,
        bloom=0.075,
        halation=0.16,
    ),
    "200t": _stock(
        "200T · 5213",
        3,
        "Tighter contrast, cooler shadows and restrained spread.",
        grain=0.07,
        size=1.4,
        printer=[0.12, 0.025, -0.13],
        print_slope=1.58,
        dye_gain=[1.035, 1, 0.97],
        bloom=0.06,
        halation=0.12,
    ),
    "500t": _stock(
        "500T · 5219",
        4,
        "Coarser grain with warm halation and a cooler print.",
        grain=0.115,
        size=2.1,
        printer=[0.16, -0.02, -0.16],
        dye_width=[39, 36, 32],
        bloom=0.14,
        halation=0.34,
        spread=38,
        print_slope=1.4,
        flash=0.003,
    ),
    "pan": _mono(
        "Panchromatic",
        "A balanced monochrome response with a little grain.",
        [0.3, 0.55, 0.15],
        grain=0.055,
    ),
    "ortho": _mono(
        "Ortho",
        "Reject the red record and favour blue and green.",
        [0, 0.43, 0.57],
        contrast=1.16,
        grain=0.09,
        size=1.9,
    ),
    "red": _mono(
        "Red filter",
        "A deep red filter darkens blue skies and lifts red subjects.",
        [0.88, 0.11, 0.01],
        contrast=1.18,
        grain=0.075,
    ),
    "split": _mono(
        "Split tone",
        "Cool shadows give way to a warm high end.",
        [0.4, 0.51, 0.09],
        shadows=-0.82,
        lights=0.85,
        grain=0.095,
        size=2.5,
        diffusion=True,
        halation=0,
        bloom=0.25,
        contrast=0.93,
    ),
}


def apply(options, key):
    """Replace only the right-hand controls, including their bypass states."""
    settings = deepcopy(PRESETS[key]["settings"])
    raw = [k for k in options["bypass"] if k not in BYPASS]
    return {**options, **settings, "bypass": raw + settings["bypass"]}


def grain(a, o, sampling, origin, frame):
    """Neutral exposure noise in stops on a fixed sensor-space lattice.

    Blend the nearest four random lattice points. This keeps full-resolution
    and detail coordinates aligned and avoids repeating a small texture tile.
    """

    def coords(axis):
        v = (origin[axis] + np.arange(a.shape[axis]) * sampling) / o["size"]
        i = v.astype(np.uint32)
        return i, (v - i).astype("f")

    x, tx = coords(1)
    y, ty = coords(0)
    out = np.empty_like(a)
    attenuation = min(1, o["size"] / sampling) if sampling > 2 else 1
    seed = (frame * 2654435761 + 937) & 0xFFFFFFFF
    for start in range(0, len(a), 96):
        band = slice(start, start + 96)

        def noise(dy, dx, band=band):
            # Two integer mixing rounds on the lattice coordinates. The sum
            # of three bytes approximates a bell-shaped unit variance deviate.
            n = (
                (y[band, None] + dy) * np.uint32(0x9E3779B1)
                + (x + dx) * np.uint32(0x85EBCA77)
                + np.uint32(seed)
            )
            n ^= n >> 16
            n *= np.uint32(0x7FEB352D)
            n ^= n >> 15
            n *= np.uint32(0x846CA68B)
            n ^= n >> 16
            s = (n & 255) + ((n >> 8) & 255) + ((n >> 16) & 255)
            return (s.astype("f") - 382.5) / 128

        low = noise(0, 0) * (1 - tx) + noise(0, 1) * tx
        high = noise(1, 0) * (1 - tx) + noise(1, 1) * tx
        field = low * (1 - ty[band, None]) + high * ty[band, None]
        out[band] = a[band] * np.exp2(field * (o["grain"] * attenuation))[..., None]
    return out


def toned(a, o):
    """Tint a display-encoded grayscale ramp while holding black and white."""
    l = a[..., 0]
    warmth = o["shadows"] * (1 - l) + o["lights"] * l
    tint = (l * (1 - l) * warmth)[..., None] * np.array([0.56, 0.04, -0.64], dtype="f")
    return a + tint
