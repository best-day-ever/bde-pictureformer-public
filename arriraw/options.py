"""Camera and formation options shared by the CLI and the local MCP server."""

import json
import shutil
from copy import copy
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from . import color, develop, exif, film_layers, looks, movie, sources, stocks
from . import pipeline as pipe


@dataclass
class Options(color.ColorOptions):
    __pydantic_config__: ClassVar = {"extra": "forbid"}
    mode: str | None = None
    look: str | None = None
    comparison: str | None = None
    recipe: str | None = None
    settings: dict = field(default_factory=dict)
    enable: list[str] = field(default_factory=list)
    bypass: list[str] = field(default_factory=list)
    neutral: list[float] | None = None
    timing: str | None = None
    stage: str = "output"
    order: str | None = None
    cfa: str | None = None
    exr_transfer: str | None = None
    dark: str | None = None
    flat: str | None = None
    reveal: str | None = None
    resolve: str | None = None


def catalog():
    return {
        "stills": sorted(sources.inputs.STILLS),
        "extensions": sorted(sources.supported()),
        "formats": ["exr", *movie.FORMATS],
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "exiftool": bool(exif.bundled_tool() or shutil.which("exiftool")),
        "modes": ["direct", "manual", "arri", "dye", "spektrafilm"],
        "spektrafilm": film_layers.available(),
        "methods": ["tile", "edge", "bilinear"],
        "outputs": pipe.OUTPUTS,
        "ocio_configs": list(color.BUILTINS),
        "stages": {
            "ocio": "OCIO output",
            **pipe.STEPS,
            **film_layers.STAGES,
        },
        "comparisons": film_layers.COMPARISONS,
        "bypass": pipe.BYPASS,
        "timings": pipe.PRINTS,
        "stocks": stocks.NAMES,
        "looks": {k: v["label"] for k, v in looks.PRESETS.items()},
        "ranges": dict(pipe.RANGES),
    }


def _load(fn, *args):
    return fn(*args)


ASSETS = ("dark", "flat", "reveal", "resolve", "recipe")


class Recipe:
    def __init__(self, options, *, check=None):
        self.opts = options
        self.cached = lru_cache(maxsize=6)(_load)
        self.defaults = develop.parser().parse_args(["--", "source"])
        self.assets = {}
        for key in ASSETS:
            value = getattr(options, key)
            if value is not None:
                p = Path(value)
                if check:
                    check(p)
                if not p.is_file():
                    raise ValueError(f"Expected a local {key} file")
                self.assets[key] = p
        self.saved = None
        if options.recipe:
            self.saved = json.loads(self.assets["recipe"].read_text(encoding="utf-8"))
            if not isinstance(self.saved, dict) or not all(
                k in self.saved for k in ("metadata", "settings", "dark", "flat")
            ):
                raise ValueError("Expected a complete Pictureformer recipe")
            if not all(
                isinstance(self.saved[k], dict) for k in ("metadata", "settings")
            ):
                raise ValueError("Invalid metadata or settings in saved recipe")
            if options.mode:
                raise ValueError("Choose either a recipe or a starting mode")
        if options.order not in (None, "lsb", "rdd54") or options.cfa not in (
            None,
            "RGGB",
            "BGGR",
            "GRBG",
            "GBRG",
        ):
            raise ValueError("Unknown packed order or CFA")
        if not isinstance(options.settings, dict):
            raise TypeError("Settings must be a JSON object")

        self.color = color.plan(options, self.saved)

    def frame(self):
        return self.saved["metadata"].get("frame", 0) if self.saved else 0

    def stage(self):
        if self.opts.stage != "output" or not self.color:
            return self.opts.stage
        files = (self.saved or {}).get("files", {})
        if self.color.replay and isinstance(files, dict):
            # One calibration export includes the four CFA planes as a sidecar.
            if files.keys() == {"calibration", "planes"}:
                return "calibration"
            if len(files) == 1:
                return next(iter(files))
        return "ocio"

    def prepare(self, source, frame, *, controls=False, sample_neutral=True):
        o = self.opts
        args = copy(self.defaults)
        args.input = str(source.path)
        for k in (
            "mode",
            "look",
            "comparison",
            "stage",
            "order",
            "cfa",
            "exr_transfer",
        ):
            setattr(args, k, getattr(o, k))
        args.stage = self.stage()
        vars(args).update(self.assets)
        args.frame = frame
        engine, settings, comparison = develop.prepare(
            args,
            self.saved,
            reader=self.color.reader(source) if self.color else source.read,
            cached=self.cached,
            warn=False,
            need_film=controls or args.stage in ("film", "reference_film"),
        )
        if self.color:
            self.color.attach(engine, source.file(args.frame))
        settings = dict(settings)
        if sample_neutral and o.neutral is not None:
            if len(o.neutral) != 2 or not all(
                type(v) in (float, int) and 0 <= v < 1 for v in o.neutral
            ):
                raise ValueError(
                    "Neutral patch requires normalized Y X coordinates in [0,1)"
                )
            settings.update(develop.neutral_patch(engine, settings, o.neutral))
        if o.timing:
            settings.update(pipe.PRINTS[o.timing])
        settings.update(o.settings)
        if o.enable or o.bypass:
            if set(o.enable) & set(o.bypass) or set(o.enable) - set(pipe.BYPASS):
                raise ValueError("Invalid or conflicting enable and bypass controls")
            settings["bypass"] = list(
                dict.fromkeys(
                    [k for k in settings["bypass"] if k not in o.enable] + o.bypass
                )
            )
        pipe.validate_source(engine.info, settings)
        if engine.ocio:
            engine.ocio.check(settings)
        if (settings["output"] == "spektrafilm") != (args.mode == "spektrafilm"):
            raise ValueError("Use spektrafilm mode for paired film outputs")
        if settings["output"] == "reveal" and not engine.reveal:
            raise ValueError("Missing REVEAL table")
        if pipe.is_arri(engine.info) and engine.info.get("black_al") is None:
            engine.info.setdefault("notes", []).append(
                "Black metadata missing. Initial default assumes 256 linear counts."
            )
        return engine, settings, comparison


def controls(path, options, frame=None, check=None):
    src = sources.Source(path, check=check)
    engine, settings, comparison = Recipe(options, check=check).prepare(
        src, frame, controls=True
    )
    return develop.config(engine, {"options": settings, "comparison": comparison})
