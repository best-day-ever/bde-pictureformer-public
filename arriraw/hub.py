# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "OpenEXR>=3.3,<4", "pillow>=10", "scipy>=1.11", "opencolorio>=2.5,<3", "rawpy==0.28.0", "mcp>=1.14,<2"]
# ///
"""Pictureformer • camera RAW, colour development, float EXR and movies."""

import argparse
import json
import sys
from contextlib import nullcontext
from dataclasses import fields
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arriraw import (
    color,
    develop,
    encode,
    jobs,
    metal,
    movie,
    rawtoaces,
    sources,
)
from arriraw.options import ASSETS, Options, Recipe, catalog, controls


def add_development(p):
    group = p.add_argument_group("OCIO at exposed RGB")
    group.add_argument(
        "--ocio-config", help="studio (default), or a trusted .ocio/.ocioz file"
    )
    group.add_argument(
        "--from",
        "--input-space",
        dest="input_space",
        help="EXR encoding or your calibrated linear camera RGB space",
    )
    group.add_argument(
        "--to",
        "--output-space",
        dest="output_space",
        help="Destination space or role, e.g. ACEScg. RAW stills use RAWtoACES by default.",
    )
    group.add_argument(
        "--display",
        help="Display device for a baked view (default is config's first display)",
    )
    group.add_argument(
        "--view", help="Bake this display view instead of a colour-space transform"
    )
    group = p.add_argument_group("Official RAWtoACES for stills")
    group.add_argument(
        "--rta-matrix",
        choices=rawtoaces.MATRICES,
        help="Camera transform method (default auto)",
    )
    group.add_argument(
        "--rta-custom-matrix",
        nargs=9,
        type=float,
        metavar="M",
        help="Camera to AP0 coefficients with --rta-matrix custom",
    )
    group.add_argument(
        "--rta-illuminant",
        help="Spectral white balance, e.g. D55 or 3200K (default uses camera metadata)",
    )
    group.add_argument("--rta-wb", nargs=4, type=float, metavar=("R", "G", "B", "G2"))
    group.add_argument(
        "--rta-headroom", type=float, help="Linear multiplier (default 6)"
    )
    group.add_argument("--rta-demosaic", choices=rawtoaces.DEMOSAICS)
    group.add_argument(
        "--rta-highlight",
        type=int,
        choices=range(10),
        help="0 clip, 1 unclip, 2 blend, 3–9 rebuild",
    )
    p.add_argument("--mode", choices=("manual", "direct", "arri", "dye", "spektrafilm"))
    p.add_argument("--comparison", choices=develop.film_layers.COMPARISONS)
    p.add_argument("--look", choices=tuple(develop.looks.PRESETS))
    p.add_argument(
        "--timing", choices=tuple(develop.pipe.PRINTS), help="Dye printer timing"
    )
    p.add_argument(
        "--stage", default="output", help="output, all, or a stage from 'controls'"
    )
    p.add_argument("--order", choices=("lsb", "rdd54"))
    p.add_argument("--cfa", choices=("RGGB", "GRBG", "GBRG", "BGGR"))
    p.add_argument("--exr-transfer", choices=("linear",))
    for name in ASSETS:
        p.add_argument(
            "--" + name,
            metavar="FILE",
            help={
                "resolve": "Matching AWG4 LogC4 reference EXR",
                "reveal": "Pinned REVEAL LUT",
                "dark": "Dark offset .npy",
                "flat": "Flat multiplier .npy",
                "recipe": "Replay an exported recipe",
            }[name],
        )
    for action in ("enable", "bypass"):
        p.add_argument(
            "--" + action,
            action="append",
            default=[],
            choices=develop.pipe.BYPASS,
            help="Repeat to adjust individual bypass switches",
        )
    p.add_argument(
        "--neutral",
        type=float,
        nargs=2,
        metavar=("Y", "X"),
        help="Pick 18%% grey at normalized coordinates",
    )
    p.add_argument(
        "--settings",
        type=json.loads,
        default={},
        metavar="JSON",
        help="Object of developer overrides",
    )
    p.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Repeat for any control. Use JSON numbers or arrays, e.g. ev=1, method=edge, wb=[2,1,1.4]",
    )


def options(args):
    opts = Options(**{f.name: getattr(args, f.name) for f in fields(Options)})
    if not isinstance(opts.settings, dict):
        raise TypeError("--settings requires a JSON object")
    for pair in args.set:
        key, sep, value = pair.partition("=")
        if not (key and sep and value):
            raise ValueError("Expected --set KEY=VALUE")
        try:
            opts.settings[key] = json.loads(value)
        except json.JSONDecodeError:
            opts.settings[key] = value
    return opts


