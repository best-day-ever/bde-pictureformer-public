# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = [
#     "spektrafilm @ https://github.com/andreavolpato/spektrafilm/archive/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc.tar.gz#sha256=b2aca043227bb76f7f09eef4466cd8f9410f0cd5832ae2f4d045b80cb13b328f",
#     "OpenEXR>=3.3,<4", "opencolorio>=2.5,<3",
# ]
# [tool.uv]
# exclude-dependencies = ["pyside6", "qtpy", "napari", "pyconify"]
# ///
# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in spektrafilm runtime for the ARRIRAW paired experiment.

The PEP 723 environment installs Andrea Volpato's unmodified Python package.
We use its public simulation taps, never an exported RGB-to-display table.
"""

import json
import sys
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np

REVISION = "3bb2c2d2801ff68b92019cf1dbcbb133d60832bc"
NEGATIVE = "kodak_vision3_500t"
PRINT = "kodak_2383"
COMPARISONS = ("fit", "matrix", "round")
STAGES = {
    "sf_input": "Signed input RGB",
    "sf_mask": "Below zero · RGB",
    "sf_layers": "Layer exposures · RGB",
    "sf_negative": "500T density · CMY",
    "sf_print": "2383 density · CMY",
    "spektrafilm": "500T → 2383 · Print",
}
INSTALL = "Use uv run --script arriraw/film_layers.py clip.mxf for the spektrafilm experiment."
EPSILON = 1e-10  # spektrafilm 0.3.4 FilmingStage.expose log boundary


def available():
    try:
        return version("spektrafilm") == "0.3.4"
    except PackageNotFoundError:
        return False


@lru_cache(maxsize=1)
def model():
    if not available():
        raise ValueError(INSTALL)
    try:
        from spektrafilm.runtime.api import digest_params, init_params
        from spektrafilm.runtime.pipeline import SimulationPipeline
    except ImportError as exc:
        raise RuntimeError(f"{INSTALL} Missing dependency: {exc}") from exc

    params = init_params(film_profile=NEGATIVE, print_profile=PRINT)
    # This upstream switch locks auto-exposure, scanner levels, grain and
    # neighbourhood effects. The actual development/print/scan nodes still run.
    params.debug.lut_mode = True
    params.io.input_color_space = "ARRI Wide Gamut 4"
    params.io.output_color_space = "ITU-R BT.709"
    params.io.input_cctf_decoding = params.io.output_cctf_encoding = False
    params.settings.use_enlarger_lut = params.settings.use_scanner_lut = False
    runtime = SimulationPipeline(digest_params(params))
    # A single stock reference, independent of the frame, exposure or camera fit.
    neutral = runtime.process(np.full((1, 1, 3), 0.18), collect="log_e_film")
    scale = (10.0**neutral - EPSILON) / 0.18
    if not np.all(np.isfinite(scale) & (scale > 0)):
        raise ValueError("Invalid 500T grey reference")
    return runtime, scale


def _band(rgb, route, fit):
    if route != "native":
        rgb = rgb @ fit.astype("f").T
        if route == "round":
            rgb = rgb @ np.linalg.inv(fit).astype("f").T
    yield "sf_input", rgb
    yield "sf_mask", rgb < 0

    runtime, scale = model()
    if route == "fit":
        # The input is already linear AWG4. Let spektrafilm project it onto
        # film sensitivities with its normal chromaticity and exposure model.
        log_e = runtime.process(rgb, collect="log_e_film")
        layers = np.maximum(10.0**log_e - EPSILON, 0)
    else:
        # A proposed channel correspondence, not measured spectral power.
        # Keep signed noise until a physical layer exposure must be formed.
        layers = np.maximum(rgb, 0) * scale
        log_e = np.log10(layers + EPSILON)
    yield "sf_layers", layers

    negative = runtime.process(log_e, inject="log_e_film", collect="cmy_film")
    yield "sf_negative", negative
    positive = runtime.process(negative, inject="cmy_film", collect="cmy_print")
    yield "sf_print", positive
    linear = runtime.process(positive, inject="cmy_print", collect="rgb_out")
    yield "spektrafilm", np.maximum(linear, 0) ** (1 / 2.4)


def render(rgb, route, stage="spektrafilm", *, camera_fit=None):
    """Bound spectral scratch buffers. The caller supplies one shared RAW decode."""
    if route not in ("native", *COMPARISONS) or stage not in (*STAGES, "all"):
        raise ValueError("Unknown film route or inspection stage")
    if rgb.ndim != 3 or rgb.shape[-1] != 3 or not np.isfinite(rgb).all():
        raise ValueError("Expected finite linear sensor RGB")
    if camera_fit is None:
        from arriraw.pipeline import FIT

        camera_fit = FIT
    else:
        camera_fit = np.asarray(camera_fit, dtype=float)
        if (
            camera_fit.shape != (3, 3)
            or not np.isfinite(camera_fit).all()
            or np.linalg.cond(camera_fit) > 1000
        ):
            raise ValueError("Expected a finite and invertible camera-to-AWG4 matrix")
    names = tuple(STAGES) if stage == "all" else (stage,)
    outputs = {name: np.empty(rgb.shape, dtype="f") for name in names}
    rows = max(1, 100000 // rgb.shape[1])
    for y in range(0, len(rgb), rows):
        stripe = slice(y, y + rows)
        for name, a in _band(rgb[stripe], route, camera_fit):
            if name in outputs:
                outputs[name][stripe] = a
            if name == stage:
                break
    if not all(np.isfinite(a).all() for a in outputs.values()):
        raise ValueError("Nonfinite film response")
    return outputs


def monitor(a, name):
    """Fixed preview scales shared by A and B. Float EXRs keep native stage units."""
    if name in ("sf_negative", "sf_print"):
        return a / 4
    if name in ("sf_layers", "sf_input"):
        return np.maximum(a * (0.18 if name == "sf_layers" else 1), 0) ** (1 / 2.4)
    return a


def export_pair(folder, engine, options, comparison, stage):
    from arriraw.pipeline import FIT, float_exr

    if comparison not in COMPARISONS or stage not in (*STAGES, "all"):
        raise ValueError("Unknown paired export")
    if options["output"] != "spektrafilm":
        raise ValueError("Choose spektrafilm for a paired export")
    _, scale = model()
    rgb = engine.stage(options, "expose")
    folder.mkdir(mode=0o700)
    files = {}
    for route in ("native", comparison):
        for name, a in render(rgb, route, stage).items():
            key = route + "_" + name
            float_exr(folder / (key + ".exr"), a, key)
            files[key] = list(a.shape)
    receipt = {
        "settings": options,
        "metadata": engine.info,
        "files": files,
        "dark": engine.dark is not None,
        "flat": engine.flat is not None,
        "unit_calibration_applied": False,
        "comparison": comparison,
        "spektrafilm": {
            "version": version("spektrafilm"),
            "source_pin": REVISION,
            "negative": NEGATIVE,
            "print": PRINT,
            "spatial_effects": False,
            "fit_to_awg4": FIT.tolist(),
            "native_layer_gain": scale.ravel().tolist(),
            "display": "Rec.709 gamma 2.4",
            "stage": stage,
        },
    }
    (folder / "recipe.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return files


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if sys.argv[1:2] == ["--hub"]:
        del sys.argv[1]
        from arriraw.hub import main

        raise SystemExit(main())
    from arriraw.develop import main

    main(default_mode="spektrafilm")
