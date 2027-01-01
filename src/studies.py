"""Make small, byte-exact Bayer crops for the illustrated article."""
import base64
from hashlib import sha256
import json
from pathlib import Path

from .plates import PLATES, read_plate


# x, y, w, h in preview pixels, except for the reconstruction detail which
# uses actual photosite coordinates with a two-site filter border.
CROPS = {
    "market":    ("seoul",    654,  816, 896, 504, 0),
    "detail":    ("leaves",  1490, 1346, 224, 126, 2),
    "tube":      ("neon",     562,  354, 224, 126, 0),
    "backlight": ("leaves",   420,  390, 896, 504, 0),
    "portrait":  ("plumage",  600,  146, 896, 504, 0),
}


def image_studies(docs, inline=False):
    """Ship only the measured sites needed for each comparison."""
    catalog = {}
    for key, (plate, x, y, w, h, border) in CROPS.items():
        mosaic = read_plate(plate)
        source = PLATES[plate]
        step = 1 if border else 2
        left, top = x*step-border, y*step-border
        width, height = w*step+2*border, h*step+2*border
        if min(left, top) < 0 or left % 2 or top % 2 or (border and source["cfa"] != "RGGB"):
            raise ValueError(f"{key} must start on the expected Bayer phase")
        crop = mosaic[top:top+height, left:left+width]
        if crop.shape != (height, width):
            raise ValueError(f"{key} extends outside {plate}")
        data = crop.tobytes()
        item = catalog[key] = dict(plate=plate, x=x, y=y, w=w, h=h, border=border,
                                   cfa=source["cfa"], black=source["black"], scale=source["scale"],
                                   digest=sha256(data).hexdigest())
        if inline:
            item["inline"] = base64.b64encode(data).decode("ascii")
        else:
            (docs / "studies").mkdir(exist_ok=True)
            (docs / "studies" / f"{key}.bin").write_bytes(data)

    source = Path(__file__).parent
    return "\n".join([
        "const studies = " + json.dumps(catalog) + ";",
        "const acesTables = " + (source / "aces-tables.json").read_text().strip() + ";",
        (source / "aces.js").read_text(),
        (source / "camera.js").read_text(),
        (source / "bayer.js").read_text(),
        (source / "studies.js").read_text(),
    ])
