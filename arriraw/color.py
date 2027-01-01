"""An explicit OCIO branch at exposed RGB. Native records have no implied gamut."""

from dataclasses import dataclass, fields
from functools import lru_cache

import numpy as np
import OpenEXR
import PyOpenColorIO as ocio

from . import inputs, pipeline, rawtoaces

STUDIO = "studio-config-v4.0.0_aces-v2.0_ocio-v2.5"
BUILTINS = ("studio",)
PRIMARIES = {
    "ACES2065-1": rawtoaces.AP0,
    "ACEScg": (0.713, 0.293, 0.165, 0.830, 0.128, 0.044, 0.32168, 0.33767),
    "Linear Rec.709 (sRGB)": (0.64, 0.33, 0.30, 0.60, 0.15, 0.06, 0.3127, 0.329),
}


@dataclass
class ColorOptions:
    ocio_config: str | None = None
    input_space: str | None = None
    output_space: str | None = None
    display: str | None = None
    view: str | None = None
    rta_matrix: str | None = None
    rta_illuminant: str | None = None
    rta_wb: list[float] | None = None
    rta_custom_matrix: list[float] | None = None
    rta_headroom: float | None = None
    rta_demosaic: str | None = None
    rta_highlight: int | None = None


def load(name):
    try:
        if name == "studio":
            return ocio.Config.CreateFromBuiltinConfig(STUDIO)
        config = ocio.Config.CreateFromFile(name)
        config.validate()
        return config
    except ocio.Exception as exc:
        raise ValueError(f"Unable to load OCIO config. {exc}") from exc


def _scene(space):
    return (
        not space.isData()
        and space.getReferenceSpaceType() == ocio.REFERENCE_SPACE_SCENE
    )


def _space(config, key):
    space = config.getColorSpace(key)
    if not space or not _scene(space):
        raise ValueError(
            f"Choose a scene colour space from 'pictureformer ocio' for {key!r}. For display outputs use --display and --view."
        )
    return space.getName()


def catalog(name="studio", config=None):
    config = config or load(name)
    return {
        "config": name if name in BUILTINS else "custom",
        "name": config.getName(),
        "revision": {"studio": STUDIO}.get(
            name, config.getCacheID()
        ),
        "ocio_version": ocio.GetVersion(),
        "spaces": [s.getName() for s in config.getColorSpaces() if _scene(s)],
        "roles": dict(config.getRoles()),
        "displays": {d: list(config.getViews(d)) for d in config.getDisplays()},
        "default_display": config.getDefaultDisplay(),
        "default_view": config.getDefaultView(config.getDefaultDisplay())
        if config.getDefaultDisplay()
        else None,
        "rawtoaces": bool(rawtoaces.executable()),
    }


def _processor(config, src, dest=None, display=None, view=None):
    try:
        if dest:
            processor = config.getProcessor(src, dest)
        else:
            if display not in config.getDisplays() or view not in config.getViews(
                display
            ):
                raise ValueError(
                    "Choose a display and one of its views from 'pictureformer ocio'"
                )
            transform = ocio.DisplayViewTransform(src=src, display=display, view=view)
            processor = config.getProcessor(transform)
        return processor.getDefaultCPUProcessor()
    except ocio.Exception as exc:
        raise ValueError(f"Unavailable OCIO transform. {exc}") from exc


def _apply(cpu, image):
    # OCIO mutates contiguous packed RGB. Never lend it the developer's cache.
    rgb = np.array(image, dtype=np.float32, order="C", copy=True)
    try:
        cpu.applyRGB(rgb)
    except ocio.Exception as exc:
        raise ValueError(f"OCIO processing failed. {exc}") from exc
    if not np.isfinite(rgb).all():
        raise ValueError("Nonfinite OCIO result")
    return rgb


class Route:
    def __init__(self, plan, origin, source, working, dest, display, view):
        self.plan = plan
        self.origin = origin
        self.source = source
        self.working = working
        config = plan.config
        self.dest = _space(config, dest) if dest else None
        self.display = display
        self.view = view
        self.cpu = plan.processor(working, self.dest, display, view)
        self.receipt = {
            **plan.identity,
            "origin": origin,
            "input_space": source,
            "working_space": working,
            "output_space": self.dest,
            "display": display,
            "view": view,
            "processor": self.cpu.getCacheID(),
        }

    def select(self, dest=None, display=None, view=None):
        if not (
            (dest and display is None and view is None)
            or (not dest and display and view)
        ):
            raise ValueError("Choose one OCIO space or a display and view")
        return self.plan.route(
            self.origin, self.source, self.working, dest, display, view
        )

    def available(self, settings):
        return self.origin != "ALEXA 35 fit" or not (
            settings["undo"]
            or "matrix" in settings["bypass"]
            or "response" not in settings["bypass"]
            or not np.allclose(
                settings["matrix"], pipeline.FIT.ravel(), atol=1e-7, rtol=0
            )
        )

    def check(self, settings):
        if not self.available(settings):
            raise ValueError(
                "Automatic AWG4 requires the active ALEXA 35 fit. Restore Fit or specify --input-space for your own calibration."
            )

    def apply(self, image, settings):
        self.check(settings)
        return _apply(self.cpu, image)

    def preview(self, image):
        if not self.dest:
            return image
        config = self.plan.config
        d = config.getDefaultDisplay()
        if not d:
            raise ValueError(
                "This config has no monitor view. Export EXR from the CLI."
            )
        return _apply(
            self.plan.processor(self.dest, None, d, config.getDefaultView(d)), image
        )

    def header(self):
        if self.dest:
            header = {"ocio:ColorSpace": self.dest}
            if self.dest in PRIMARIES:
                header["chromaticities"] = PRIMARIES[self.dest]
            return header
        return {"pictureformer:display": self.display, "pictureformer:view": self.view}


