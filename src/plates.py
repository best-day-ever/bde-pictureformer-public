"""Pinned 16-bit Bayer crops. Build the picker thumbnails separately from the input."""
import base64
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from .model import evaluate

DIRECTORY = Path(__file__).resolve().parents[1] / "docs" / "plates"
PLATES = json.loads((DIRECTORY / "sources.json").read_text(encoding="utf-8"))
NOTES = {
    "neon": "Compare the blue tube with its halo at +2 EV. Parts of the tube already reach sensor white.",
    "seoul": "Try +3 EV and follow the lettering into the glow at Gwangjang Market.",
    "leaves": "Raise exposure two stops and compare the folds of the blue-lit leaves with Mix Off.",
    "plumage": "Look for fine feather detail against blue in daylight. Unity gains leave the camera’s colour cast intact.",
}


def read_plate(key):
    source = PLATES[key]
    data = (DIRECTORY / f"{key}.raw").read_bytes()
    _, _, w, h = source["crop"]
    if (w % 2 or h % 2 or len(data) != 2*w*h or source["cfa"] not in ("RGGB", "GBRG")
            or sha256(data).hexdigest() != source["digest"]):
        raise ValueError(f"Unexpected Bayer crop: {key}")
    return np.frombuffer(data, "<u2").reshape(h, w)


def thumbnail(mosaic, source):
    # Centre crop 100 × 54 Bayer tiles for the strip only. The viewer works
    # directly from the uint16 file and never uses the thumbnail for sampling.
    h, w = (n // 2 for n in mosaic.shape)
    scale = min(w/100, h/54)
    rows = ((np.arange(54)-26.5)*scale + h/2).astype(int)[:, None] * 2
    cols = ((np.arange(100)-49.5)*scale + w/2).astype(int) * 2
    rgb = np.zeros((54, 100, 3))
    for i, channel in enumerate(source["cfa"]):
        counts = mosaic[rows+i//2, cols+i%2].astype(float)
        rgb[..., "RGB".index(channel)] += counts - source["black"][i]
    rgb[..., 1] *= .5
    code = evaluate(rgb / source["scale"], pf_ev=2)
    preview = np.where(code <= .09047385, 12.92*code**2.4, 1.055*code-.055)
    return base64.b64encode(np.rint(np.clip(preview, 0, 1)*255).astype("u1")).decode("ascii")


def catalog(embedded=False):
    items = {}
    for key, source in PLATES.items():
        mosaic = read_plate(key)
        h, w = (n // 2 for n in mosaic.shape)
        item = dict(source, title=key.title(), kind=source["camera"], w=w, h=h,
                    origin=0, note=NOTES[key], bytes=mosaic.nbytes, thumb=thumbnail(mosaic, source))
        if embedded:
            item["inline"] = base64.b64encode(mosaic).decode("ascii")
        items[key] = item
    decoder = Path(__file__).with_name("camera.js").read_text(encoding="utf-8")
    return "const plates = " + json.dumps(items, indent=2) + ";\n" + decoder
