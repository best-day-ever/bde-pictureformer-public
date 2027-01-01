"""Generate the ACES 2.0 SDR 100 nits tables with OpenColorIO 2.5.2."""

import json
from pathlib import Path
import re

import PyOpenColorIO as ocio


def processor():
    config = ocio.Config.CreateFromBuiltinConfig(
        "studio-config-v4.0.0_aces-v2.0_ocio-v2.5"
    )
    return config.getProcessor(
        "Linear Rec.709 (sRGB)",
        "Rec.1886 Rec.709 - Display",
        "ACES 2.0 - SDR 100 nits (Rec.709)",
        ocio.TRANSFORM_DIR_FORWARD,
    )


def main():
    if ocio.__version__ != "2.5.2":
        raise RuntimeError(f"Expected OpenColorIO 2.5.2, got {ocio.__version__}")

    shader = ocio.GpuShaderDesc.CreateShaderDesc()
    shader.setLanguage(ocio.GPU_LANGUAGE_GLSL_4_0)
    processor().getDefaultGPUProcessor().extractGpuShaderInfo(shader)
    textures = {texture.textureName: texture for texture in shader.getTextures()}
    hues = re.search(
        r"ocio_gamut_cusp_table_0_hues_array\[363\] = float\[363\]\(([^)]+)\)",
        shader.getShaderText(),
    )
    if hues is None:
        raise RuntimeError("Could not find the 363-sample ACES cusp hue array")

    # Nine significant digits suffice to round-trip every float32 sample.
    data = {
        "reach": [float(f"{value:.9g}") for value in textures["ocio_reach_m_table_0"].getValues()],
        "cusp": [float(f"{value:.9g}") for value in textures["ocio_gamut_cusp_table_0"].getValues()],
        "hues": [float(value) for value in hues[1].split(", ")],
    }
    if tuple(map(len, data.values())) != (363, 1089, 363):
        raise RuntimeError("Unexpected ACES reach, cusp or hue table length")
    Path(__file__).with_name("aces-tables.json").write_text(
        json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