class Plan:
    """One trusted configuration per job. A saved recipe never selects a file path."""

    def __init__(self, options, saved):
        self.saved = (saved or {}).get("ocio")
        previous = self.saved or {}
        if not isinstance(previous, dict):
            raise TypeError("Invalid OCIO recipe")
        key = previous.get("config", "studio")
        if not options.ocio_config and key not in BUILTINS:
            raise ValueError(
                "Supply the original trusted --ocio-config to replay this recipe"
            )
        self.name = options.ocio_config or key
        self.config = load(self.name)
        self.catalog = catalog(self.name, self.config)
        self.identity = {
            k: self.catalog[k] for k in ("config", "revision", "ocio_version")
        }
        if previous and any(previous.get(k) != v for k, v in self.identity.items()):
            raise ValueError(
                "OCIO config, revision or version differs from the saved recipe"
            )
        self.processor = lru_cache(maxsize=8)(
            lambda *args: _processor(self.config, *args)
        )
        self.route = lru_cache(maxsize=8)(lambda *args: Route(self, *args))
        self.src = options.input_space
        if previous and previous.get("origin") == "declared":
            self.src = self.src or previous["input_space"]
        self.dest, self.display, self.view = (
            options.output_space,
            options.display,
            options.view,
        )
        self.replay = not any((self.dest, self.display, self.view))
        if self.replay and previous:
            self.dest, self.display, self.view = (
                previous[k] for k in ("output_space", "display", "view")
            )
        if (
            self.dest
            and (self.display or self.view)
            or bool(self.view) == bool(self.dest)
        ):
            raise ValueError(
                "Choose --to SPACE or --view VIEW with optional --display DISPLAY"
            )
        if self.view:
            self.display = self.display or self.config.getDefaultDisplay()
        if (
            options.look
            or options.timing
            or options.mode in ("dye", "spektrafilm")
            or options.comparison
        ):
            raise ValueError(
                "OCIO branches before picture formation. Choose a separate job for a creative look."
            )
        self.fit = options.mode == "arri" or previous.get("origin") == "ALEXA 35 fit"
        recorded = (saved or {}).get("metadata", {}).get("rawtoaces", {})
        if not isinstance(recorded, dict):
            raise TypeError("Invalid RAWtoACES recipe")
        self.rta = recorded.get("settings", {})
        self.rta = {
            **self.rta,
            **{
                f.name: getattr(options, "rta_" + f.name)
                for f in fields(rawtoaces.Settings)
                if getattr(options, "rta_" + f.name) is not None
            },
        }
        self.converter = lru_cache(maxsize=1)(
            lambda: rawtoaces.Converter(rawtoaces.Settings(**self.rta))
        )

    def reader(self, source):
        if source.ext not in inputs.STILLS or self.src:
            if self.rta:
                raise ValueError(
                    "RAWtoACES requires a RAW still without an input-space override"
                )
            return source.read

        def read(path, frame, **kwargs):
            if any(v is not None and v is not False for v in kwargs.values()):
                raise ValueError("Incompatible decoder options for RAWtoACES")
            image, info = self.converter().read(source.file(frame))
            return image, source.annotate(info, frame)

        return read

    def attach(self, engine, file):
        info = engine.info
        src, origin = self.src, "declared"
        if "rawtoaces" in info:
            src, origin = "ACES2065-1", "RAWtoACES"
        elif not src and self.fit and pipeline.is_alev4(info):
            src, origin = "Linear ARRI Wide Gamut 4", "ALEXA 35 fit"
        elif not src and info.get("format") == "EXR":
            with OpenEXR.File(str(file), header_only=True) as image:
                header = image.header()
                src = header.get("ocio:ColorSpace")
                if not src and rawtoaces.is_ap0(header):
                    src = "ACES2065-1"
            origin = "EXR tag"
        if not src:
            raise ValueError(
                "Unknown camera primaries. Supply --input-space for calibrated RGB, or use --mode arri for the ALEXA 35 fit."
            )
        src = _space(self.config, src)
        working = src
        try:
            linear = self.config.isColorSpaceLinear(src, ocio.REFERENCE_SPACE_SCENE)
        except ocio.Exception as exc:
            raise ValueError(f"Unable to identify linear RGB for {src}. {exc}") from exc
        if not linear:
            if info.get("format") != "EXR":
                raise ValueError(
                    "Calibrated camera RGB requires a linear --input-space"
                )
            working = _space(self.config, "scene_linear")
            if not self.config.isColorSpaceLinear(working, ocio.REFERENCE_SPACE_SCENE):
                raise ValueError(
                    "Config needs a linear scene_linear role to decode EXR"
                )
            engine.codes = _apply(self.processor(src, working), engine.codes)
        if info.get("format") == "EXR":
            info["notes"] = [f"OCIO input {src} → {working}. Alpha ignored."]
        route = self.route(origin, src, working, self.dest, self.display, self.view)
        if self.saved and (
            any(
                self.saved.get(k) != route.receipt[k]
                for k in ("input_space", "working_space", "origin")
            )
            or self.replay
            and self.saved.get("processor") != route.receipt["processor"]
        ):
            raise ValueError("OCIO source or processor differs from the saved recipe")
        engine.ocio = route


def plan(options, saved):
    if (saved or {}).get("ocio") or any(
        getattr(options, f.name) is not None for f in fields(ColorOptions)
    ):
        return Plan(options, saved)
    if options.stage == "ocio":
        raise ValueError("Choose --to or --view for the OCIO stage")
    return None
