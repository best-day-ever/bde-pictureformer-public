"""Camera records, optional response models and the shared Pictureformer stages."""

import json
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

import numpy as np
import OpenEXR
from scipy.ndimage import uniform_filter

from src.model import STAGES, reference

from . import dyes, legacy, looks, p10, packed, sensor

# Training and held-out comparisons are reproducible with measure.py.
CARD = np.array([958.6787037, 2201.52453704, 1468.35833333])
FIT = np.array(
    [
        [0.98063227, -0.02073232, 0.01744190],
        [0.04615247, 1.06084032, -0.10916009],
        [0.05040014, -0.48018613, 1.46453593],
    ]
)
CHANNELS = ("R", "Gr", "Gb", "B")
PF = {
    stage.name: reference((stage,))
    for stage in STAGES
    if stage.name in ("Integrate", "Foot", "Finish")
}
STEPS = OrderedDict(
    [
        ("codes", "Photosite codes"),
        ("linear", "Expanded mosaic"),
        ("black", "Black subtraction"),
        ("calibration", "Calibrated sites"),
        ("reconstruct", "Reconstructed RGB"),
        ("balance", "White balance"),
        ("normalize", "Relative exposure"),
        ("response", "Filter response"),
        ("matrix", "Colour matrix"),
        ("inverse", "After inverse"),
        ("expose", "Exposed RGB"),
        ("scatter", "Bloom and halation"),
        ("local", "Local record mix"),
        ("integrate", "Mixed records"),
        ("foot", "Toe protection"),
        ("grain", "Grain exposure"),
        ("filtered", "Monochrome record"),
        ("picture", "Pictureformer 01"),
        ("ratio", "Hold ratios"),
        ("silver", "Silver print"),
        ("below_zero", "Below zero · RGB"),
        ("negative", "Negative density · CMY"),
        ("transmission", "Negative transmission"),
        ("print_light", "Print exposure"),
        ("print_density", "Print density · CMY"),
        ("retention", "Dyes + retained silver"),
        ("paper", "Paper transmission"),
        ("dye", "Dye print"),
        ("log", "LogC4"),
        ("reveal", "REVEAL SDR"),
        ("film", "500T → 2383"),
        ("reference_film", "Resolve + 500T → 2383"),
        ("reference", "Resolve LogC4"),
        ("reference_sdr", "Resolve + REVEAL"),
        ("error", "Absolute LogC4 error"),
    ]
)
# One schema for the local UI, saved recipes and command line validation.
# These timing buttons operate on the print only, preserving the developed negative.
_TIMING = {
    key: dyes.DEFAULTS[key]
    for key in (
        "printer",
        "print_ev",
        "flash",
        "print_slope",
        "print_max",
        "paper_black",
        "paper_white",
    )
}
PRINTS = {
    "Neutral": _TIMING,
    "Warm": {
        **_TIMING,
        "printer": [-0.16, 0, 0.18],
        "print_slope": 1.38,
        "paper_black": 0.003,
    },
    "Dense": {
        **_TIMING,
        "print_slope": 1.66,
        "print_max": 2.1,
        "flash": 0,
    },
    "Soft": {
        **_TIMING,
        "print_slope": 1.25,
        "flash": 0.006,
        "paper_black": 0.008,
        "paper_white": 0.94,
    },
}
EXPERIMENT = {
    "undo": 0,
    **{k: looks.DEFAULTS[k] for k in ("bloom", "halation", "spread", "knee")},
    **looks.NEW,
}
RANGES = {
    **dyes.RANGES,
    **looks.RANGES,
    "undo": (0, 1, 1),
    "bloom": (0, 0.45, 0.005),
    "halation": (0, 0.5, 0.005),
    "spread": (2, 160, 2),
    "knee": (-5, 6, 0.1),
    "ei": (25, 25600, 25),
    "kelvin": (2000, 11000, 10),
    "tint": (-16, 16, 0.1),
    "black": (-1024, 262143, 1, 4),
    "gain": (0.01, 16, 0.001, 4),
    "wb": (0.01, 16, 0.001, 3),
    "scale": (0.0001, 262143, 0.0001),
    "centers": (380, 780, 1, 3),
    "sigma": (5, 150, 1, 3),
    "matrix": (-8, 8, 0.001, 9),
    "ev": (-6, 6, 0.05),
    "mix": (0, 0.5, 0.005),
    "flight": (-1, 1, 0.01),
    "contrast": (0.7, 1.5, 0.01),
    "local": (-0.5, 0.5, 0.005),
    "radius": (1, 256, 1),
    "threshold": (-8, 8, 0.1),
}
BYPASS = (
    "black",
    "calibration",
    "reconstruct",
    "balance",
    "normalize",
    "response",
    "matrix",
    "expose",
    *looks.BYPASS,
)
OUTPUTS = (
    "picture",
    "ratio",
    "silver",
    "dye",
    "expose",
    "log",
    "reveal",
    "spektrafilm",
)


