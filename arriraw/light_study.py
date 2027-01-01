# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = [
#     "rawpy==0.26.1", "pillow>=11", "matplotlib>=3.9", "colour-science==0.4.7",
#     "spektrafilm @ https://github.com/andreavolpato/spektrafilm/archive/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc.tar.gz#sha256=b2aca043227bb76f7f09eef4466cd8f9410f0cd5832ae2f4d045b80cb13b328f",
#     "OpenEXR>=3.3,<4", "opencolorio>=2.5,<3",
# ]
# [tool.uv]
# exclude-dependencies = ["pyside6", "qtpy", "napari", "pyconify"]
# ///
# SPDX-License-Identifier: GPL-3.0-only
"""Build a self-contained field study using the developer's two film paths."""

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from arriraw import film_layers as film
from arriraw.light_cases import CASES

STOPS = (-2, 0, 2, 4)
TROY = "https://mastodon.art/@troy_s/"
LUMA = np.array([0.2126, 0.7152, 0.0722])


def camera_fit(xyz_to_raw):
    """LibRaw cam_xyz_coeff normalization with AWG4's D65 basis."""
    import colour

    rows = xyz_to_raw @ colour.RGB_COLOURSPACES["ARRI Wide Gamut 4"].matrix_RGB_to_XYZ
    return np.linalg.inv(rows / rows.sum(axis=1, keepdims=True))


def decode(path):
    import rawpy

    with rawpy.imread(str(path)) as raw:
        # Whole CFA periods. Every block has the same number of samples per
        # channel as the others. Both green planes share the green WB factor.
        tile = {2: 4, 6: 6}[len(raw.raw_pattern)]
        a = raw.raw_image_visible
        h, w = np.array(a.shape) // tile
        records = np.zeros((h, w, 3), dtype="f")
        count = np.zeros(3)
        saturated = np.zeros((h, w), bool)
        black = raw.black_level_per_channel
        # Preserve the shared code-value scale independently of the more
        # conservative sensor threshold for rejecting possibly clipped probes.
        levels = raw.camera_white_level_per_channel
        limits = [
            min(raw.white_level, levels[i])
            if levels is not None and i < len(levels) and levels[i] > offset
            else raw.white_level
            for i, offset in enumerate(black)
        ]
        gains = np.array(raw.camera_whitebalance[:3])
        gains /= gains[1]
        colors = raw.raw_colors_visible[:tile, :tile]
        for (y, x), c in np.ndenumerate(colors):
            channel = b"RGB".index(raw.color_desc[c])
            v = a[y : h * tile : tile, x : w * tile : tile]
            saturated |= v >= limits[c]
            records[..., channel] += (v.astype("f") - black[c]) / (
                raw.white_level - black[c]
            )
            count[channel] += 1
        records *= (gains / count).astype("f")
        transform = camera_fit(raw.rgb_xyz_matrix[:3].astype(float))
        turn = {0: 0, 3: 2, 5: 1, 6: 3}[raw.sizes.flip]
        info = {
            "code_scale_white": raw.white_level,
            "clip_thresholds": limits,
            "black_levels": black,
            "wb": gains.tolist(),
            "bin_size": tile,
        }
        return np.rot90(records, turn), np.rot90(saturated, turn), transform, info


def window(image, box):
    x, y, w, h = box
    if (
        min(x, y) < 0
        or min(w, h) < 1
        or x + w > image.shape[1]
        or y + h > image.shape[0]
    ):
        raise ValueError(f"Outside the decoded frame {box}")
    return image[y : y + h, x : x + w]


def patch_means(scan, boxes):
    # Read the float plate before quantization or the browser's scaling.
    return [(window(scan, b).astype(float) ** 2.4 @ LUMA).mean() for b in boxes]


def contrast(scan, boxes):
    first, second = patch_means(scan, boxes)
    if first + second == 0:
        raise ValueError("Both probes black")
    return float((first - second) / (first + second))


