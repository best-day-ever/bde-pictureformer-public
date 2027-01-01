"""Generate all Pictureformer artifacts. Only write the named outputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import shutil

import numpy as np

from src.browser import file_tools, notices
from src.hosts import dctl, fusion, javascript, nuke
from src.model import PRESETS, evaluate
from src.plates import DIRECTORY, PLATES, catalog
from src.references import SPEKTRAFILM_CUBE, references
from src.studies import image_studies

ROOT = Path(__file__).resolve().parent
EDGE = 65
PREFIX = "Pictureformer_01"


def write_cube(path, contrast):
    # File order is B, G, R with R changing fastest.
    grid = np.linspace(0, 1, EDGE)
    with path.open("w", encoding="ascii", newline="\n") as out:
        out.write(f"# {path.stem}\n# LogC3 EI800 AWG3 full -> Rec709 D65 gamma 2.4 full\n")
        out.write(f"LUT_3D_SIZE {EDGE}\n")
        for group in np.array_split(grid, 5):
            rgb = np.stack(np.meshgrid(group, grid, grid, indexing="ij"), axis=-1)[..., ::-1]
            result = evaluate(rgb.reshape(-1, 3), pf_source=5, pf_basis=0, pf_slope=contrast)
            if not np.all(np.isfinite(result) & (result >= 0) & (result <= 1)):
                raise ArithmeticError(f"Unbounded cube {path.name}")
            np.savetxt(out, result, fmt="%.7f")


def render_page(name, extra=""):
    source = ROOT / "src"
    template = (source / name).read_text(encoding="utf-8")
    slots = {
        "DARKROOM": (source / "darkroom.css").read_text(encoding="utf-8"),
        "SPHERE": (source / "sphere.js").read_text(encoding="utf-8"),
        "MODEL": javascript() + extra,
    }
    if name == "playground.html":
        slots.update(FILE_TOOLS=file_tools(), EXR_NOTICES=notices())
    for key, value in slots.items():
        marker = f"/*{key}*/"
        if template.count(marker) != 1:
            raise ValueError(f"Expected one {key} insertion point in {name}")
        template = template.replace(marker, value.rstrip())
    return template.encode("utf-8")


def build(dest, check=False, inline=False, reference_dir=None):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        exports = base / "exports"
        exports.mkdir()
        docs = base / "docs"
        docs.mkdir()
        (docs / ".nojekyll").touch()
        (docs / "plates").mkdir()
        shutil.copyfile(DIRECTORY / "sources.json", docs / "plates" / "sources.json")
        for key in PLATES:
            shutil.copyfile(DIRECTORY / f"{key}.raw", docs / "plates" / f"{key}.raw")
        (docs / "spektrafilm").mkdir()
        for path in (SPEKTRAFILM_CUBE, "spektrafilm/SPEKTRAFILM_LICENSE.txt", "spektrafilm/CHANGELOG.txt"):
            shutil.copyfile(ROOT / "docs" / path, docs / path)
        extra = "\n" + catalog(inline) + "\n" + references(reference_dir, inline=inline, docs=docs)
        (docs / "index.html").write_bytes(render_page("playground.html", extra))
        studies = image_studies(docs, inline)
        (docs / "why.html").write_bytes(render_page("why.html", "\n" + studies))
        for ext, make in [("dctl",dctl), ("nk",nuke), ("setting",fusion)]:
            (exports / f"{PREFIX}.{ext}").write_bytes(make().encode())
        for preset, contrast in PRESETS.items():
            write_cube(exports / f"{PREFIX}_LogC3_{preset}.cube", contrast)
        meta = {
            "version": "01",
            "output": "Rec.709 D65 gamma 2.4 full range",
            "lut": {"input": "ARRI LogC3 EI800 full range", "basis": "AWG3", "formation": "Direct",
                    "contrast": PRESETS, "edge": EDGE, "interpolation": "tetrahedral"},
            "sha256": {p.relative_to(base).as_posix():sha256(p.read_bytes()).hexdigest()
                       for p in sorted(base.rglob("*")) if p.is_file()},
        }
        (exports / "manifest.json").write_bytes((json.dumps(meta, indent=2)+"\n").encode())
        changed = []
        for f in sorted(base.rglob("*")):
            if not f.is_file():
                continue
            target = dest / f.relative_to(base)
            if target.is_file() and target.read_bytes() == f.read_bytes():
                continue
            if check:
                changed.append(str(target))
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f.read_bytes())
        if changed:
            raise SystemExit("Missing or stale files\n" + "\n".join(changed))
    print("Checked" if check else "Generated", "3 host nodes, 4 LUTs, playground, Why article and manifest")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true", help="Compare with a clean rebuild")
    parser.add_argument("--inline", action="store_true", help="Embed Bayer crops and the bundled spektrafilm table")
    parser.add_argument("--reference-dir", type=Path, help="Embed the five external tables for a private offline copy")
    args = parser.parse_args()
    if args.inline and args.out.resolve() == ROOT:
        parser.error("Choose a separate --out directory for the large inline build")
    if args.reference_dir and (args.out.resolve().is_relative_to(ROOT) or not args.inline):
        parser.error("Use --inline and --out outside the repo for private reference data")
    build(args.out, args.check, args.inline, args.reference_dir)