def is_alev4(info):
    """Only these inputs can use the ALEXA 35 fit and LogC4 references."""
    return info.get("coding") in (None, "packed13", "hde13")


def is_arri(info):
    return is_alev4(info) or info.get("coding") in legacy.CODINGS


def validate_source(info, opts):
    validate(opts)
    if not is_alev4(info) and opts["output"] in ("log", "reveal", "spektrafilm"):
        raise ValueError("This comparison requires ALEXA 35 ARRIRAW records")
    if not is_arri(info) and opts["ei"] != 800:
        raise ValueError("Use stops instead of ARRI exposure index for this source")


def defaults(info, mode="direct", reveal=False):
    if mode not in ("manual", "arri", "direct", "dye", "spektrafilm"):
        raise ValueError("Unknown starting point")
    if is_alev4(info):
        black = list(sensor.black_levels(info) or [256.0] * 4)
        scale = float(CARD[1])
        gains = (CARD[1] / CARD).tolist()
    else:
        if mode in ("arri", "spektrafilm"):
            raise ValueError("This mode requires ALEXA 35 ARRIRAW records")
        black = list(info["black_counts"])
        scale = (
            legacy.SCALE
            if info.get("coding") in legacy.CODINGS
            else info["white_counts"] - (black[1] + black[2]) / 2
        )
        gains = list(info["wb_gains"])
    fit = mode == "arri"
    return {
        **deepcopy(looks.DEFAULTS),
        "undo": 0,
        "ei": info.get("ei", 800)
        if fit or (info.get("coding") in legacy.CODINGS and mode != "manual")
        else 800,
        "kelvin": info.get("kelvin", 4920) if fit else 4920,
        "tint": info.get("tint", -1.0) if fit else -1.0,
        "black": black,
        "gain": [1.0] * 4,
        "method": "bilinear" if fit else "edge",
        "wb": gains if mode != "manual" else [1.0] * 3,
        "scale": scale,
        "centers": [610, 540, 460],
        "sigma": [38, 34, 32],
        "matrix": (FIT if fit else np.eye(3)).ravel().tolist(),
        "ev": 0.0,
        "bypass": ["response", "local", "scatter"] + ([] if fit else ["matrix"]),
        "output": ("reveal" if reveal else "log")
        if fit
        else (mode if mode in ("dye", "spektrafilm") else "picture"),
    }


def validate(opts):
    ranges = RANGES
    if not isinstance(opts, dict) or set(opts) != set(ranges) | {
        "bypass",
        "method",
        "output",
    }:
        raise ValueError("Incomplete or unexpected recipe fields")
    if (
        opts["method"] not in ("tile", "bilinear", "edge")
        or opts["output"] not in OUTPUTS
    ):
        raise ValueError("Invalid output or demosaic selection")
    if not isinstance(opts["bypass"], list) or any(
        x not in BYPASS for x in opts["bypass"]
    ):
        raise ValueError("Invalid bypass selection")
    for key, (lo, hi, _, *size) in ranges.items():
        values = opts[key] if size else [opts[key]]
        if not isinstance(values, list) or len(values) != (size or [1])[0]:
            raise ValueError(f"Incorrect number of values for {key}")
        if any(type(x) not in (int, float) or not lo <= x <= hi for x in values):
            raise ValueError(f"{key} must stay within [{lo}, {hi}]")

    if opts["output"] == "spektrafilm":
        skip = set(opts["bypass"])
        if not {"response", "matrix"} <= skip or opts["undo"]:
            raise ValueError(
                "Both film paths require the same untransformed camera records"
            )
        if skip & {"black", "balance", "normalize"}:
            raise ValueError(
                "Enable black subtraction, white balance and exposure scale"
            )
    if type(opts["stock"]) is not int:
        raise ValueError("Invalid negative stock")
    if opts["undo"] not in (0, 1):
        raise ValueError("Invalid inverse switch")
    if opts["undo"] and (
        "matrix" in opts["bypass"]
        or np.linalg.cond(np.reshape(opts["matrix"], (3, 3))) > 1000
    ):
        raise ValueError("The inverse requires an enabled, well-conditioned matrix")


