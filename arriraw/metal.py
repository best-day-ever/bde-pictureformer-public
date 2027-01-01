"""Optional Metal acceleration for local monitor previews. No change to floating-point exports."""

import ctypes as ct
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from threading import RLock

import numpy as np

from src.model import STAGES, program

from . import dyes, hde, packed, stocks
from . import pipeline as pipe
from .playback import Reconstruction

# Ordered like Developer.taps through expose. Later stages are independent branches.
STEPS = [
    "reconstruct",
    "balance",
    "normalize",
    "response",
    "matrix",
    "inverse",
    "expose",
    "log",
    "below_zero",
    "scatter",
    "local",
    "integrate",
    "foot",
    "grain",
    "filtered",
    "negative",
    "transmission",
    "print_light",
    "print_density",
    "retention",
    "paper",
    "picture",
    "ratio",
    "silver",
    "dye",
]
SCALARS = [
    "w",
    "h",
    "width",
    "height",
    "step",
    "tile",
    "edge",
    "red",
    "stage",
    "output",
    "scale",
    "responseOn",
    "matrixOn",
    "undo",
    "exposure",
    "knee",
    "threshold",
    "share",
    "localAmount",
    "integrate",
    "foot",
    "grain",
    "frequency",
    "frameLo",
    "frameHi",
    "contrast",
    "flight",
    "picture",
    "silver",
    "shadows",
    "lights",
    "stock",
    "neg_slope",
    "neg_max",
    "coupling",
    "overlap",
    "flash",
    "print_slope",
    "print_max",
    "retention",
    "paper_black",
    "paper_white",
    "units",
    "gamma",
]
VECTORS = ["wb", "weight", "filter", "dyeGain", "printer"]
ARRAYS = {
    "black": 4,
    "gain": 4,
    "response": 9,
    "matrix": 9,
    "inverse": 9,
    "absorption": 48,
    "bands": 48,
}
_LOCK = RLock()


def _shader():
    # Keep one field ordering for the Python float vector and Metal struct.
    source = ["#include <metal_stdlib>", "using namespace metal;", "struct Controls {"]
    source.extend(f"float {k};" for k in SCALARS)
    source.extend(f"packed_float3 {k};" for k in VECTORS)
    source.extend(f"float {k}[{size}];" for k, size in ARRAYS.items())
    source.append("};")
    source.extend(f"constant int S_{k} = {i};" for i, k in enumerate(STEPS))
    # Reuse the repository's scalar graph, including its toe and contrast pivot.
    for stage in STAGES:
        if stage.name not in pipe.PF:
            continue
        lines, result = program("dctl", (stage,))
        source.append(
            f"""
inline float3 {stage.name}(float3 x, float pf_cross, constant Controls &p) {{
    float r=x.r, g=x.g, b=x.b, pf_bend=p.flight, pf_slope=p.contrast, pf_view=0;
    {lines}
    return float3({result});
}}""".replace("_fmaxf(", "max(")
            .replace("_sqrtf(", "sqrt(")
            .replace("_powf(", "pow(")
        )
    source.append(Path(__file__).with_name("preview.metal").read_text())
    return "\n".join(source).encode()


class Buffer(ct.Structure):
    _fields_ = [
        ("size", ct.c_size_t),
        ("src", ct.c_void_p),
        ("dest", ct.c_void_p),
    ]


class Pass(ct.Structure):
    _fields_ = [
        ("name", ct.c_char_p),
        ("w", ct.c_uint),
        ("h", ct.c_uint),
        ("radius", ct.c_int),
    ]