def sensitivity(scan, boxes):
    """Extrema for independent one-pixel offsets of each rectangle."""
    means = []
    for x, y, w, h in boxes:
        positions = [
            window(scan, (x + dx, y + dy, w, h))
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
        ]
        means.append([(p.astype(float) ** 2.4 @ LUMA).mean() for p in positions])
    a, b = np.array(means[0])[:, None], np.array(means[1])[None, :]
    if np.any(a + b == 0):
        raise ValueError("Both probes black")
    values = (a - b) / (a + b)
    return [float(values.min()), float(values.max())]


def veil(scan):
    """Test a fixed additive floor in normalized linear display RGB."""
    linear = np.clip(scan.astype(float), 0, 1) ** 2.4
    y = (linear @ LUMA)[..., None]
    coloured = y + 3 * (linear - y)
    # A neutral additive term commutes with the linear saturation operation.
    # Only the location of the floor changes. The upper limit is shared.
    floor, transmission = 0.12, 0.45
    before = floor + transmission * np.maximum(coloured, 0)
    after = np.maximum(floor + transmission * coloured, 0)
    violation = float((after.min(axis=-1) < floor - 1e-6).mean())
    return (
        np.minimum(before, 1) ** (1 / 2.4),
        np.minimum(after, 1) ** (1 / 2.4),
        violation,
    )


def link(label, url):
    return {"label": label, "url": url}


def pair(name, a, b, explain):
    return {
        "name": name,
        "a": a,
        "b": b,
        "explain": explain,
        "results": {},
        "images": {},
    }


def save_image(folder, key, scan):
    from PIL import Image

    if not np.isfinite(scan).all():
        raise ValueError("Non-finite plate")
    out = Image.fromarray(np.uint8(np.clip(scan * 255 + 0.5, 0, 255)))
    out.save(folder / key, lossless=True, method=2)
    return key