def restore_recipe(settings):
    """Supply neutral controls only when upgrading a complete older schema."""
    additions = set(dyes.DEFAULTS) | set(EXPERIMENT)
    if isinstance(settings, dict) and not additions.intersection(settings):
        if not isinstance(settings.get("bypass"), list):
            raise ValueError("Invalid bypass selection")
        settings = {
            **deepcopy(dyes.DEFAULTS),
            **deepcopy(EXPERIMENT),
            **settings,
            "bypass": [*settings["bypass"], "scatter"],
        }
    elif isinstance(settings, dict):
        extra = {**looks.NEW, "stock": 0, "retention": 0.0}
        if not extra.keys() & settings.keys():
            settings = {**deepcopy(extra), **settings}
    validate(settings)
    return settings


def scatter(rgb, o, sampling):
    """Spread part of each positive record using two reflected box filters.

    Gate in linear light. Constant fields and the sum of each record are
    preserved. The warm component spreads more red than green or blue.
    """
    if not o["bloom"] and not o["halation"]:
        return rgb
    radius = max(1, round(o["spread"] / (2 * sampling)))
    weight = o["bloom"] + o["halation"] * np.array([1.0, 0.24, 0.06], dtype="f")
    signal = np.maximum(rgb, 0).mean(axis=-1)
    gate = signal / (signal + np.float32(0.18 * 2 ** o["knee"]))
    out = rgb.copy()
    for c in range(3):
        part = np.maximum(rgb[..., c], 0) * gate * weight[c]
        field = uniform_filter(part, 2 * radius + 1, mode="reflect")
        uniform_filter(field, 2 * radius + 1, output=field, mode="reflect")
        out[..., c] += field - part
    return out


def logc4(rgb):
    # ARRI LogC4 specification, section 4.1. Extend the tangent below zero code.
    return np.where(
        rgb < -0.01805699612,
        8.803033210332 * rgb + 0.158956336522,
        0.064795419634 * np.log2(np.maximum(2231.82630906769 * rgb + 64, 1e-8))
        - 0.295908392683,
    )


def illuminant(kelvin, tint):
    """Three point Planckian estimate relative to the calibration frame."""

    def light(k):
        exponent = 1.438776877e7 / (np.array([610.0, 540.0, 460.0]) * k)
        return 1 / np.expm1(exponent)

    ratios = light(4920) / light(kelvin)
    ratios /= ratios[1]
    ratios[1] *= 10 ** (-0.035 * (tint + 1))
    return ratios.astype("f")


def response_matrix(centers, sigma):
    """Project three triangular surrogate bands into Gaussian receptor curves.

    Knots are B=460, G=540 and R=610 nm. No measured ALEXA sensitivities.
    """
    wavelength = np.arange(380.0, 781.0)
    basis = np.stack(
        [np.interp(wavelength, [460, 540, 610], row) for row in np.eye(3)[::-1]], axis=1
    )
    weights = np.exp(
        -0.5
        * ((wavelength - np.asarray(centers)[:, None]) / np.asarray(sigma)[:, None])
        ** 2
    )
    return ((weights / weights.sum(1, keepdims=True)) @ basis).astype("f")


def local_mix(rgb, o, sampling=1):
    """Vary mix with signed log contrast and an exposure-dependent highlight gate."""
    if "local" in o["bypass"] or not o["local"]:
        return np.full(rgb.shape[:2], o["mix"], dtype="f")
    signal = np.sqrt(np.mean(np.maximum(rgb, 0) ** 2, axis=-1))
    stops = np.log2(np.maximum(signal, 1.0e-8) / 0.18)
    radius = max(1, round(o["radius"] / sampling))
    mean = uniform_filter(stops, 2 * radius + 1, mode="reflect")
    gate = 0.5 + 0.5 * np.tanh((stops - o["threshold"]) / 2)
    return np.clip(o["mix"] + o["local"] * gate * np.tanh((stops - mean) / 2), 0, 0.5)


