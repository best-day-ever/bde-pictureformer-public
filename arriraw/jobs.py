"""Bounded development jobs. One ordered stream per clip, one receipt per frame."""

import json
import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from . import film_layers, movie, sources, stills
from .options import Options, Recipe

ERRORS = (
    ValueError,
    KeyError,
    TypeError,
    OSError,
    RuntimeError,
    ArithmeticError,
    IndexError,
)


def selection(spec, count, fallback=0):
    """Zero-based indices, with exclusive stops and no silent truncation."""
    if spec is None:
        spec = str(fallback)
    if spec == "all":
        return range(count)
    if re.fullmatch(r"[0-9]+", spec):
        start = int(spec)
        stop, step = start + 1, 1
    elif re.fullmatch(r"[0-9]*:[0-9]*(?::[0-9]+)?", spec):
        a, b, *c = spec.split(":")
        start, stop, step = int(a or 0), int(b or count), int(c[0]) if c else 1
    else:
        raise ValueError("Choose an index, START:STOP[:STEP] or all")
    if not (0 <= start < stop <= count and step > 0):
        raise ValueError(f"Invalid frame range for {count} frame(s)")
    return range(start, stop, step)


def ordered(work, items, jobs):
    # Executor.map before Python 3.14 queues an entire clip and can retain every frame.
    if jobs == 1:
        yield from map(work, items)
        return
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        pending = deque()
        for item in items:
            pending.append(pool.submit(work, item))
            if len(pending) == jobs:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()