@cache
def backend():
    if sys.platform != "darwin":
        return None, "CPU"
    try:
        if bundle := getattr(sys, "_pictureformer", None):
            path = Path(bundle) / "Frameworks" / "bridge.dylib"
            lib = ct.CDLL(str(path))
        else:
            with tempfile.TemporaryDirectory(
                prefix="pictureformer-metal-"
            ) as directory:
                path = Path(directory) / "bridge.dylib"
                subprocess.run(
                    [
                        "/usr/bin/xcrun",
                        "clang++",
                        "-std=c++17",
                        "-dynamiclib",
                        "-O3",
                        "-fobjc-arc",
                        "-framework",
                        "Metal",
                        "-framework",
                        "Foundation",
                        str(Path(__file__).with_suffix(".mm")),
                        "-o",
                        str(path),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=45,
                )
                lib = ct.CDLL(str(path))
        lib.prepare.argtypes = [ct.c_char_p, ct.c_char_p]
        lib.run.argtypes = [
            ct.POINTER(Buffer),
            ct.POINTER(Pass),
            ct.c_uint,
            ct.c_char_p,
        ]
        lib.unpackRows.argtypes = [
            ct.c_char_p,
            ct.c_size_t,
            ct.c_void_p,
            ct.c_uint32,
            ct.c_uint32,
            ct.c_int,
            ct.c_int,
            ct.c_void_p,
        ]
        lib.releaseBuffers.argtypes = []
        lib.releaseBuffers.restype = None
        message = ct.create_string_buffer(1024)
        if not lib.prepare(_shader(), message):
            raise RuntimeError(message.value.decode())
        return lib, message.value.decode()
    except (OSError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
        print(
            "Metal preview unavailable:",
            getattr(error, "stderr", None) or error,
            file=sys.stderr,
        )
        return None, "CPU"


def _rows(payload, offset, w, h, bits, interleave):
    if sys.platform != "darwin" or w * h > 32_000_000:
        return None
    lib, _ = backend()
    if not lib:
        return None
    starts = np.empty(4 * h + 1, dtype=np.uintp)
    for i in range(4 * h):
        starts[i] = offset
        if offset + 8 > len(payload):
            return None
        header = int.from_bytes(payload[offset : offset + 8], "big")
        if i == 0:
            initial = (header >> 32) & 65535
        if (
            header >> 48 != 0x524F
            or (header >> 32) & 65535 != (initial + i) & 65535
            or any((header & mask).bit_count() & 1 for mask in hde._PARITY_MASKS)
        ):
            return None
        offset += 8 + ((header >> 8) & 0xFFFFFF)
    if offset != len(payload):
        return None
    starts[-1] = offset
    out = np.empty((2 * h, 2 * w), np.uint16)
    if lib.unpackRows(
        payload,
        len(payload),
        starts.ctypes.data,
        w,
        h,
        bits,
        interleave,
        out.ctypes.data,
    ):
        return out
    return None


@contextmanager
def accelerated():
    token = hde._accelerator.set(_rows)
    try:
        yield
    finally:
        hde._accelerator.reset(token)


def supported(engine):
    info = engine.info
    if sys.platform != "darwin" or engine.flat is not None or engine.dark is not None:
        return False
    if engine.codes.ndim != 2 or any(n % 2 or n < 2 for n in engine.codes.shape):
        return False
    if not engine.codes.flags.c_contiguous:
        return False
    return (
        info.get("coding") in ("packed13", "hde13") and engine.codes.dtype == np.uint16
    )


def _parameters(engine, o, name, step, sampling):
    skip = set(o["bypass"])
    active = lambda k: k not in skip
    h, w = engine.shape if isinstance(engine, Reconstruction) else engine.codes.shape
    scale = step * sampling
    gain = 1 if scale <= 2 else min(1, o["size"] / scale)
    seed = (engine.info.get("frame", 0) * 2654435761 + 937) & 0xFFFFFFFF
    weights = np.array(o["filter"], dtype=float)
    if weights.any():
        weights /= weights.sum()
    units = 1
    gamma = True
    if name in ("negative", "retention", "print_density"):
        units = o["neg_max" if name == "negative" else "print_max"]
        gamma = False
    elif name == "local":
        units = 0.5
        gamma = False
    elif name in ("below_zero", "dye", "log") or (
        name in ("picture", "ratio", "silver") and active("picture")
    ):
        gamma = False
    elif name not in ("paper", "transmission", "print_light") and (
        name in ("reconstruct", "balance") or not active("normalize")
    ):
        units = o["scale"]
    # Grain and local functions operate at the effective preview sampling rate.
    v = dict(o)
    v.update(
        w=w,
        h=h,
        width=w // scale,
        height=h // scale,
        step=step,
        tile=sampling == 2,
        edge=o["method"] == "edge",
        red=packed._bayer_grid(engine.info["cfa"])[0],
        stage=STEPS.index(name),
        output=STEPS.index(o["output"]) if o["output"] in STEPS else -1,
        black=o["black"] if active("black") else np.zeros(4),
        gain=o["gain"] if active("calibration") else np.ones(4),
        wb=np.array(o["wb"], dtype="f") * pipe.illuminant(o["kelvin"], o["tint"])
        if active("balance")
        else np.ones(3),
        scale=o["scale"] if active("normalize") else 1,
        responseOn=active("response"),
        matrixOn=active("matrix"),
        response=pipe.response_matrix(o["centers"], o["sigma"])
        if active("response")
        else np.eye(3),
        inverse=np.linalg.inv(np.reshape(o["matrix"], (3, 3)))
        if o["undo"]
        else np.eye(3),
        exposure=2 ** o["ev"] * o["ei"] / 800 if active("expose") else 1,
        knee=0.18 * 2 ** o["knee"],
        weight=o["bloom"] + o["halation"] * np.array([1, 0.24, 0.06]),
        share=o["mix"],
        localAmount=o["local"]
        if active("local")
        and name not in ("log", "below_zero", "scatter")
        and STEPS.index(name) > 6
        else 0,
        integrate=active("integrate"),
        foot=active("foot"),
        grain=o["grain"] * gain if active("grain") else 0,
        frequency=scale / o["size"],
        frameLo=seed & 65535,
        frameHi=seed >> 16,
        picture=active("picture"),
        silver=o["output"] == "silver" and active("silver"),
        filter=weights,
        overlap=active("dyes"),
        dyeGain=o["dye_gain"] if active("dyes") else np.ones(3),
        absorption=dyes.absorption_curves(o) * np.float32(-np.log(10)),
        bands=dyes.RGB_BANDS,
        printer=np.exp2(np.array(o["printer"], dtype="f") + o["print_ev"])
        if active("printer")
        else np.ones(3),
        flash=o["flash"] if active("printer") else 0,
        retention=o["retention"] if active("retention") else 0,
        units=units,
        gamma=gamma,
    )
    data = np.concatenate(
        [np.asarray(v[k], dtype="f").ravel() for k in [*SCALARS, *VECTORS, *ARRAYS]]
    )
    if len(data) != len(SCALARS) + 3 * len(VECTORS) + sum(ARRAYS.values()):
        raise ValueError("Invalid Metal parameter layout")
    return v, data


@cache
def _lookup(stock):
    if stock:
        return stocks._curves(stock)[1].astype("f").ravel()
    return np.zeros(1, dtype="f")


def _valid(o, name):
    skip = set(o["bypass"])
    if name not in STEPS or o["output"] == "spektrafilm":
        return False
    if name == "inverse":
        return bool(o["undo"])
    if STEPS.index(name) <= STEPS.index("expose"):
        return True
    if o["output"] in ("log", "reveal", "expose"):
        return name == "log" and o["output"] != "expose"
    if name in ("picture", "ratio", "silver", "dye"):
        return name == o["output"]
    if name == "filtered":
        return o["output"] == "silver" and "silver" not in skip
    if name == "grain":
        return o["grain"] and "grain" not in skip
    if name == "scatter":
        return "scatter" not in skip
    if name in ("integrate", "foot", "local"):
        return True
    return o["output"] == "dye" and (
        name != "retention" or (o["retention"] and "retention" not in skip)
    )


def reconstruction_key(o, name):
    """The source layout is fixed. These controls affect the signed pre-WB monitor RGB."""
    if not _valid(o, name):
        return ()
    bypass = o["bypass"]
    return (
        "Metal",
        "tile" if "reconstruct" in bypass else o["method"],
        (0,) * 4 if "black" in bypass else tuple(o["black"]),
        (1,) * 4 if "calibration" in bypass else tuple(o["gain"]),
    )


def render(engine, o, name):
    """Return signed preview values and a lossless, top-down BGRA monitor raster."""
    lib, _ = backend()
    proxy = isinstance(engine, Reconstruction)
    if not lib or (not proxy and not supported(engine)) or not _valid(o, name):
        return None
    pipe.validate_source(engine.info, o)
    raw = None if proxy else engine.codes
    h, w = engine.shape if proxy else raw.shape
    method = "tile" if "reconstruct" in o["bypass"] else o["method"]
    sampling = 2 if method == "tile" else 1
    step = max(1, min(h // sampling, w // (1000 * sampling)))
    scale = step * sampling
    width, height = w // scale, h // scale
    params, controls = _parameters(engine, o, name, step, sampling)
    cache_key = reconstruction_key(o, name)
    cached = (engine.key, engine.pixels) if proxy else engine._cache
    hit = cached is not None and cached[0] == cache_key
    if proxy and not hit:
        return None
    rgb = cached[1] if hit else np.empty((height, width, 3), "f")
    if (
        rgb.shape != (height, width, 3)
        or rgb.dtype != np.float32
        or not rgb.flags.c_contiguous
    ):
        raise ValueError("Invalid cached reconstruction")
    curves = _lookup(o["stock"])
    values = np.empty_like(rgb)
    rgba = np.empty((height, width, 4), "u1")
    buffers = (Buffer * 12)()
    buffers[0] = Buffer(controls.nbytes, controls.ctypes.data, None)
    passes = []
    if not hit:
        buffers[1] = Buffer(raw.nbytes, raw.ctypes.data, None)
        buffers[3] = Buffer(w * h * 4, None, None)
        passes.append(Pass(b"expandARRI", w, h, 0))
        passes.append(Pass(b"reduceSensor", width, height, 0))
    buffers[4] = Buffer(
        rgb.nbytes, rgb.ctypes.data if hit else None, None if hit else rgb.ctypes.data
    )
    buffers[5] = Buffer(values.nbytes, None, values.ctypes.data)
    buffers[6] = Buffer(rgba.nbytes, None, rgba.ctypes.data)
    buffers[7] = Buffer(curves.nbytes, curves.ctypes.data, None)
    buffers[8] = Buffer(rgb.nbytes, None, None)
    buffers[9] = Buffer(rgb.nbytes, None, None)

    def dispatch(k, radius=0):
        passes.append(Pass(k, width, height, radius))

    def blur(radius):
        buffers[10] = Buffer(rgb.nbytes, None, None)
        for k in (b"boxX", b"boxY"):
            dispatch(k, max(1, round(radius)))

    dispatch(b"exposure")
    if (
        params["stage"] >= STEPS.index("scatter")
        and "scatter" not in o["bypass"]
        and (o["bloom"] or o["halation"])
    ):
        dispatch(b"scatterStart")
        for _ in range(2):
            blur(o["spread"] / (2 * scale))
        dispatch(b"scatterEnd")
    if params["localAmount"]:
        dispatch(b"contrastStart")
        blur(o["radius"] / scale)
    dispatch(b"formImage")
    message = ct.create_string_buffer(1024)
    with _LOCK:
        if not lib.run(buffers, (Pass * len(passes))(*passes), len(passes), message):
            raise RuntimeError(message.value.decode())
    if not proxy:
        engine._cache = cache_key, rgb
    if name in ("local", "filtered"):
        values = values[..., 0]
    return values, rgba, hit


def bitmap(rgba):
    h, w = rgba.shape[:2]
    return (
        struct.pack(
            "<2sIHHIIiiHHIIiiII",
            b"BM",
            54 + rgba.nbytes,
            0,
            0,
            54,
            40,
            w,
            -h,
            1,
            32,
            0,
            rgba.nbytes,
            0,
            0,
            0,
            0,
        )
        + rgba.tobytes()
    )


def try_render(engine, o, name):
    try:
        fast = render(engine, o, name)
        if fast is not None and np.isfinite(fast[0]).all():
            return fast
    except RuntimeError as exc:
        print(f"Metal preview failed, using CPU: {exc}", file=sys.stderr)
    return None


def release():
    with _LOCK:
        lib, _ = backend()
        if lib:
            lib.releaseBuffers()
