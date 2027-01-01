# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "OpenEXR>=3.3,<4", "pillow>=10", "scipy>=1.11", "opencolorio>=2.5,<3", "rawpy==0.28.0"]
# ///
"""Open a camera RAW, DNG sequence or linear RGB frame in the local Pictureformer developer or export one frame."""

import argparse
import base64
import json
import secrets
import sys
import webbrowser
from contextlib import nullcontext
from copy import copy
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from arriraw import (
    dyes,
    film_layers,
    inputs,
    legacy,
    looks,
    metal,
    playback,
    sensor,
    sources,
    stocks,
)
from arriraw import pipeline as pipe


def _detail_bounds(engine, center, zoom):
    h, w = engine.codes.shape[:2]
    if type(zoom) not in (int, float) or not 1 <= zoom <= 64:
        raise ValueError("Invalid preview magnification")
    if len(center) != 2 or not all(0 <= v <= 1 for v in center):
        raise ValueError("Invalid crop centre")

    def bounds(n, pos):
        size = min(n, max(2, int(n / (2 * zoom)) * 2))
        start = min(n - size, max(0, int(n * pos - size / 2) // 2 * 2))
        return start, start + size

    y, b = bounds(h, center[0])
    x, r = bounds(w, center[1])
    return x, y, r - x, b - y


def detail(engine, options, name, center, zoom=16):
    """Magnify a sensor crop, retaining neighbours for interpolation and local contrast."""
    x, y, width, height = _detail_bounds(engine, center, zoom)
    r, b = x + width, y + height
    halo = options["spread"] if "scatter" not in options["bypass"] else 0
    pad = 2 * (int(options["radius"]) + int(halo) + 6)
    top, left = max(0, y - pad), max(0, x - pad)

    def region(a):
        return None if a is None else a[top : b + pad, left : r + pad]

    crop = pipe.Developer(
        region(engine.codes),
        engine.info,
        dark=region(engine.dark),
        flat=region(engine.flat),
        resolve=region(engine.resolve),
        reveal=engine.reveal,
        film=engine.film,
        origin=(top, left),
    )
    crop.ocio = engine.ocio
    a = crop.stage(options, name)
    step = crop.codes.shape[0] // a.shape[0]
    region_rgb = a[
        (y - top) // step : (b - top) // step, (x - left) // step : (r - left) // step
    ]
    # Bound monitor traffic even for a shallow zoom on an 8K source.
    reduction = max(1, int(np.ceil(max(region_rgb.shape[:2]) / 2048)))
    return pipe.reduce_image(region_rgb, min(*region_rgb.shape[:2], reduction))


def preview(engine, options, name, center=None, zoom=16):
    """Preview-only mapping, leaving numerical outputs untouched."""
    a = (
        engine.stage(options, name, preview=True)
        if center is None
        else detail(engine, options, name, center, zoom)
    )
    lo, hi = float(np.min(a)), float(np.max(a))
    if a.ndim == 2 and name not in ("local", "filtered"):
        step = max(1, min(a.shape[0], a.shape[1] // 1000))
        a = pipe.reduce_image(a, step)
    if name == "ocio":
        view = engine.ocio.preview(a)
    elif name == "codes":
        view = a / float(
            engine.info.get("code_max")
            or engine.info.get("white_counts")
            or engine.info.get("max_al")
            or 5119
        )
    elif name in ("negative", "print_density", "retention"):
        # Density is stored in C/M/Y order. Preview as three data planes.
        view = a / options["neg_max" if name == "negative" else "print_max"]
    elif name in ("paper", "transmission", "print_light"):
        view = np.maximum(a, 0) ** (1 / 2.4)
    elif name == "error":
        view = a * 20
    elif name == "local":
        view = a * 2
    elif name in (
        "below_zero",
        "dye",
        "log",
        "reveal",
        "reference",
        "reference_sdr",
        "film",
        "reference_film",
    ) or (
        name in ("picture", "ratio", "silver") and "picture" not in options["bypass"]
    ):
        view = a
    else:
        units = (
            options["scale"]
            if name in ("linear", "black", "calibration", "reconstruct", "balance")
            or "normalize" in options["bypass"]
            else 1.0
        )
        view = np.maximum(a / units, 0) ** (1 / 2.4)
    if not np.isfinite(view).all():
        raise ValueError("Invalid preview values")
    return png(view), lo, hi


def png(view):
    buf = BytesIO()
    Image.fromarray(np.rint(np.clip(view, 0, 1) * 255).astype("uint8")).save(
        buf, format="PNG", compress_level=1
    )
    return buf.getvalue()


def paired_preview(engine, options, stage, comparison, center=None, zoom=16):
    """Render two routes from one signed, exposed RAW reconstruction."""
    if options["output"] != "spektrafilm" or not film_layers.available():
        raise ValueError(film_layers.INSTALL)
    if comparison not in film_layers.COMPARISONS or stage not in film_layers.STAGES:
        raise ValueError("Unknown film comparison or stage")
    rgb = (
        engine.stage(options, "expose", preview=True)
        if center is None
        else detail(engine, options, "expose", center, zoom)
    )
    a, b = (
        film_layers.render(rgb, route, stage)[stage] for route in ("native", comparison)
    )
    diff = np.abs(a - b)

    def image(values):
        return base64.b64encode(png(film_layers.monitor(values, stage))).decode("ascii")

    return {
        "native": image(a),
        "other": image(b),
        "mae": float(diff.mean(dtype=float)),
        "peak": float(diff.max()),
    }


def thumbnails(engine, o, gpu=False):
    """Render a single column of local contact prints from the current RAW settings."""
    fast = metal.try_render(engine, o, "expose") if gpu else None
    a = fast[0] if fast is not None else engine.stage(o, "expose", preview=True)
    step = max(1, int(np.ceil(max(a.shape[:2]) / 176)))
    a = pipe.reduce_image(a, min(step, *a.shape[:2]))
    sampling = engine.codes.shape[1] / a.shape[1]
    frames = []
    for key in looks.PRESETS:
        settings = looks.apply(o, key)
        for stage, view in engine.form(settings, a, sampling):
            if stage == settings["output"]:
                frames.append(view)
                break
    return png(np.concatenate(frames))


def neutral_patch(engine, options, point):
    """Put the chosen grey at 18% after EI, leaving the artistic stop trim intact."""
    a = engine.stage(options, "reconstruct", preview=True)
    y, x = [int(v * d) for v, d in zip(point, a.shape[:2])]
    if not (0 <= y < a.shape[0] and 0 <= x < a.shape[1]):
        raise ValueError("Outside image")
    avg = a[max(0, y - 3) : y + 4, max(0, x - 3) : x + 4].mean((0, 1))
    if avg.min() <= 0:
        raise ValueError("Choose a brighter grey patch")
    gain = 1 if "expose" in options["bypass"] else options["ei"] / 800
    patch = {
        "wb": (avg[1] / avg).tolist(),
        "scale": float(avg[1]) * gain / 0.18,
        "kelvin": 4920,
        "tint": -1,
    }
    pipe.validate({**options, **patch})
    return patch


def config(engine, initial):
    arri = pipe.is_alev4(engine.info)
    classic = engine.info.get("coding") in legacy.CODINGS
    rgb = engine.info.get("coding") == "rgb"
    labels = {**pipe.STEPS, **film_layers.STAGES}
    if not arri:
        labels = {
            k: v
            for k, v in labels.items()
            if k not in film_layers.STAGES
            and k
            not in (
                "log",
                "reveal",
                "reference",
                "reference_sdr",
                "error",
                "reference_film",
                "film",
            )
        }
        if rgb:
            for k in ("codes", "linear", "black", "calibration"):
                del labels[k]
            labels["reconstruct"] = "Source RGB"
        else:
            labels["linear"] = "Linear mosaic counts"
    if classic:
        labels["codes"] = "ARRIRAW · 12-bit AL codes"
        labels["linear"] = "ARRIRAW · 16-bit linear Bayer"
    if engine.info.get("coding") == "cine_p10":
        labels["codes"] = "Phantom · P10 codes"
        labels["linear"] = "Phantom · 12-bit linear Bayer"
    if engine.ocio:
        labels["ocio"] = "OCIO output"
    ranges = dict(pipe.RANGES)
    return {
        "ocio": {**engine.ocio.plan.catalog, "route": engine.ocio.receipt}
        if engine.ocio
        else None,
        "isARRI": arri,
        "isLegacyARRI": classic,
        "isRGB": rgb,
        "info": engine.info,
        "presets": {
            m: pipe.defaults(engine.info, m, engine.reveal is not None)
            for m in ("direct", "manual", "arri", "dye", "spektrafilm")
            if arri or m not in ("arri", "spektrafilm")
        },
        "initial": initial,
        "ranges": ranges,
        "prints": pipe.PRINTS,
        "stocks": stocks.NAMES,
        "looks": looks.PRESETS,
        "creativeBypass": looks.BYPASS,
        "fit": pipe.FIT.ravel().tolist() if arri else None,
        "labels": labels,
        "hasSpektrafilm": arri and film_layers.available(),
        "bypass": pipe.BYPASS,
        "hasResolve": engine.resolve is not None,
        "hasLut": engine.reveal is not None,
        "hasFilm": engine.film is not None,
        "dark": engine.dark is not None,
        "flat": engine.flat is not None,
    }


def add_playback(parser):
    parser.add_argument(
        "--cache-mb",
        type=int,
        default=None,
        help="Local frame and preview cache in MiB (16–32768, auto by default)",
    )
    parser.add_argument(
        "--fps", type=float, default=24.0, help="Initial playback rate, 1–120 fps"
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="Decode an indexed sequence or clip on every pass without retaining frames",
    )
    parser.add_argument(
        "--renderer",
        choices=("auto", "cpu"),
        default="auto",
        help="Use Metal when available or force the reference CPU path",
    )


def _active(engine, req):
    if not engine.ocio:
        return engine
    active = copy(engine)
    if req["stage"] != "ocio" and not engine.ocio.available(req["options"]):
        active.ocio = None
    elif "ocio" in req:
        active.ocio = engine.ocio.select(**req["ocio"])
    return active


def _render(engine, action, req):
    name, options = req["stage"], req["options"]
    center, zoom = req.get("center"), req.get("zoom", 16)
    info = engine.info
    headers = {
        "X-Frame-Info": json.dumps(
            {
                key: info.get(key)
                for key in (
                    "frame",
                    "sequence_number",
                    "sequence_offset",
                    "ei",
                    "kelvin",
                    "tint",
                    "black_al",
                    "max_al",
                    "texture",
                    "sensor",
                    "orientation",
                    "first_image_no",
                    "capture_fps",
                    "shutter_ns",
                    "cfa_source",
                    "code_max",
                    "white_counts",
                    "black_counts",
                    "notes",
                    "decoder",
                )
            },
            allow_nan=False,
        )
    }
    if action == "pair":
        data = paired_preview(engine, options, name, req["comparison"], center, zoom)
        return json.dumps(data, allow_nan=False).encode(), headers
    fast = (
        metal.try_render(engine, options, name)
        if center is None and req.get("metal") is True
        else None
    )
    if isinstance(engine, playback.Reconstruction) and fast is None:
        return None
    active = _active(engine, req) if name == "ocio" else engine
    if fast is None:
        pixels, lo, hi = preview(active, options, name, center, zoom)
    else:
        values, rgba, reused = fast
        lo, hi = float(values.min()), float(values.max())
        if req.get("dials") is True and name in (
            "picture",
            "ratio",
            "silver",
            "expose",
        ):
            rgb = (
                engine.pixels
                if isinstance(engine, playback.Reconstruction)
                else engine._cache[1]
            )
            headers["X-RGB"] = json.dumps([rgb.shape[1], rgb.shape[0]])
            pixels = rgb.astype("<f4", copy=False).tobytes()
        else:
            pixels = metal.bitmap(rgba)
        headers["X-Renderer"] = "Metal"
        headers["X-Reconstruction"] = "hit" if reused else "miss"
    if active is not engine:
        engine._cache, engine._linear = active._cache, active._linear
    headers.update({"X-Low": str(lo), "X-High": str(hi)})
    if options["output"] == "dye":
        steps = 0.18 * np.exp2(np.linspace(-8, 8, 65, dtype="f"))
        ramp = np.repeat(steps[None, :, None], 3, axis=-1)
        density = next(dyes.taps(ramp, options))[1][0]
        headers["X-Negative"] = json.dumps(np.round(density.astype(float), 4).tolist())
        headers["X-Dyes"] = json.dumps(
            dyes.absorption_curves(options).round(5).tolist()
        )
    return pixels, headers


def _preview_key(action, req, *, overview=False):
    # The cache belongs to one source. A crop can evict an overview, so
    # always send the timeline coverage for the corresponding full view.
    skip = {"frame", "warm"}
    if overview:
        skip.update(("center", "zoom"))
    return json.dumps(
        [action, {k: v for k, v in req.items() if k not in skip}],
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    )


def _ranges(indices):
    result = []
    for i in indices:
        if result and result[-1][1] + 1 == i:
            result[-1][1] = i
        elif len(result) < 128:
            result.append([i, i])
        else:
            break
    return json.dumps(result)


def _export_frame(active, dest, options, name, comparison):
    # Publish a complete set in one rename on the same volume. A failed
    # export must never look like a delivered frame to another application.
    with TemporaryDirectory(prefix=".pictureformer-", dir=dest.parent) as temp:
        staging = Path(temp) / "frame"
        files = active.export(staging, options, name, comparison=comparison)
        staging.rename(dest)
        return files


def serve(
    engine,
    initial,
    output_root,
    launch=True,
    *,
    load=None,
    cache_mb=None,
    fps=24.0,
    renderer="auto",
    stream=False,
):
    # Fixed indexed source and export root. The viewer can request indices, never paths.
    if not 1 <= fps <= 120:
        raise ValueError("Choose a playback rate from 1 to 120 fps")
    use_native = renderer != "cpu"
    backend, device = (
        metal.backend() if use_native and metal.supported(engine) else (None, "CPU")
    )
    gpu = backend is not None
    count = engine.info.get("frames", 1) if load else 1
    recommended = playback.recommended_mb(engine.codes.nbytes, count)
    if cache_mb is None:
        cache_mb = recommended if gpu else 1024
    raw_percent = 85 if gpu else 40

    def load_index(index):
        with metal.accelerated() if use_native else nullcontext():
            return load(index)

    cache = playback.Cache(engine, load_index if load else None, mb=cache_mb)
    cache.resize(cache_mb, raw_percent)
    can_stream = load is not None and count > 1
    if stream and not can_stream:
        raise ValueError("--stream requires a multi-frame sequence or clip")
    reader = playback.Stream(cache)
    settings = config(engine, initial)
    settings["playback"] = {
        "count": cache.count,
        "fps": fps,
        "cacheMB": cache_mb,
        "rawPercent": raw_percent,
        "recommended": recommended,
        "rawMB": round(engine.codes.nbytes / 1024**2, 2),
        "metal": gpu,
        "device": device,
        "stream": stream,
        "canStream": can_stream,
    }
    del engine
    token = "/" + secrets.token_urlsafe(24) + "/"
    page = (
        Path(__file__)
        .with_name("developer.html")
        .read_text(encoding="utf-8")
        .replace(
            "/*STYLE*/",
            (ROOT / "src/darkroom.css").read_text(encoding="utf-8")
            + "\n"
            + Path(__file__).with_name("developer.css").read_text(encoding="utf-8"),
        )
        .replace(
            "/*DEVELOPER*/",
            Path(__file__)
            .with_name("developer.js")
            .read_text(encoding="utf-8")
            .replace(
                "/*PLAYER*/",
                Path(__file__).with_name("dial_shader.js").read_text(encoding="utf-8")
                + "\n"
                + Path(__file__).with_name("player.js").read_text(encoding="utf-8"),
            ),
        )
        .encode()
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, kind="application/json", status=200, extra=None):
            content = (
                data
                if isinstance(data, bytes)
                else json.dumps(data, allow_nan=False).encode()
            )
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; connect-src 'self'; img-src 'self' blob:; frame-ancestors 'none'",
            )
            for k, v in (extra or {}).items():
                self.send_header(k, str(v))
            try:
                self.end_headers()
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError):
                # The viewer can close while a read-ahead render is in flight.
                return

        def do_GET(self):
            if self.headers.get("Host") == host and self.path == token:
                self.send(page, "text/html; charset=utf-8")
            else:
                self.send({}, status=404)

        def do_POST(self):
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("Content-Type") != "application/json"
                or not self.path.startswith(token)
            ):
                self.send({}, status=403)
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 32768:
                    raise ValueError("Invalid request length")
                req = json.loads(self.rfile.read(size))
                if not isinstance(req, dict):
                    raise TypeError("Expected a JSON object")
                action = self.path[len(token) :]
                if action == "config":
                    return self.send(settings)
                if action == "resize":
                    cache.resize(req["cacheMB"], req["rawPercent"])
                    settings["playback"].update(
                        cacheMB=req["cacheMB"], rawPercent=req["rawPercent"]
                    )
                    return self.send(cache.stats())
                if action == "stop":
                    reader.close()
                    return self.send({})
                if action == "clear":
                    reader.close()
                    cache.clear()
                    if gpu:
                        metal.release()
                    return self.send(cache.stats())
                frame = req.get("frame", cache.initial_index)
                options = req["options"]
                pipe.validate_source(settings["info"], options)
                streaming = req.get("stream") is True
                if streaming:
                    if not can_stream:
                        raise ValueError(
                            "Streaming requires an indexed sequence or clip"
                        )
                    cache.clear()
                else:
                    reader.close()
                if action in ("view", "pair"):
                    started = perf_counter()
                    req["metal"] = gpu and req.get("metal", True) is True
                    key = _preview_key(action, req)
                    overview = (
                        _preview_key(action, req, overview=True)
                        if req.get("center") is not None
                        else key
                    )
                    resident = frame in cache.resident()
                    rgb_key = (
                        metal.reconstruction_key(options, req["stage"])
                        if action == "view" and req["metal"]
                        else ()
                    )

                    def render(item):
                        return _render(item, action, req)

                    if streaming:
                        data, headers = render(reader.frame(frame, req.get("next")))
                        hit = False
                        headers["X-Stream"] = "1"
                    else:
                        data, headers, hit = cache.preview(
                            frame,
                            key,
                            render,
                            warm=rgb_key
                            if req.get("warm") is True
                            and settings["playback"]["rawPercent"] >= 70
                            else None,
                            reuse=render
                            if rgb_key and req.get("center") is None
                            else None,
                        )
                    stats = cache.stats()
                    extra = {
                        **headers,
                        "X-Memory": json.dumps(
                            [
                                round(stats[k] / 1024**2)
                                for k in (
                                    "preview_bytes",
                                    "preview_budget",
                                    "frame_bytes",
                                    "frame_budget",
                                )
                            ]
                        ),
                        "X-Cache": "hit" if hit else "miss",
                        "X-Resident": _ranges(cache.resident()),
                        "X-Reconstructed": _ranges(cache.reconstructed(rgb_key)),
                        "X-Raw-Hit": "hit" if resident else "miss",
                        "X-Render-Ms": round((perf_counter() - started) * 1000, 1),
                        "X-Buffered": _ranges(cache.indices(overview)),
                    }
                    return self.send(
                        data,
                        "application/octet-stream"
                        if "X-RGB" in headers
                        else "image/bmp"
                        if headers.get("X-Renderer") == "Metal"
                        else "image/png"
                        if action == "view"
                        else "application/json",
                        extra=extra,
                    )
                if action not in ("looks", "export", "neutral"):
                    return self.send({}, status=404)
                engine = reader.frame(frame) if streaming else cache.frame(frame)
                if action == "looks":
                    return self.send(
                        thumbnails(
                            engine, options, gpu and req.get("metal", True) is True
                        ),
                        "image/png",
                    )
                name = req["stage"]
                if action == "neutral":
                    return self.send(neutral_patch(engine, options, req["point"]))
                if action == "export":
                    active = _active(engine, req)
                    allowed = (
                        film_layers.STAGES
                        if options["output"] == "spektrafilm"
                        else settings["labels"]
                    )
                    if name != "all" and name not in allowed:
                        raise ValueError("Choose an export stage")
                    output_root.mkdir(mode=0o700, parents=True, exist_ok=True)
                    dest = output_root / datetime.now().strftime(
                        "Frame-%Y%m%d-%H%M%S-%f"
                    )
                    files = _export_frame(
                        active, dest, options, name, req.get("comparison", "fit")
                    )
                    return self.send({"folder": str(dest), "count": len(files)})
            except (
                KeyError,
                IndexError,
                TypeError,
                ValueError,
                ArithmeticError,
                RuntimeError,
                OSError,
            ) as exc:
                self.send({"error": str(exc)}, status=400)
            finally:
                # Other views such as contact sheets also populate reconstruction buffers.
                if self.path[len(token) :] in ("looks", "export", "neutral"):
                    cache.stats()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        url = f"http://{host}{token}"
        print(url, flush=True)
        if launch:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            reader.close()


def parser():
    parser = argparse.ArgumentParser(description=__doc__)
    add_playback(parser)
    parser.add_argument(
        "input",
        help="ARRIRAW (ARI, ARX or MXF), Phantom CINE, RAW still, numbered sequence folder or RGB EXR. SSH supports ARRIRAW MXF only.",
    )
    parser.add_argument(
        "--exr-transfer",
        choices=("linear",),
        help="EXR encoding (linear)",
    )
    parser.add_argument(
        "--ssh", help="Existing SSH alias with read access and remote Python 3"
    )
    parser.add_argument(
        "--frame", type=int, help="Stored frame number, starting at zero"
    )
    parser.add_argument("--order", choices=("lsb", "rdd54"))
    parser.add_argument("--cfa", choices=("RGGB", "BGGR", "GRBG", "GBRG"))
    parser.add_argument(
        "--dark", type=Path, help="Linear residual dark offset map (.npy)"
    )
    parser.add_argument(
        "--flat", type=Path, help="Positive flat-field correction factors (.npy)"
    )
    parser.add_argument("--resolve", type=Path, help="Matching Resolve AWG4 LogC4 EXR")
    parser.add_argument(
        "--reveal", type=Path, help="Local copy of the pinned ARRI v1 65³ display LUT"
    )
    parser.add_argument(
        "--mode", choices=("manual", "direct", "arri", "dye", "spektrafilm")
    )
    parser.add_argument(
        "--comparison",
        choices=film_layers.COMPARISONS,
        help="Route B for the paired spektrafilm experiment",
    )
    parser.add_argument(
        "--look",
        choices=tuple(looks.PRESETS),
        help="Apply a look to the selected RAW settings",
    )
    parser.add_argument(
        "--recipe", type=Path, help="Replay settings from an exported recipe"
    )
    parser.add_argument(
        "--export", type=Path, help="Write to a fresh folder instead of opening the UI"
    )
    parser.add_argument(
        "--stage",
        choices=(
            *pipe.STEPS,
            *film_layers.STAGES,
            "all",
            "output",
        ),
        default="output",
    )
    parser.add_argument(
        "--folder",
        type=Path,
        default=Path.home() / "Pictures" / "Pictureformer",
        help="UI export root",
    )
    parser.add_argument("--no-browser", action="store_true")
    return parser


def read_map(path):
    return np.load(path, allow_pickle=False).astype("f") if path else None


def _load(fn, *args):
    return fn(*args)


def prepare(
    args,
    saved,
    default_mode="direct",
    *,
    reader=inputs.read,
    cached=_load,
    need_film=True,
    warn=True,
):
    """Build the same camera and formation pipeline for the UI and frame jobs."""
    meta = saved["metadata"] if saved else {}
    frame_override = args.frame is not None
    if not frame_override:
        args.frame = meta.get("frame", 0)
    if args.order is None:
        args.order = meta.get("order")
    if args.exr_transfer is None:
        args.exr_transfer = meta.get("exr_transfer")
    if meta.get("coding") in legacy.CODINGS:
        path = Path(args.input)
        if (
            path.suffix.lower() not in (".ari", ".arx", ".mxf")
            and (args.ssh or not path.is_dir())
        ):
            raise ValueError("A 12-bit ARRIRAW recipe requires ARI, ARX or ARRIRAW MXF")
    if meta.get("coding") == "cine_p10":
        if args.ssh or Path(args.input).suffix.lower() != ".cine":
            raise ValueError("A Phantom recipe requires a local .cine input")
    if args.cfa is None and "stored_cfa" in meta:
        args.cfa = meta["cfa"]
    if args.mode is None:
        args.mode = "manual" if saved else default_mode
    if saved and saved["settings"]["output"] == "spektrafilm":
        args.mode = "spektrafilm"
    elif saved and args.mode == "spektrafilm":
        raise ValueError("Choose a spektrafilm recipe for this mode")
    if args.mode == "spektrafilm":
        if args.look:
            raise ValueError(
                "Look presets cannot be applied to the paired film experiment"
            )
        if not film_layers.available():
            raise ValueError(film_layers.INSTALL)
    elif args.comparison or args.stage in film_layers.STAGES:
        raise ValueError("Film comparisons require --mode spektrafilm")
    comparison = args.comparison or (saved or {}).get("comparison", "fit")
    if comparison not in film_layers.COMPARISONS:
        raise ValueError("Unknown comparison in the saved recipe")
    if args.ssh:
        if Path(args.input).suffix.lower() in (".ari", ".arx"):
            raise ValueError("ARI and ARX frame files require a local path")
        if Path(args.input).suffix.lower() == ".cine":
            raise ValueError("Phantom CINE requires a local file")
        from arriraw.remote import read_only

        if args.exr_transfer is not None:
            raise ValueError("SSH input only supports ARRIRAW")
        with read_only(args.ssh, args.input) as f:
            codes, info = sensor.read_stream(f, args.frame, args.order or "lsb")
    else:
        codes, info = reader(
            args.input,
            args.frame,
            order=args.order,
            exr_transfer=args.exr_transfer,
        )
    if saved:
        inputs.check_recipe(meta, info, frame_override=frame_override)
    if warn and info.get("sequence_missing"):
        print(
            f"Sequence gap ({info['sequence_missing']} missing). "
            f"Index {info['frame']} selects number {info['sequence_number']} "
            f"at offset {info['sequence_offset']} from the first file.",
            file=sys.stderr,
        )
    if not pipe.is_arri(info) and args.cfa:
        raise ValueError("--cfa requires ARRIRAW")
    if not pipe.is_alev4(info) and (args.resolve or args.reveal):
        raise ValueError("--resolve and --reveal require ALEXA 35 ARRIRAW")
    if info["coding"] == "packed13":
        info["order"] = args.order or "lsb"
    if args.cfa:
        info["stored_cfa"] = info["cfa"]
        info["cfa"] = args.cfa

    ref = cached(inputs.read_rgb, args.resolve) if args.resolve else None
    lut = cached(pipe.reveal_processor, args.reveal) if args.reveal else None
    engine = pipe.Developer(
        codes,
        info,
        dark=cached(read_map, args.dark),
        flat=cached(read_map, args.flat),
        resolve=ref,
        reveal=lut,
        film=cached(pipe.film_processor) if pipe.is_alev4(info) and need_film else None,
    )
    opts = pipe.defaults(info, args.mode, lut is not None)
    if args.recipe:
        opts = pipe.restore_recipe(saved["settings"])
        if saved["dark"] != bool(args.dark) or saved["flat"] != bool(args.flat):
            raise ValueError("Supply the same calibration maps as the saved recipe")
    elif warn and pipe.is_arri(info) and info["black_al"] is None:
        print(
            "Black metadata missing. Assuming 256 linear counts. Confirm this in the controls.",
            file=sys.stderr,
        )
    if args.look:
        opts = looks.apply(opts, args.look)
    pipe.validate_source(info, opts)
    if opts["output"] == "reveal" and not lut:
        raise ValueError("This recipe needs the pinned --reveal table")
    return engine, opts, comparison


def main(default_mode="direct"):
    cli = parser()
    args = cli.parse_args()
    try:
        saved = (
            json.loads(args.recipe.read_text(encoding="utf-8")) if args.recipe else None
        )
        if saved and "ocio" in saved:
            raise ValueError(
                "Replay OCIO recipes with pictureformer ui or pictureformer convert"
            )
        # Reuse a local clip index for interactive playback.
        source = None
        if not (args.ssh or args.export):
            source = sources.Source(args.input)
        cached = lru_cache(maxsize=6)(_load)

        def prepare_frame(index):
            current = copy(args)
            current.frame = index
            return prepare(
                current,
                saved,
                default_mode,
                reader=source.read,
                cached=cached,
                warn=False,
            )[0]

        with (
            metal.accelerated()
            if not args.export and args.renderer != "cpu"
            else nullcontext()
        ):
            engine, opts, comparison = prepare(
                args,
                saved,
                default_mode,
                reader=source.read if source else inputs.read,
                cached=cached,
            )
        if args.export:
            stage = opts["output"] if args.stage == "output" else args.stage
            print(engine.export(args.export, opts, stage, comparison=comparison))
        else:
            serve(
                engine,
                {"mode": args.mode, "options": opts, "comparison": comparison},
                args.folder,
                not args.no_browser,
                load=prepare_frame if source and source.count > 1 else None,
                cache_mb=args.cache_mb,
                fps=args.fps,
                renderer=args.renderer,
                stream=args.stream,
            )
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
