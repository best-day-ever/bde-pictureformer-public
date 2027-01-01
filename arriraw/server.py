"""Pictureformer MCP over stdio. Media stays in explicitly selected directories."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict

from . import color, encode, jobs, sources
from .options import ASSETS, Options, catalog, controls


class Camera(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    space: Literal["linear-srgb", "acescg", "awg3", "camera"] | None = None
    stops: float | None = None
    blur: float | None = None
    ei: int | None = None
    wb: tuple[float, float, float] | None = None
    headroom: float | None = None
    cfa: str | None = None
    fps: str | None = None
    timecode: str | None = None
    shutter: float | None = None
    focal_length: float | None = None
    aperture: float | None = None
    focus: float | None = None
    keyframes: str | None = None
    reel: str | None = None
    scene: str | None = None
    take: str | None = None
    lens: str | None = None
    artist: str | None = None
    project: str | None = None
    description: str | None = None


class Roots:
    def __init__(self, inputs, output, ocio_config=None):
        self.ocio_config = ocio_config
        self.inputs = [Path(p).resolve(strict=True) for p in inputs]
        self.output = Path(output).resolve(strict=True)
        if not self.inputs or not all(p.is_dir() for p in [*self.inputs, self.output]):
            raise ValueError("Choose existing input and output directories")

    def read(self, value):
        path = self.inputs[0] / value
        resolved = path.resolve(strict=True)
        if not any(resolved.is_relative_to(root) for root in self.inputs):
            raise ValueError("Input outside the configured media roots")
        if not (resolved.is_file() or resolved.is_dir()):
            raise ValueError("Expected a regular file or folder")
        return resolved

    def destination(self, value):
        if not value or value in (".", "..") or Path(value).name != value:
            raise ValueError(
                "Output must be one fresh folder name under the output root"
            )
        path = self.output / value
        if path.exists() or path.is_symlink():
            raise ValueError("Output folder already exists")
        return path

    def config_name(self, key):
        if key == "server":
            return self.ocio_config or "studio"
        if key not in color.BUILTINS:
            raise ValueError(
                "Choose studio or server. Custom OCIO paths are restricted to server startup."
            )
        return key

    def options(self, options):
        opts = options or Options()
        assets = {}
        if opts.ocio_config is not None or opts.output_space or opts.view:
            assets["ocio_config"] = self.config_name(opts.ocio_config or "server")
        for key in ASSETS:
            value = getattr(opts, key)
            if value is not None:
                assets[key] = str(self.read(value))
        return replace(opts, **assets)

    def synthetic(self, source, output, fmt, camera):
        path = self.read(source)
        if path.is_dir():
            for child in path.iterdir():
                if child.suffix.lower() == ".exr":
                    self.read(child)
        target = self.destination(output)
        args = [str(path), str(target), "--format=" + fmt]
        for key, value in (camera or Camera()).model_dump(exclude_none=True).items():
            flag = "--" + key.replace("_", "-")
            if key == "keyframes":
                value = self.read(value)
            if key == "wb":
                args.extend([flag, *map(str, value)])
            else:
                args.append(f"{flag}={value}")
        try:
            settings = encode.settings(args)
        except SystemExit as exc:
            raise ValueError("Invalid synthetic camera options") from exc
        return dict(output=str(target), **encode.run(settings))


def build(roots, worker):
    server = FastMCP(
        "Pictureformer",
        instructions=(
            "Use inspect_media for local sources, development_controls for available settings, "
            "and convert_media for EXR or movie jobs. Input paths are absolute or relative to the first "
            "input root. Outputs are new folder names under the output root. Local decoders only."
        ),
    )
    queue = OrderedDict()

    @server.tool()
    def ocio_catalog(
        config: Literal["server", "studio"] = "server",
    ) -> dict[str, Any]:
        """List spaces, roles, displays, views and RAWtoACES availability. Use options.output_space or options.view in convert_media."""
        return color.catalog(roots.config_name(config))

    @server.tool()
    def development_controls(
        source: str | None = None,
        frame: int | None = None,
        options: Options | None = None,
    ) -> dict[str, Any]:
        """List formats, looks, stock indices, ranges and stages. Supply a source for its actual defaults and current recipe."""
        if source is None:
            return catalog()
        return controls(roots.read(source), roots.options(options), frame, roots.read)

    @server.tool()
    def inspect_media(
        inputs: list[str],
        frames: str | None = None,
        batch: bool = False,
        exif: bool = True,
    ) -> dict[str, Any]:
        """Read capture metadata. Frames are zero-based, e.g. '0', '0:48:2' (exclusive stop), or 'all'. Batch expands folders."""
        return sources.inspect(
            [roots.read(p) for p in inputs], frames, batch, exif, roots.read
        )

    @server.tool()
    def convert_media(
        inputs: list[str],
        output: str,
        options: Options | None = None,
        format: Literal["exr", "h264", "prores", "ffv1"] = "exr",
        frames: str | None = None,
        fps: str = "24",
        jobs_per_clip: int = 1,
        batch: bool = False,
        keep_going: bool = False,
        exif: bool = False,
        proxy: bool = False,
        background: bool = False,
    ) -> dict[str, Any]:
        """Develop one or more files or numbered sequences. Default is frame 0 or the recipe frame. Use frames='all' for a clip, batch for individual files, options.settings for control overrides. Choose background for long runs and poll job_status."""
        if not 1 <= jobs_per_clip <= 4:
            raise ValueError("Choose 1–4 parallel frames")
        paths = [roots.read(p) for p in inputs]
        target = roots.destination(output)
        opts = roots.options(options)
        if len(queue) >= 32:
            done = next((k for k, v in queue.items() if v.done()), None)
            if done is None:
                raise ValueError("Background queue is full")
            del queue[done]

        def convert():
            try:
                result = jobs.convert(
                    paths,
                    target,
                    options=opts,
                    frames=frames,
                    fmt=format,
                    fps=fps,
                    jobs=jobs_per_clip,
                    batch=batch,
                    keep_going=keep_going,
                    exif=exif,
                    proxy=proxy,
                    check=roots.read,
                )
                return {
                    "status": "partial" if result["failed"] else "complete",
                    "result": result,
                }
            except jobs.ERRORS as exc:
                # A stored traceback could retain a full frame for the session.
                return {"status": "failed", "error": str(exc)}

        future = worker.submit(convert)
        if not background:
            reply = future.result()
            if "error" in reply:
                raise ValueError(reply["error"])
            return reply["result"]
        key = uuid4().hex
        queue[key] = future
        return {"job_id": key, "status": "submitted"}

    @server.tool()
    def job_status(job_id: str) -> dict[str, Any]:
        """Poll a background conversion in this server session. Finished jobs include the per-source summary."""
        if job_id not in queue:
            raise ValueError("Unknown or expired job ID")
        job = queue[job_id]
        if not job.done():
            return {"status": "running" if job.running() else "queued"}
        if job.exception():
            return {"status": "failed", "error": str(job.exception())}
        return job.result()

    @server.tool()
    def encode_raw(
        source: str,
        output: str,
        format: Literal["dng"],
        camera: Camera | None = None,
    ) -> dict[str, Any]:
        """Create synthetic RAW from a scene-linear EXR or contiguous EXR folder with optional camera metadata."""
        return worker.submit(roots.synthetic, source, output, format, camera).result()

    return server


def serve(inputs, output, ocio_config=None):
    roots = Roots(inputs, output, ocio_config)
    with ThreadPoolExecutor(max_workers=1) as worker:
        build(roots, worker).run(transport="stdio")
