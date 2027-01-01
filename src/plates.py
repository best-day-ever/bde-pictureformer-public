"""Prepare the five known half-float plates for lazy loading. No network I/O."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import struct
import numpy as np
from .model import evaluate

DIRECTORY = Path(__file__).resolve().parents[1] / "docs" / "plates"
PLATES = {
    "light": ("Lamplight", "Sony F65", 2048, 1080, 1,
              "Look for the change from skin to sheen across the cheek and forehead."),
    "stage": ("On set", "Sony F65", 2048, 1080, 1,
              "Follow the pink spill, green backing and reflections in the glasses."),
    "machine": ("Salvage", "VFX", 1920, 800, 1,
                "Trace the edges of the metal through dust and backlight."),
    "shop": ("Junk Shop", "Cycles", 2160, 1080, 1,
             "Separate the small reflections on painted metal from the surrounding clutter."),
    "shanghai": ("Shanghai", "HDR", 2304, 1296, 0,
                 "Lower exposure to resolve the coloured signs and the lights reflected in the water."),
}


def read_plate(data, w, h):
    # Fixed arrangement only. The browser receives a verified byte range and a
    # file hash. It never interprets arbitrary EXR metadata as dimensions.
    if data[:8] != struct.pack("<II", 20000630, 2):
        raise ValueError("Expected a single, flat scanline EXR")
    pos, attrs = 8, {}
    while data[pos]:
        key, kind, _ = data[pos:pos+256].split(b"\0", 2)
        pos += len(key) + len(kind) + 2
        length, = struct.unpack_from("<I",data,pos)
        attrs[key] = data[pos+4:pos+4+length]
        pos += 4 + length
    channels = b"".join(struct.pack("<2si4xii",bytes([c]),1,1,1) for c in b"BGR") + b"\0"
    if (attrs[b"channels"] != channels or attrs[b"compression"] != b"\0" or
            attrs[b"dataWindow"] != struct.pack("<iiii",0,0,w-1,h-1)):
        raise ValueError("Expected uncompressed BGR half with matching dimensions")
    start = pos + 1 + h * 8
    stride = 8 + w * 6
    offsets = np.frombuffer(data,"<u8",h,pos+1)
    if len(data) != start + h * stride or not np.array_equal(offsets,start+np.arange(h)*stride):
        raise ValueError("Missing or nonsequential scanlines")
    rows = np.ndarray((h,2),"<i4",data,start,(stride,4))
    if not np.array_equal(rows[:,0],np.arange(h)) or not np.all(rows[:,1] == w * 6):
        raise ValueError("Unexpected scanline layout")
    rgb = np.ndarray((h,3,w),"<f2",data,start+8,(stride,w*2,2))[:,::-1,:].transpose(0,2,1)
    if not np.all(np.isfinite(rgb)):
        raise ValueError("Non-finite plate")
    return start, rgb


def catalog(embedded=False):
    items = {}
    for key, (title, kind, w, h, origin, note) in PLATES.items():
        data = (DIRECTORY / (key+".exr")).read_bytes()
        offset, rgb = read_plate(data,w,h)
        # Thumbnail is a small Base preview. Never pass it to the viewer.
        # Centre-crop the strip only. The main canvas retains the EXR aspect.
        scale = min(w/100, h/54)
        rows = ((np.arange(54)-26.5)*scale + h/2).astype(int)
        cols = ((np.arange(100)-49.5)*scale + w/2).astype(int)
        code = evaluate(rgb[rows[:,None],cols])
        preview = np.where(code <= .09047385,12.92*code**2.4,1.055*code-.055)
        thumb = np.rint(np.clip(preview,0,1)*255).astype("u1")
        item = dict(title=title,kind=kind,w=w,h=h,origin=origin,note=note,
                    offset=offset,bytes=len(data),digest=sha256(data).hexdigest(),
                    thumb=base64.b64encode(thumb).decode("ascii"))
        if embedded:
            item["inline"] = base64.b64encode(data).decode("ascii")
        items[key] = item
    return "const plates = " + json.dumps(items,indent=2) + ";"