# Shared across simultaneous conversions. Only independent point operations
# run in parallel, after spatial filtering. Keep small previews on the caller.
_BANDS = ThreadPoolExecutor(
    max_workers=min(4, os.cpu_count() or 1), thread_name_prefix="pictureformer"
)


def pf_stage(name, rgb, mix, opts):
    out = np.empty_like(rgb, dtype="f")
    rows = max(1, min(96, 200000 // rgb.shape[1]))

    def evaluate(i):
        band = slice(i, i + rows)
        out[band] = PF[name](
            rgb[band],
            pf_slope=opts["contrast"],
            pf_cross=mix[band],
            pf_bend=opts["flight"],
        )

    bands = range(0, len(rgb), rows)
    if rgb.shape[0] * rgb.shape[1] < 400000 or len(bands) < 2:
        for i in bands:
            evaluate(i)
    else:
        list(_BANDS.map(evaluate, bands))
    return out


def reduce_image(a, step):
    if step == 1:
        return a
    h, w = a.shape[:2]
    region = a[: h // step * step, : w // step * step]
    return region.reshape(h // step, step, w // step, step, *a.shape[2:]).mean(
        (1, 3), dtype="f"
    )


def float_exr(path, a, stage, *, header=None):
    if a.ndim == 2:
        data = {"Y": np.ascontiguousarray(a, dtype="f")}
    else:
        data = {"RGB": np.ascontiguousarray(a, dtype="f")}
    if not np.isfinite(next(iter(data.values()))).all():
        raise ValueError(f"Nonfinite values at {stage}")
    OpenEXR.File(
        {
            "compression": OpenEXR.ZIP_COMPRESSION,
            "comments": "Pictureformer / " + stage,
            **(header or {}),
        },
        data,
    ).write(str(path))


def reveal_processor(path):
    """Use only the project's verified Truelight table, provided explicitly."""
    from src.references import FILES

    return _lut(path, FILES["reveal"][1], "REVEAL")


def film_processor():
    """Load the companion spektrafilm 500T to 2383 table locally if shipped."""
    from src.references import SPEKTRAFILM_CUBE, SPEKTRAFILM_DIGEST

    path = Path(__file__).resolve().parents[1] / "docs" / SPEKTRAFILM_CUBE
    return _lut(path, SPEKTRAFILM_DIGEST, "spektrafilm") if path.is_file() else None


def _lut(path, digest, name):
    import PyOpenColorIO as ocio

    from src.references import verified_bytes

    verified_bytes(Path(path), digest, name)
    transform = ocio.FileTransform(
        src=str(Path(path).resolve()), interpolation=ocio.INTERP_TETRAHEDRAL
    )
    cpu = ocio.Config.CreateRaw().getProcessor(transform).getDefaultCPUProcessor()

    def apply(encoded):
        result = encoded.copy(order="C")
        cpu.applyRGB(result)
        return result

    return apply


class Developer:
    def __init__(
        self,
        codes,
        info,
        *,
        dark=None,
        flat=None,
        resolve=None,
        reveal=None,
        film=None,
        origin=(0, 0),
    ):
        self.ocio = None
        self.origin = origin
        self.film = film
        self.codes = codes
        self.info = info
        if not is_alev4(info) and any(x is not None for x in (resolve, reveal, film)):
            raise ValueError("LogC4 references require ALEXA 35 ARRIRAW input")
        if info.get("coding") == "rgb":
            if dark is not None or flat is not None:
                raise ValueError("Dark and flat maps require a mosaic")
            if codes.ndim != 3 or codes.shape[2] != 3 or not np.isfinite(codes).all():
                raise ValueError("Expected finite RGB samples")
        self._linear = None
        for a in (dark, flat):
            if a is not None and (a.shape != codes.shape or not np.isfinite(a).all()):
                raise ValueError("Calibration maps must be finite and match the mosaic")
        if flat is not None and np.min(flat) <= 0:
            raise ValueError("Flat correction multipliers must be positive")
        if resolve is not None and (
            resolve.shape != (*codes.shape, 3) or not np.isfinite(resolve).all()
        ):
            raise ValueError("Expected matching full-resolution LogC4 RGB reference")
        self.dark, self.flat, self.resolve, self.reveal = dark, flat, resolve, reveal
        self._cache = None

    @property
    def linear(self):
        coding = self.info.get("coding")
        if coding == "rgb":
            return None
        if self._linear is None:
            if coding == "cine_p10":
                self._linear = p10.expand(self.codes).astype("f")
            elif coding == "bayer":
                self._linear = self.codes.astype("f")
            else:
                self._linear = packed.linearize(self.codes).astype("f")
        return self._linear

    def _mosaic(self, o, preview, skip, requested):
        cfa = self.info["cfa"]
        method = "tile" if "reconstruct" in skip else o["method"]
        sampling = 2 if method == "tile" else 1
        step = (
            max(
                1,
                min(
                    self.codes.shape[0] // sampling,
                    self.codes.shape[1] // (1000 * sampling),
                ),
            )
            if preview
            else 1
        )
        key = (
            tuple(o["black"]),
            tuple(o["gain"]),
            method,
            step,
            "black" in skip,
            "calibration" in skip,
        )
        if (
            preview
            and requested is not None
            and requested not in ("codes", "linear", "black", "calibration")
            and self._cache is not None
            and self._cache[0] == key
        ):
            return self._cache[1], sampling, step
        # The four records stay distinct through calibration.
        yield "codes", self.codes
        linear = self.linear
        yield "linear", linear
        black = linear.copy()
        del linear
        if "black" not in skip:
            for a, v in zip(packed.split_planes(black, cfa).values(), o["black"]):
                a -= v
        yield "black", black
        calibrated = black
        del black
        if "calibration" not in skip and (
            self.dark is not None
            or self.flat is not None
            or any(v != 1 for v in o["gain"])
        ):
            calibrated = calibrated.copy()
            if self.dark is not None:
                calibrated -= self.dark
            if self.flat is not None:
                calibrated *= self.flat
            for a, v in zip(packed.split_planes(calibrated, cfa).values(), o["gain"]):
                a *= v
        yield "calibration", calibrated
        a = sensor.demosaic(packed.split_planes(calibrated, cfa), cfa, method)
        a = reduce_image(a, step)
        if preview:
            self._cache = (key, a)
        return a, sampling, step

    def taps(self, o, preview=False, requested=None):
        validate_source(self.info, o)
        skip = set(o["bypass"])
        if self.info.get("coding") == "rgb":
            sampling = 1
            step = (
                max(1, min(self.codes.shape[0], self.codes.shape[1] // 1000))
                if preview
                else 1
            )
            key = (step,)
            if (
                preview
                and requested is not None
                and self._cache is not None
                and self._cache[0] == key
            ):
                a = self._cache[1]
            else:
                a = reduce_image(self.codes, step)
                if preview:
                    self._cache = (key, a)
        else:
            a, sampling, step = yield from self._mosaic(o, preview, skip, requested)
        yield "reconstruct", a
        if "balance" not in skip:
            gains = np.array(o["wb"], dtype="f") * illuminant(o["kelvin"], o["tint"])
            if not np.all(gains == 1):
                a = a * gains
        yield "balance", a
        if "normalize" not in skip and o["scale"] != 1:
            a = a / np.float32(o["scale"])
        yield "normalize", a
        if "response" not in skip:
            a = a @ response_matrix(o["centers"], o["sigma"]).T
        yield "response", a
        if "matrix" not in skip:
            a = a @ np.array(o["matrix"], dtype="f").reshape(3, 3).T
        yield "matrix", a
        if o["undo"]:
            a = a @ np.linalg.inv(np.reshape(o["matrix"], (3, 3))).astype("f").T
            yield "inverse", a
        if "expose" not in skip and (o["ev"] or o["ei"] != 800):
            a = a * np.float32(2 ** o["ev"] * o["ei"] / 800)
        yield "expose", a
        if self.ocio and requested in ("ocio", "all"):
            yield "ocio", self.ocio.apply(a, o)
        # The ARRI-style and creative branches both start here. Never cascade their displays.
        if o["output"] in ("log", "reveal"):
            log = logc4(a)
            yield "log", log
            # The film reference expects AWG4 LogC4. Keep it separate from
            # the editable native path and never silently insert a matrix.
            if (
                self.film is not None
                and requested == "film"
                and "matrix" not in skip
                and not o["undo"]
            ):
                yield "film", self.film(log)
            if self.resolve is not None:
                ref = reduce_image(self.resolve, step * sampling)
                yield "reference", ref
                if self.film is not None and requested == "reference_film":
                    yield "reference_film", self.film(ref)
                if step == 1:
                    yield "error", np.abs(log - ref)
                if self.reveal is not None:
                    yield "reference_sdr", self.reveal(ref)
                del ref
            if self.reveal is not None:
                yield "reveal", self.reveal(log)
            if step > 1 and self.resolve is not None:
                # Defer the full-size comparison until requested. Log of mean
                # RGB differs from mean LogC4. Reduce after absolute difference.
                yield "error", reduce_image(self.stage(o, "error"), step)
            return
        # The paired model branches from this exact decode in film_layers.py.
        if o["output"] in ("expose", "spektrafilm"):
            return
        yield from self.form(o, a, sampling * step)

    def form(self, o, a, sampling):
        """Begin at exposed linear records. Both the viewer and look strip use this path."""
        skip = set(o["bypass"])
        if o["output"] == "dye":
            yield "below_zero", (a < 0).astype("f")
        if "scatter" not in skip:
            a = scatter(a, o, sampling)
            yield "scatter", a
        mix = local_mix(a, o, sampling)
        yield "local", mix
        if "integrate" not in skip:
            a = pf_stage("Integrate", a, mix, o)
        yield "integrate", a
        if "foot" not in skip:
            a = pf_stage("Foot", a, mix, o)
        yield "foot", a
        if o["grain"] and "grain" not in skip:
            a = looks.grain(a, o, sampling, self.origin, self.info.get("frame", 0))
            yield "grain", a
        if o["output"] == "dye":
            yield from dyes.taps(a, o)
            return
        if o["output"] == "silver" and "silver" not in skip:
            weights = np.array(o["filter"], dtype=float)
            if weights.any():
                weights /= weights.sum()
            mono = a @ weights.astype("f")
            yield "filtered", mono
            a = np.repeat(mono[..., None], 3, axis=-1)
        if "picture" not in skip:
            a = np.maximum(a, 0)
            if o["output"] == "ratio":
                peak = a.max(axis=-1, keepdims=True)
                ratios = np.divide(a, peak, out=np.zeros_like(a), where=peak > 0)
                brightness = pf_stage("Finish", np.broadcast_to(peak, a.shape), mix, o)
                a = brightness * np.power(ratios, 1 / 2.4)
            else:
                a = pf_stage("Finish", a, mix, o)
                if o["output"] == "silver" and "silver" not in skip:
                    a = looks.toned(a, o)
        yield o["output"], a

    def stage(self, o, name, preview=False):
        for key, image in self.taps(o, preview, requested=name):
            if name == key:
                return image
        raise ValueError(f"{name} unavailable for this output or missing its reference")

    def export(self, folder, o, stage="all", *, comparison="fit"):
        validate_source(self.info, o)
        if self.ocio:
            self.ocio.check(o)
        if o["output"] == "spektrafilm":
            from .film_layers import export_pair

            return export_pair(Path(folder), self, o, comparison, stage)
        if o["output"] == "reveal" and self.reveal is None:
            raise ValueError("Missing REVEAL table")
        folder = Path(folder)
        if folder.exists():
            raise FileExistsError(f"Output directory exists: {folder}")
        files = {}
        for name, a in self.taps(o, requested=stage):
            if name.startswith("reference") and stage != name:
                continue
            if stage == "all" or name == stage:
                if not files:
                    folder.mkdir(mode=0o700)
                float_exr(
                    folder / (name + ".exr"),
                    a,
                    name,
                    header=self.ocio.header() if name == "ocio" else None,
                )
                files[name] = list(a.shape)
                if name == "calibration":
                    fields = {
                        "sensor." + k: np.ascontiguousarray(v)
                        for k, v in packed.split_planes(a, self.info["cfa"]).items()
                    }
                    OpenEXR.File({"cfa": self.info["cfa"]}, fields).write(
                        str(folder / "planes.exr")
                    )
                    files["planes"] = [a.shape[0] // 2, a.shape[1] // 2, 4]
                if stage != "all":
                    break
        if not files:
            raise ValueError("Unavailable export stage")
        receipt = {
            "settings": o,
            "metadata": self.info,
            "files": files,
            "dark": self.dark is not None,
            "flat": self.flat is not None,
            "unit_calibration_applied": False,
        }
        if self.ocio:
            receipt["ocio"] = self.ocio.receipt
        (folder / "recipe.json").write_text(json.dumps(receipt, indent=2) + "\n")
        return files
