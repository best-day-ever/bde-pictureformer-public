"""Browser-only comparison data. The build never downloads third-party LUTs."""
import base64
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from .model import XYZ

ROOT = Path(__file__).parent
SPEKTRAFILM_CUBE = "spektrafilm/500T-2383_LogC4_Rec709.cube"
SPEKTRAFILM_DIGEST = "3526a404715f03b690df1c317cc464473f1ee0738a98c126f9c328360058ba8d"
FILES = {
    "reveal": ("ARRI_LogC4-to-gamma24_Rec709-D65_v1-65.cub",
               "2f3b0d5131428981952cab642e1d7055840646fc1503ea32bd45fd6ca205b721"),
    "k1s1": ("ARRI_LogC2Video_Classic709_33.cube",
             "29212a71808ab22f2819b904b3730fa4231b5841d883e43ec17610096dc38879"),
    "agx": ("AgX_Base_sRGB.cube",
            "e707a36f3e90ee79bc342332febf91334c02ce3974cac700ece00ca9d4507491"),
    "tcam": ("FilmLight_TLog_EGamut2_2_sRGB_Display.cub",
             "65c55c2a01201211c188cf5eb2d95d12c1f9ba4800ff76d37566850eb7fe6bf5"),
    "tlog": ("FilmLight_TLog_EGamut2_2_FilmLight_Linear_EGamut2.cub",
             "e916f8a9c992b4c2191ab99da215464985621550826553aaea98c321db2712af"),
}

# XYZ D65 to the reference's input primaries. Blender uses the first
# E-Gamut for AgX. The T-CAM v3 OCIO configuration uses E-Gamut 2.
XYZ_TO_AWG4 = np.linalg.inv(XYZ[3])
DESTINATIONS = {
    "aces": np.linalg.inv(XYZ[1]), "reveal": XYZ_TO_AWG4, "spektrafilm": XYZ_TO_AWG4,
    "k1s1": np.linalg.inv(XYZ[2]),
    "agx": np.array([[1.5250528, -.3159135, -.1226583], [-.5091526, 1.3333274, .1382844],
                     [.0957153, .0508974, .7879558]]),
    "tcam": np.array([[1.4277603, -.2370341, -.1101784], [-.4611742, 1.2944288, .1321302],
                      [.1054776, .0641142, .7672997]]),
}


def verified_bytes(path, digest, key):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected reference data for {key}")
    return data


def references(directory=None, *, inline=False, docs=ROOT.parent / "docs"):
    files = {}
    if directory is not None:
        for key, (filename, digest) in FILES.items():
            data = verified_bytes(directory / filename, digest, key)
            files[key] = {"digest": digest, "inline": base64.b64encode(data).decode("ascii")}
    entry = files["spektrafilm"] = {"url": SPEKTRAFILM_CUBE, "digest": SPEKTRAFILM_DIGEST}
    data = verified_bytes(docs / SPEKTRAFILM_CUBE, SPEKTRAFILM_DIGEST, "spektrafilm")
    if inline or directory is not None:
        entry["inline"] = base64.b64encode(data).decode("ascii")
    matrices = {key: {src: (matrix @ xyz).round(11).ravel().tolist() for src, xyz in XYZ.items()}
                for key, matrix in DESTINATIONS.items()}
    return "\n".join([
        "const referenceFiles = " + json.dumps(files) + ";",
        "const referenceMatrices = " + json.dumps(matrices) + ";",
        "const acesTables = " + (ROOT / "aces-tables.json").read_text().strip() + ";",
        (ROOT / "aces.js").read_text(),
        (ROOT / "references.js").read_text(),
    ])