def photo(case, path, folder):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != case["sha"]:
            raise ValueError(f"Expected the original linked RAW for {case['name']}")
    full, sat, m, info = decode(path)
    rgb = window(full, case["crop"])
    x, y, w, h = case["crop"]
    boxes = [(i - x, j - y, a, b) for i, j, a, b in case["boxes"]]
    normalized = [[i / w, j / h, a / w, b / h] for i, j, a, b in boxes]
    scene = {k: case[k] for k in ("name", "source", "question", "note")}
    scene.update(
        boxes=normalized,
        focus=[0.78, 0.5],
        links=[
            link("Original RAW", "https://discuss.pixls.us/t/" + case["topic"]),
            link(
                "Adapted · CC BY-SA 4.0",
                "https://creativecommons.org/licenses/by-sa/4.0/",
            ),
            link(
                "spektrafilm",
                "https://github.com/andreavolpato/spektrafilm/tree/" + film.REVISION,
            ),
        ],
    )
    record = {
        "sha256": case["sha"],
        "sensor": info,
        "matrix": m.tolist(),
        "crop": case["crop"],
        "boxes": case["boxes"],
        "stops": {},
    }
    if boxes:
        scene["links"].append(link("Sobotka’s prediction", TROY + "117298558191090364"))
        scene["focus"] = [
            float(np.mean([b[i] + b[i + 2] / 2 for b in normalized])) for i in [0, 1]
        ]
        scene["pairs"] = [
            pair("Full film comparison", "Native", "Fit + spectral", case["finding"]),
            pair("Matrix only", "Native", "Fit only", case["control"]),
        ]
        for box in case["boxes"]:
            bx, by, bw, bh = box
            if window(sat, (bx - 1, by - 1, bw + 2, bh + 2)).any():
                raise ValueError("Clipped RAW probe")
        record["below_zero"] = [
            float((window(full, box) @ m.T < 0).any(-1).mean()) for box in case["boxes"]
        ]
    else:
        scene["links"].extend(
            [
                link(
                    "Petrikas’s post",
                    "https://mastodon.online/@petrikas/117603927813548070",
                ),
                link("Sobotka on haze", TROY + "117707325281106234"),
            ]
        )
        scene["pairs"] = [
            pair(
                "Saturation through haze",
                "Floor before haze",
                "Floor after haze",
                "A 3× saturation boost can put a channel below the added light. Flooring the object first preserves that light. The measurement tests this boundary. The sense of depth is yours to judge.",
            )
        ]
    for ev in STOPS:
        print(case["name"], ev, flush=True)
        prefix = f"{path.stem}_{ev}_"
        src = rgb * 2.0**ev
        native = film.render(src, "native")["spektrafilm"]
        if not boxes:
            a, b, breach = veil(native)
            comp = scene["pairs"][0]
            comp["images"][ev] = [
                save_image(folder, prefix + str(i) + ".webp", s)
                for i, s in enumerate((a, b))
            ]
            comp["results"][ev] = (
                f"Pixels below the veil in any channel · before 0% · after {breach:.1%}."
            )
            record["stops"][ev] = {"below_floor": breach}
            continue
        key = save_image(folder, prefix + "native.webp", native)
        base = contrast(native, boxes)
        row = {"native": base, "ranges": {"native": sensitivity(native, boxes)}}
        row["mean_y"] = {"native": patch_means(native, boxes)}
        for route, comp in zip(("fit", "matrix"), scene["pairs"], strict=True):
            image = film.render(src, route, camera_fit=m)["spektrafilm"]
            comp["images"][ev] = [
                key,
                save_image(folder, prefix + route + ".webp", image),
            ]
            row[route] = contrast(image, boxes)
            row["ranges"][route] = sensitivity(image, boxes)
            row["mean_y"][route] = patch_means(image, boxes)
            comp["results"][ev] = (
                f"Signed contrast · Native {base:+.3f} · {comp['b']} {row[route]:+.3f}. "
                "Positive means probe 1 is brighter. The magnitude gives relative separation."
            )
        record["stops"][ev] = row
    return scene, record


def blue_ramp(ev, samples=1025):
    """Exponential filter over blue, plus a small constant neutral veil."""
    import colour

    rec = colour.RGB_COLOURSPACES
    matrix = (
        rec["ITU-R BT.709"].matrix_XYZ_to_RGB @ rec["ITU-R BT.2020"].matrix_RGB_to_XYZ
    )
    t = np.linspace(0, 1, samples)
    source = np.full((samples, 3), 0.025)
    source[:, 2] += 0.8 * 2.0**ev * np.exp(-5 * t)
    red = (source @ matrix.T)[:, 0]
    return t, red, np.maximum(red, 0)


def graph(folder, ev):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    t, signed, floored = blue_ramp(ev)
    panels = []
    for side, values in enumerate([signed, floored]):
        fig = Figure(figsize=(11.2, 7.2), facecolor="#161617", dpi=110)
        canvas = FigureCanvasAgg(fig)
        fig.subplots_adjust(
            left=0.11, right=0.955, bottom=0.115, top=0.765, hspace=0.62
        )
        fig.text(0.11, 0.91, "Blue through a filter", color="#fff7ec", size=23)
        fig.text(
            0.11,
            0.855,
            "BT.2020  →  BT.709       /       linear light       /       1,025 samples",
            color="#c5beb4",
            size=13,
        )
        axes = fig.subplots(2, 1)
        for ax, x, curve, title, limits in [
            (
                axes[0],
                t,
                values,
                "Red channel",
                (min(-0.008, signed.min() * 1.08), 0.035),
            ),
            (
                axes[1],
                t[1:],
                np.diff(values) * 1024,
                "Local slope",
                (-0.003, np.diff(signed).max() * 1120),
            ),
        ]:
            ax.set_facecolor("#161617")
            ax.set_title(title, loc="left", color="#fff7ec", pad=10, fontsize=15)
            ax.tick_params(colors="#bfb7b2", length=0, pad=7, labelsize=11)
            ax.spines[:].set_visible(False)
            ax.set(xlim=(0, 1), ylim=limits)
            ax.grid(color="#343232")
            ax.axhline(0, color="#b6aea2", lw=1, ls="--")
            ax.plot(x, curve, color="#ffae62" if ax is axes[0] else "#96d4fd", lw=3)
            if (signed < 0).any():
                ax.axvline(np.interp(0, signed, t), color="#ded3c6", ls=":", lw=1.5)
        axes[1].set_xlabel("Distance through filter", color="#bfb7b2", fontsize=12)
        key = f"blue_{ev}_{side}.png"
        canvas.print_png(folder / key)
        panels.append(key)
    return panels