def _json(path, data):
    path.write_text(
        json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def _frame(recipe, source, frame, spec, folder, fmt, exif, proxy):
    engine, settings, comparison = recipe.prepare(
        source, frame if spec is not None else None
    )
    if exif and source.ext in sources.inputs.STILLS:
        engine.info["exif"] = stills.metadata(source.file(frame))
    stage = recipe.stage()
    if stage == "output":
        stage = settings["output"]
    number = f"{frame:07d}"
    pixels = None
    if fmt == "exr":
        # Use the same exporter as the UI, including CFA planes and paired film routes.
        tmp = folder / number
        files = engine.export(tmp, settings, stage, comparison=comparison)
        receipt = json.loads((tmp / "recipe.json").read_text())
        receipt["outputs"] = {}
        for name in files:
            dest = f"{name}.{number}.exr"
            (tmp / (name + ".exr")).rename(folder / dest)
            receipt["outputs"][name] = dest
        (tmp / "recipe.json").unlink()
        tmp.rmdir()
    else:
        if stage == "ocio" and engine.ocio:
            if not engine.ocio.view:
                raise ValueError(
                    "OCIO movies require a display view. Use --view or export float EXR."
                )
            if fmt in ("h264", "prores") and engine.ocio.display not in (
                "Rec.1886 Rec.709 - Display",
                "sRGB - Display",
            ):
                raise ValueError(
                    "The review movie writer uses BT.709. Use float EXR or RGB FFV1 for other displays."
                )
        elif stage not in movie.DISPLAY or (
            stage in ("picture", "ratio", "silver") and "picture" in settings["bypass"]
        ):
            raise ValueError(
                "Movies require a single display or log stage. Use float EXR for intermediate data."
            )
        if settings["output"] == "spektrafilm":
            rgb = engine.stage(settings, "expose", preview=proxy)
            rgb = film_layers.render(rgb, "native", stage)[stage]
        else:
            rgb = engine.stage(settings, stage, preview=proxy)
        pixels = movie.pixels(rgb)
        files = {stage: list(pixels.shape)}
        receipt = {
            "settings": settings,
            "metadata": engine.info,
            "files": files,
            "proxy": proxy,
            "dark": engine.dark is not None,
            "flat": engine.flat is not None,
            "unit_calibration_applied": False,
            "movie": "output." + movie.FORMATS[fmt],
        }
        if engine.ocio:
            receipt["ocio"] = engine.ocio.receipt
        if settings["output"] == "spektrafilm":
            receipt.update(route="native", comparison=comparison)
    _json(folder / f"recipe.{number}.json", receipt)
    return files, pixels


def _clip(source, recipe, folder, frames, fmt, fps, jobs, exif, proxy):
    selected = selection(frames, source.count, recipe.frame())
    if source.numbers and fmt != "exr" and len(selected) > 1:
        numbers = source.numbers
        if numbers[selected[-1]] - numbers[selected[0]] != selected[-1] - selected[0]:
            raise ValueError(
                "Sequence gap would change movie timing. Supply contiguous files or export EXRs."
            )

    def work(index):
        return _frame(recipe, source, index, frames, folder, fmt, exif, proxy)

    first = None
    writer = None
    with ExitStack() as stack:
        results = ordered(work, selected, jobs)
        stack.callback(results.close)
        for files, pixels in results:
            if first is None:
                first = files
            elif first != files:
                raise ValueError("Source changed export stages or dimensions")
            if pixels is not None:
                if writer is None:
                    writer = stack.enter_context(
                        movie.stream(
                            folder / ("output." + movie.FORMATS[fmt]),
                            fmt,
                            fps,
                            pixels.shape,
                        )
                    )
                writer(pixels)
            del pixels
    summary = {
        "frames": len(selected),
        "first": selected[0],
        "last": selected[-1],
        "step": selected.step,
        "format": fmt,
        "stages": first,
        "source_frames": source.count,
    }
    if fmt != "exr":
        summary.update(fps=fps, movie="output." + movie.FORMATS[fmt], proxy=proxy)
    return summary


def convert(
    paths,
    output,
    *,
    options=None,
    frames=None,
    fmt="exr",
    fps="24",
    jobs=1,
    batch=False,
    keep_going=False,
    exif=False,
    proxy=False,
    check=None,
):
    if type(jobs) is not int or not 1 <= jobs <= 4:
        raise ValueError("Choose 1–4 parallel frames")
    if fmt not in ("exr", *movie.FORMATS) or (proxy and fmt == "exr"):
        raise ValueError(
            "Choose EXR or a supported movie format. Proxies require a movie."
        )
    if fmt != "exr":
        fps = movie.rate(fps)
    recipe = Recipe(options or Options(), check=check)
    expanded = []
    for path in map(Path, paths):
        try:
            expanded.extend((f, None) for f in sources.expand([path], batch))
        except (ValueError, OSError) as exc:
            if not keep_going:
                raise
            expanded.append((path, str(exc)))
    if not expanded:
        raise ValueError("Choose at least one source")
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new destination folder")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pictureformer-", dir=output.parent) as tmp:
        root = Path(tmp)
        # Split the budget between inputs OR frames. Never create jobs squared.
        parallel_clips = len(expanded) > 1
        frame_jobs = 1 if parallel_clips else jobs

        def run_clip(index_path):
            i, (path, problem) = index_path
            start = perf_counter()
            item = {"index": i, "source": path.name}
            try:
                if problem:
                    raise ValueError(problem)
                if check:
                    check(path)
                src = sources.Source(path, check=check)
                folder = root / f"{i:04d}-{path.stem[:48]}"
                with TemporaryDirectory(prefix=".clip-", dir=root) as work:
                    summary = _clip(
                        src,
                        recipe,
                        Path(work),
                        frames,
                        fmt,
                        fps,
                        frame_jobs,
                        exif,
                        proxy,
                    )
                    if not parallel_clips and not batch:
                        for f in list(Path(work).iterdir()):
                            f.rename(root / f.name)
                        folder = root
                    else:
                        Path(work).rename(folder)
                item.update(summary, folder=str(folder.relative_to(root)))
            except ERRORS as exc:
                if not keep_going:
                    raise
                item["error"] = str(exc)
            item["seconds"] = round(perf_counter() - start, 4)
            return item

        results = list(
            ordered(run_clip, enumerate(expanded), jobs if parallel_clips else 1)
        )
        failures = sum("error" in item for item in results)
        report = {
            "clips": results,
            "failed": failures,
            "frames": sum(v.get("frames", 0) for v in results),
        }
        _json(root / "manifest.json", report)
        if output.exists() or output.is_symlink():
            raise FileExistsError("Destination appeared during processing")
        root.rename(output)
    return dict(output=str(output), **report)
