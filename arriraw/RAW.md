# What does RAW actually give you?

**RAW** describes a family of recordings that preserve sensor measurements or data derived from them for later development. The useful question is **which decisions can I still make from the data in this file?** With a Bayer mosaic you can decide how to reconstruct missing colours. With an RGB export you inherit the reconstruction that produced it.

[Compare formats](#what-can-i-change) · [Follow one Bayer tile](#follow-four-sites) · [Open your own image](README.md)

## What can I change?

| Recording and reader | Earliest useful view here | Can I choose the demosaic here? |
|---|---|---|
| [XT, SXT, LF, 65, Mini and Mini LF](CODECS.md#older-arriraw) | One 12-bit code at each Bayer site in ARI, ARX or supported MXF | Yes |
| [ALEXA 35 packed ARRIRAW](CODECS.md#packed-arriraw) | One 13-bit code per Bayer site | Yes |
| [ALEXA 35 HDE](CODECS.md#hde) | Same codes after lossless decompression | Yes |
| [Phantom CINE P10](CODECS.md#phantom-cine) | One packed 10-bit code per Bayer site, expanded to a 12-bit linear scale | Yes, for supported colour files |
| [Bayer DNG or RAW still](CODECS.md#bayer-stills-and-dng) | Visible mosaic from LibRaw | Yes, on supported Bayer files |
| [Fujifilm X-Trans RAF](CODECS.md#x-trans) | Camera RGB after LibRaw demosaics the 6 × 6 pattern | No, this reader delegates it |
| [Linear RGB DNG](CODECS.md#linear-dng) | Three stored channels, including in the ProRAW sample we tested | No, RGB is already present |
| [RGB OpenEXR](CODECS.md#rgb-openexr) | The RGB values someone exported | No, this importer reads RGB |

A **container** holds picture data and metadata. A **codec** defines how to encode and decode the picture data. The `.mxf` suffix alone cannot tell you which decoder to use. Even a single format such as DNG can hold either a mosaic or RGB.

## Follow four sites

A **photosite** is a light-sensitive part of the sensor. On a Bayer sensor, it measures light through one filter over the exposure. The repeating arrangement of these filters is the **colour filter array** (CFA). Each filter responds to a range of wavelengths. A typical Bayer tile has one red-filtered site, two green-filtered sites and one blue-filtered site. We call the two greens **Gr** on the red row and **Gb** on the blue row.

A grey preview draws each number as brightness. That is why you can see a pattern across a patch of uniform paint. The filter layout tells the decoder which colour each site sampled. The preview doesn't need to paint the squares red, green and blue.

The four measurements below come from the [ARRI reference frame](CODECS.md#check-one-tile), starting at column 740 and row 1800, counting from zero. The diagram shows the numbers at each step.

![RGGB tile. Stored codes 1020, 1307, 1269, 583 expand to 1020, 1590, 1514, 583. Subtracting 256 leaves 764, 1334, 1258, 327.](figures/arri-tile.svg)

The upper-right green code expands from **1307** to **1590**. Subtract the assumed black level of **256** and it becomes **1334**. Black is an offset in the signal even without light. This particular sample lacks black metadata, so you can change that assumption.

**Demosaicing** estimates the two missing channels at each position from neighbours. At that green site the edge-directed developer returns **(755.5, 1334, 327)**. It kept the green reading and estimated red and blue. We stopped before white balance and the camera colour matrix. [Reproduce the four readings](CODECS.md#check-one-tile).


To repeat the experiment on your own image, open a Bayer RAW frame. Select **Manual** and **Calibrated sites**, then hold the image for a wipe. Switch to **Reconstructed RGB**. Inspect a fine edge to see how the two interpolation methods differ. You can also [create a controlled test in CinemaDNG](ENCODE.md).