def gradient_study(folder):
    comparison = pair(
        "Blue attenuation",
        "Signed matrix",
        "Matrix + zero floor",
        "The signed matrix preserves the smooth exponential. A zero floor creates the corner at the dotted line. At −2 EV neither route crosses zero. Only the blue source varies.",
    )
    for ev in [-2, 0, 2]:
        t, signed, floored = blue_ramp(ev)
        comparison["images"][ev] = graph(folder, ev)
        comparison["results"][ev] = (
            f"{int((signed < 0).sum())} of {len(t)} red samples lie below zero before the floor. "
            f"The floor makes {int((np.diff(floored) == 0).sum())} intervals flat."
        )
    return {
        "name": "06  /  Crossing zero",
        "source": "Analytical control · linear RGB",
        "question": "Which slope takes a sudden jump?",
        "note": "Read the red trace above and its slope below. Switch between solo views at 0 EV. This diagram isolates the matrix and a clamp.",
        "focus": [0.25, 0.5],
        "pairs": [comparison],
        "links": [
            link("Sobotka’s blue test", TROY + "117452277875560339"),
            link("Follow-up", TROY + "117452277891225988"),
        ],
    }


def pack(folder, scenes, report):
    css = (ROOT / "src/darkroom.css").read_text()
    styles = (
        css[: css.index(".shell {")]
        + css[css.index("/* Sofia Sans Extra Condensed via Fontsource") :]
    )
    template = (ROOT / "arriraw/light_study.html").read_text()
    names = {
        name
        for scene in scenes
        for comp in scene["pairs"]
        for keys in comp["images"].values()
        for name in keys
    }
    images = {}
    for key in sorted(names):
        data = base64.b64encode((folder / key).read_bytes()).decode("ascii")
        images[key] = "data:image/" + key.rsplit(".", 1)[1] + ";base64," + data
    bundle = json.dumps({"scenes": scenes, "images": images}, allow_nan=False).replace(
        "<", "\\u003c"
    )
    html = template.replace("/*DARKROOM*/", styles).replace("/*STUDY*/", bundle)
    (folder / "measurements.json").write_text(
        json.dumps(
            {"spektrafilm": film.REVISION, "scenes": scenes, "measurements": report},
            allow_nan=False,
            indent=2,
        )
        + "\n"
    )
    (folder / "Neon studies.html").write_text(html)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "sources", type=Path, help="Local folder with the five original RAW files"
    )
    parser.add_argument(
        "output", type=Path, help="New folder for the offline viewer and measurements"
    )
    args = parser.parse_args()
    for case in CASES:
        if not (args.sources / case["file"]).is_file():
            parser.error(
                f"Missing {case['file']} from https://discuss.pixls.us/t/{case['topic']}"
            )
    args.output.mkdir(mode=0o700)
    scenes, report = [], {}
    for case in CASES:
        scene, record = photo(case, args.sources / case["file"], args.output)
        scenes.append(scene)
        report[case["file"]] = record
    scenes.append(gradient_study(args.output))
    pack(args.output, scenes, report)


if __name__ == "__main__":
    main()