def parser():
    cli = argparse.ArgumentParser(prog="pictureformer", description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    p = sub.add_parser(
        "controls", help="Discover formats, looks, ranges, modes and source defaults"
    )
    p.add_argument("input", nargs="?")
    p.add_argument("--frame", type=int)
    add_development(p)
    for name, description in (
        ("inspect", "Read metadata to JSON"),
        ("convert", "Develop files, sequences and clips"),
    ):
        p = sub.add_parser(name, help=description, description=description)
        p.add_argument("inputs", nargs="+", help="Files or numbered sequence folders")
        p.add_argument(
            "--batch",
            action="store_true",
            help="Treat files inside each folder independently",
        )
        p.add_argument(
            "--frames",
            "--frame",
            help="Zero-based N, START:STOP[:STEP] (exclusive stop), or all. Default recipe frame or 0.",
        )
        if name == "inspect":
            p.add_argument(
                "--no-exif",
                action="store_true",
                help="Skip optional ExifTool capture tags",
            )
        else:
            p.add_argument(
                "-o",
                "--output",
                required=True,
                help="New folder for pixels and per-frame JSON recipes",
            )
            p.add_argument("--format", choices=("exr", *movie.FORMATS), default="exr")
            p.add_argument(
                "--fps",
                default="24",
                help="Movie playback rate, including fractions like 24000/1001",
            )
            p.add_argument(
                "--proxy",
                action="store_true",
                help="Use the developer's reduced preview for a movie",
            )
            p.add_argument(
                "--jobs",
                type=int,
                choices=range(1, 5),
                default=1,
                help="Concurrent sources, or frames for one clip",
            )
            p.add_argument(
                "--keep-going",
                action="store_true",
                help="Record failed sources and continue. Exits 1 for any failure.",
            )
            p.add_argument(
                "--exif",
                action="store_true",
                help="Include allowlisted still camera tags in recipes",
            )
            add_development(p)
    p = sub.add_parser("ui", help="Open the interactive developer")
    develop.add_playback(p)
    p.add_argument("input")
    p.add_argument("--frame", type=int)
    p.add_argument(
        "--folder",
        type=Path,
        default=Path.home() / "Pictures" / "Pictureformer",
        help="Interactive export folder",
    )
    p.add_argument("--no-browser", action="store_true")
    add_development(p)
    p = sub.add_parser(
        "ocio",
        help="List OCIO spaces and display views",
    )
    p.add_argument("action", nargs="?", choices=("list",), default="list")
    p.add_argument(
        "--ocio-config", default="studio", help="studio or a trusted config file"
    )
    p = sub.add_parser("mcp", help="Run the local stdio MCP server")
    p.add_argument(
        "--ocio-config", help="Optional trusted configuration for this server"
    )
    p.add_argument(
        "--input-root",
        required=True,
        action="append",
        type=Path,
        help="Allowed source folder, repeatable",
    )
    p.add_argument(
        "--output-root", required=True, type=Path, help="Existing folder for new jobs"
    )
    for name, help_text in (
        ("encode", "Create synthetic camera RAW from EXR"),
        ("measure", "Measure ALEXA 35 against a Resolve export"),
    ):
        sub.add_parser(name, help=help_text)
    return cli


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "measure":
        from arriraw import measure

        sys.argv = ["pictureformer measure", *argv[1:]]
        return measure.main()
    try:
        if argv and argv[0] == "encode":
            data = encode.run(encode.settings(argv[1:]))
        else:
            args = parser().parse_args(argv)
            if args.command == "mcp":
                from arriraw.server import serve

                return serve(args.input_root, args.output_root, args.ocio_config)
            if args.command == "ui":
                recipe = Recipe(options(args))
                source = sources.Source(args.input)
                with metal.accelerated() if args.renderer != "cpu" else nullcontext():
                    engine, settings, comparison = recipe.prepare(
                        source, args.frame, controls=True
                    )

                def load_frame(index):
                    # The initial patch sets the viewer controls once for the clip.
                    return recipe.prepare(
                        source, index, controls=True, sample_neutral=False
                    )[0]

                mode = args.mode or ("manual" if args.recipe else "direct")
                if settings["output"] == "spektrafilm":
                    mode = "spektrafilm"
                initial = {"mode": mode, "options": settings, "comparison": comparison}
                stage = recipe.stage()
                if stage != "output":
                    if stage not in develop.config(engine, initial)["labels"]:
                        raise ValueError("Choose one inspection stage for this source")
                    initial["stage"] = stage
                develop.serve(
                    engine,
                    initial,
                    args.folder,
                    not args.no_browser,
                    load=load_frame if source.count > 1 else None,
                    cache_mb=args.cache_mb,
                    fps=args.fps,
                    renderer=args.renderer,
                    stream=args.stream,
                )
                return 0
            if args.command == "ocio":
                data = color.catalog(args.ocio_config)
            elif args.command == "controls":
                data = (
                    controls(args.input, options(args), args.frame)
                    if args.input
                    else catalog()
                )
            elif args.command == "inspect":
                data = sources.inspect(
                    args.inputs, args.frames, args.batch, not args.no_exif
                )
            else:
                data = jobs.convert(
                    args.inputs,
                    args.output,
                    options=options(args),
                    frames=args.frames,
                    fmt=args.format,
                    fps=args.fps,
                    jobs=args.jobs,
                    batch=args.batch,
                    keep_going=args.keep_going,
                    exif=args.exif,
                    proxy=args.proxy,
                )
        print(json.dumps(data, indent=2, allow_nan=False))
        return 1 if data.get("failed") else 0
    except jobs.ERRORS as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
