"""Compare every stored AL code in matching HDE and packed camera originals."""

import argparse
import hashlib

import numpy as np

from . import mxf, sensor


def count(file):
    return sum(
        k.startswith(mxf.PICTURE) and k[14] == 0x1C for k, _, _ in mxf.klvs(file)
    )


def compare(hde, packed):
    frames = count(hde)
    if not frames or frames != count(packed):
        raise ValueError("Expected the same nonzero frame count")
    digest = hashlib.sha256()
    total = 0
    for i in range(frames):
        a, ha = sensor.read_stream(hde, i)
        b, hb = sensor.read_stream(packed, i)
        if ha["coding"] != "hde13" or hb["coding"] != "packed13":
            raise ValueError("Supply HDE first and packed second")
        if any(
            ha[k] != hb[k] for k in ("width", "height", "cfa", "black_al", "max_al")
        ):
            raise ValueError(f"Different raster or code metadata on frame {i}")
        if not np.array_equal(a, b):
            y, x = np.unravel_index(np.argmax(a != b), a.shape)
            raise ValueError(
                f"Frame {i} at ({x}, {y}): HDE {a[y, x]} vs packed {b[y, x]}"
            )
        digest.update(a.astype("<u2", copy=False))
        total += a.size
    return frames, total, digest.hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hde")
    parser.add_argument("packed")
    args = parser.parse_args()
    with open(args.hde, "rb") as hde, open(args.packed, "rb") as packed:
        frames, sites, sha = compare(hde, packed)
    print(
        f"Identical across {frames} frames and {sites:,} photosites. LE uint16 SHA256 {sha}"
    )
