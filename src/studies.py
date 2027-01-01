"""Exact, ungraded excerpts from the existing EXRs for the Why article."""
import base64
from hashlib import sha256
import json
from pathlib import Path

from .plates import DIRECTORY, PLATES, read_plate


# Visible region in the study EXR, in source pixels from top left. The two
# extra sites around the LED crop let every output pixel use a full 5x5 filter.
CROPS = {
    # key                plate      left  top   w    h  border
    "skyline":          ("shanghai", 380, 402, 896, 504, 0),
    "leds":             ("shop",    1708,  14, 224, 126, 2),
    "eyepiece":         ("light",    850, 280, 224, 126, 0),
    "backlight":        ("machine",  500, 140, 896, 504, 0),
    "portrait":         ("light",    736, 120, 896, 504, 0),
}


def image_studies(docs, inline=False):
    """Ship only the displayed pixels. The standalone article needs no network."""
    catalog = {}
    for key, (plate, x, y, w, h, border) in CROPS.items():
        _, _, width, height, *_ = PLATES[plate]
        if x < border or y < border or x+w+border > width or y+h+border > height:
            raise ValueError(f"{key} extends outside {plate}")
        _, image = read_plate((DIRECTORY / f"{plate}.exr").read_bytes(), width, height)
        crop = image[y-border:y+h+border, x-border:x+w+border]
        data = crop.astype("<f2", copy=False).tobytes()
        item = catalog[key] = dict(plate=plate, x=x, y=y, w=w, h=h, border=border,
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
        (source / "bayer.js").read_text(),
        (source / "studies.js").read_text(),
    ])
