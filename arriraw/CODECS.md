# How Pictureformer decodes each format

**[Start with the RAW guide](RAW.md)** to follow four Bayer samples through black correction and demosaicing. This page documents the arrays, algorithms, reference checks and known limits of each reader.

[Packed ARRIRAW](#packed-arriraw) · [HDE](#hde) · [Older ARRIRAW](#older-arriraw) · [Phantom CINE](#phantom-cine) · [Bayer stills](#bayer-stills-and-dng) · [X-Trans](#x-trans) · [Linear DNG](#linear-dng) · [EXR](#rgb-openexr)

## Packed ARRIRAW

The supported ALEXA 35 MXF yields a rectangular array of 13-bit values, one per filter position. These approximately logarithmic codes are called AL in the implementation. They precede white balance, RGB reconstruction and LogC4. [ARRI’s FAQ](https://www.arri.com/en/learn/camera-systems/pre-postproduction/file-formats-data-handling/arriraw-faq) distinguishes the recorded Bayer data from the RGB development.

[The MXF reader](mxf.py) walks key-length-value records to find a frame and its descriptor. [The unpacker](packed.py) reads eight successive codes from 13 bytes, least significant bit first by default. This is the order that matched the public frame. [The alternate word order and correlation check](README.md#what-the-controls-do) explain `--order rdd54`. A 13-bit input has 8192 possible codes. Expansion puts them on a wider scale without adding precision.

[Approximate linear expansion](https://pub.smpte.org/pub/rdd54/rdd54-2022.pdf) follows RDD 54 §6.2.3. For an integer code `c` below 1024, keep `c`. Otherwise compute

```text
e = floor(c / 512) − 2
r = c mod 512
linear = (1025 + 2 × r) × 2^e − 1
```

Both packed and HDE paths join at `codes`. The `linear` stage expands them, `black` subtracts four offsets and `calibration` applies optional dark and flat maps plus filter gains. [Demosaicing](sensor.py) comes after all four. Bilinear and edge modes preserve each calibrated sample in its own channel. Edge mode estimates missing green along the lower-gradient axis when possible. Tile mode averages the greens and returns one RGB value per 2 × 2 tile.

### Check one tile

Download the [Helen & John ALEXA 35 one-frame MXF](https://www.arri.com/en/learn/camera-systems/camera-sample-footage-reference-image) as `public.mxf`. From the repository root, this reproduces the [illustrated chart example](RAW.md#follow-four-sites) without any display transform. The crop has an even origin and enough neighbours for the interior tile. The sample lacks a black tag, so this check assumes 256 linear counts for every site.

```sh
uv run --python 3.13 --with numpy python - public.mxf <<'PY'
import sys
from arriraw import packed, sensor

codes, info = sensor.read_frame(sys.argv[1])
assert info["cfa"] == "RGGB" and codes.shape == (3164, 4608)
tile = codes[1796:1806, 736:746]
linear = packed.linearize(tile).astype("float32")
sites = linear - 256
rgb = sensor.demosaic(packed.split_planes(sites, "RGGB"), "RGGB", "edge")
for stage in (tile, linear, sites):
    print(stage[4:6, 4:6])
print(rgb[4, 5])  # At (741, 1800) expect [755.5, 1334, 327].
PY
```

## HDE

High Density Encoding is a [lossless way of storing ARRIRAW](https://www.arri.com/en/software/postproduction-software/arriraw-hde-transcoder). The point of comparison is the recovered AL codes. The MXF files themselves have different bytes.

[Our HDE reader](hde.py) validates row lengths and parity, decodes groups of 16 samples, uses the group mask to restore mixed-width values to raster order and adds signed differences back to the last absolute values. It interleaves the four filter planes into a single Bayer mosaic. The supported subset is HDE0 version 1, group type 0, configuration 1, 13-bit Bayer in ALEXA 35 MXF or 12-bit Bayer in Mini LF ARX, planar or sequential rows.

[The packed-versus-HDE check](README.md#read-hde-directly) compared all 165 frames of one public clip and the first frame of another. All 403,863,552 codes agreed. Run `uv run --with numpy python -m arriraw.verify_hde hde.mxf packed.mxf` on a complete matching pair. This tests our implementation on those inputs. The inferred table entries and other limits are documented with the results.

## Older ARRIRAW

**The twelve bits describe one filtered site.** On the older cameras we tested, the sensor mosaic is still there. A code is approximately logarithmic (AL). It is too early to apply a LogC3 or LogC4 RGB transfer. [ARRI’s overview](https://www.arri.com/en/learn/camera-systems/pre-postproduction/file-formats-data-handling/arriraw-faq) distinguishes frame files and MXF clips and describes the change from 12 to 13 bits. [Open a frame or sequence](README.md#open-older-arriraw).

### Three ways to reach the same array

| Storage | How [the reader](legacy.py) finds the 12-bit samples |
|---|---|
| XT, SXT, LF and 65 `.ari` | Read the little-endian 4096-byte version 3 header. Seek to its declared image offset and read only the declared image size. In each group of 12 bytes, read three little-endian words, take eight 12-bit fields from the most significant end, then swap adjacent pairs. |
| Mini and Mini LF `.mxf` | Follow the [MXF primer and local sets](mxf.py) to the embedded ARRI header. Check the picture descriptor, depth, width and height. Skip the declared padding at both ends of each picture. Each three bytes contain two codes, least significant bits first. |
| Mini LF `.arx` | Read the `CDXA` header and the 24-byte `HXAR` wrapper at the image offset. Decode four 12-bit [HDE](#hde) planes. Interleave them in their original positions. |

The frame layout and original Bayer order come from [SMPTE RDD 30 §§6.1–6.2](https://pub.smpte.org/pub/rdd30/rdd30-2014.pdf). The 224-byte defined image content header on our XT files predates an explicit layout field. We use its documented GRBG order. In the later headers we read the four letters at byte 316. Our SXT frames say GBRG, the original Mini says RGGB and the LF, Mini LF and 65 say GRBG. This is why using the same red and blue positions on every ALEXA would give wrong colours. `--cfa` overrides the layout for experiments.

The private Mini MXF labels, the later layout field and the ARX envelope are observations from supported recordings. RDD 30 alone does not describe them. We read the static settings in the embedded header. We do not follow dynamic camera settings, rotate the image, apply lens metadata, repair defects or apply a unit-specific calibration block. Some active rectangles begin on an odd column. Cropping there before demosaicing would shift the Bayer phase. The developer retains all stored sites.

### What changes in linear light

[SMPTE RDD 31 §§5.1–5.5](https://pub.smpte.org/pub/rdd31/rdd31-2014.pdf) describes unpacking, black subtraction, gains and exposure. Use the [AL expansion above](#packed-arriraw) on codes 0–4095. For example, 255 stays 255 and becomes −1 after black subtraction. Code 1025 expands to 1026. Code 4095 expands to 65503. The result is on a 16-bit scale with 4096 possible input codes. Quantization has already happened.

The default black is 256. The recorded gains are optional. With normalization and exposure enabled, a black-subtracted count is scaled by `0.18 × EI / (4 × 65535)` before any extra stop adjustment. This is a relative exposure convention. We leave the camera matrix bypassed so you can feed the three reconstructed responses to Pictureformer directly. Matching ARRI’s RGB rendering would also require its colour processing and reconstruction choices.

### Checking the result

- A separate bit-string unpacker agreed on all 104,351,808 codes in 13 ARI frames covering the stored dimensions and active rectangles we found across four camera families. We sampled the middle frame of each selected sequence.
- A separate least-significant-bit unpacker agreed on all 67,483,392 codes in the first frame of 12 original Mini MXFs.
- For ten Mini LF takes with both MXF and HDE copies, we compared the first, middle and last available ARX files with the corresponding MXF frames. **All 262,647,360 codes across 30 frame pairs matched exactly.** One ARX sequence skipped a number. The last file at index 299 matched MXF frame 300. Comparing integers avoids any dependence on white balance or demosaicing. Some exported white balance gain metadata differed in the last decimal places.

To repeat the last check, choose the same frame from both copies. Each command writes to a new directory. A successful comparison reports the site count. These checks cover sample recovery. They do not measure sensor calibration, spectral sensitivity or agreement with Resolve.

```sh
uv run --script arriraw/develop.py clip.mxf --frame 0 --stage codes --export packed-frame
uv run --script arriraw/develop.py "/path/to/ARX sequence" --frame 0 --stage codes --export hde-frame
uv run --with OpenEXR --with numpy python - <<'PY'
import numpy as np
import OpenEXR

def codes(folder):
    with OpenEXR.File(folder + "/codes.exr") as image:
        return next(iter(image.channels().values())).pixels.copy()

a, b = codes("packed-frame"), codes("hde-frame")
np.testing.assert_array_equal(a, b)
print(a.size, "matching sites")
PY
```


## Phantom CINE

**The camera keeps a Bayer mosaic.** In the [Flex4K manual](https://www.phantomhighspeed.com/-/media/project/ameteksxa/visionresearch/documents/manuals/flex4kmanual.pdf?download=1#page=9), Vision Research describes 12-bit capture with packed 10-bit storage. The camera assigns finer steps to dark values. Each P10 code still belongs to one site. Pictureformer can change black, per-filter gain, dark and flat maps and the entire demosaic.

### Finding a frame

[The reader](cine.py) reads the little-endian file, bitmap and SETUP headers. It uses the 64-bit offset table to seek directly to a stored frame. It checks the header regions, the selected record, the neighbouring offsets and the image length. An annotation can have variable length. Its last four bytes give the image byte count. We skip the annotation itself and leave camera descriptions and serials out of recipes.

`--frame 0` means the first stored image. A Phantom trigger can fall inside or outside the saved interval. The panel also shows the camera frame number (`FirstImageNo + index`), which can be negative, the integer capture rate and the nominal exposure time when available. They are header values. The reader does not evaluate per-frame timing tags.

### Five bytes into four sites

The two compression fields answer different questions. File compression 2 signals uninterpolated colour. Bitmap compression 256 signals the packed representation. In our supported layout `biBitCount` is 16 and `RealBPP` is 10. Four successive 10-bit codes occupy five bytes, most significant bit first. Rows run from top to bottom. CFA 3 means G B on the top row, R G on the next. CFA 4 means R G then G B.

This synthetic example repeats one five-byte group to make two rows. Run it from the repository root with [uv](https://docs.astral.sh/uv/).

```sh
uv run --python 3.13 --with numpy python - <<'PY'
from arriraw import cine, p10
codes = cine.unpack10(bytes.fromhex("10 10 08 03 f6") * 2, 4, 2)
print(codes[0])                   #   64   256   512  1014
print(p10.expand(codes)[0])       #   64   290   998  4064
PY
```

![P10 expansion into linear counts, before black. Stored codes 256 and 512 map to 290 and 998 respectively.](figures/phantom-p10.svg)

| Inspect or export | What the numbers mean |
|---|---|
| `codes` | The unpacked 0–1023 codes in stored orientation. The viewer divides by 1023 for display. |
| `linear` | Lookup result per site before black subtraction, on a 12-bit scale. |
| `black` | Signed difference from the chosen offset. With a black code of 64, code 512 gives 998 − 64 = 934 counts. |
| `calibration` | Optional dark, flat and filter gain corrections. This export also writes four separate filter channels to `planes.exr`. |
| `reconstruct` | Camera RGB after the selected demosaic. White balance, exposure scaling and any user matrix follow. |

We expand the SETUP black and white codes with [the same table](p10.py) as the image. All seven sample files specified 64 and 1014. These expand to 64 and 4064, so the default normalization divisor is 4000 after black subtraction. The table has 1024 entries and 1007 distinct outputs. At the high end, codes 1015–1023 all map to 4095. Values above nominal white can mark defective sites. We keep them visible and preserve the original codes. There is no automatic repair, clipping to nominal white or recovery of precision lost during packing.

### How we checked it

- The [Phantom Cine File Format](https://phantomhighspeed.my.site.com/PhantomCommunity/servlet/fileField?entityId=ka01N000000vtRkQAI&field=File_Attachments__Body__s) describes the bitmap, raw colour layout, annotation and packed transfer. We checked all 1024 values in our table against Appendix 1. The numerical table comes from [CineKit](https://github.com/ryanjohnsontv/CineKit/blob/5def8da2586666dd3a7daced173a2c1f33250701/Sources/CineKit/PixelUnpacker/P10Linearization.swift) under its [MIT licence](LICENSE.CineKit). [cine-reader](https://github.com/rverleur/cine-reader/blob/d68bc313655fe1583ecc60061f437d1b2d2df695/python/src/cine_reader/_lookup.py) gives the same mapping.
- We selected the first, middle and last stored frame of seven colour clips, four at 4096 × 2160 and three at 4096 × 2304. The capture rates were 200, 400 and 800 fps. We used [FFmpeg’s demuxer](https://github.com/FFmpeg/FFmpeg/blob/master/libavformat/cinedec.c) to copy the corresponding packets, unpacked them separately with `numpy.unpackbits` and applied the reference table. All **191,102,976** sites agreed at both the packed-code and expanded stages. This tests frame selection, bit order and expansion. It leaves the camera’s physical calibration and vendor RGB rendering unverified.
- [Synthetic tests](test_cine.py) exercise every code, both supported filter patterns, unequal annotations, corrupt headers, invalid offsets, signed black subtraction and float EXR replay. Only GBRG was tested on recorded footage.

**Supported subset.** Local colour `.cine` version 1 with a 44-byte file header, 40-byte bitmap header, P10 sample layout, supported CFA and SETUP black and white fields. Width must be a multiple of four and height positive and even. Limits are 50 million sites and 10 million frames. Unpacked CINE, packed 12-bit, monochrome, interpolated RGB and other CFA types are outside this reader. The developer keeps the stored orientation, starts at unity white balance and applies no camera matrix, viewing curve, display rotation or crop. [Open a clip](README.md#open-phantom-cine).

## Bayer stills and DNG

The [stills reader](stills.py) uses [LibRaw through rawpy](https://letmaik.github.io/rawpy/api/rawpy.RawPy.html) to unpack each camera’s encoding. The first array is the visible area supplied by the library. Vendor compression, cropping and any corrections applied by the library during unpacking precede our controls. A uint16 buffer describes the storage type. It does not imply 16 significant bits per site.

| File family | What this reader does |
|---|---|
| Sony ARW / SR2, Canon CRW / CR2 / CR3, Nikon NEF / NRW | If LibRaw exposes a 2 × 2 RGB Bayer pattern, keep the mosaic. |
| Panasonic RW2, Olympus ORF, Pentax PEF, Leica RWL, Hasselblad 3FR / FFF, IIQ, MOS, RAW, Bayer RAF | Try the same layout checks. Model and compression support depend on [LibRaw](https://www.libraw.org/supported-cameras). A suffix alone is insufficient. |
| DNG and numbered DNG folders | Choose the layout per frame. A folder selects one frame by numeric order, skipping gaps. It does not specify the sensor pattern. |

Read the filter indices at the **visible** origin, including the top and left margins. A one-column crop can move the first red site to a different position in the tile. The reader accepts RGGB, GRBG, GBRG and BGGR, trims an odd trailing row or column and reorders black offsets to R, Gr, Gb, B. The `codes` array becomes float32 at `linear` with no ARRI expansion. The editable black, calibration and demosaic stages follow. Stored orientation is preserved. Manual starts with unity white balance.

The [DNG specification](https://helpx.adobe.com/content/dam/help/en/photoshop/pdf/DNG_Spec_1_7_1_0.pdf) distinguishes `PhotometricInterpretation` values 32803 (CFA) and 34892 (LinearRaw). Check the image directory containing the main raw image, since a preview can be RGB too. Our code chooses a path from LibRaw’s array and pattern. It does not implement a separate DNG opcode interpreter, spatial black map or camera profile pipeline.

## X-Trans

A Fujifilm X-Trans file can hold one sample per site even though Pictureformer opens it as RGB. A repeating 6 × 6 tile with 8 red, 20 green and 8 blue filters cannot use our 2 × 2 Bayer routines.

[The RAF path](stills.py) asks LibRaw to reconstruct linear camera RGB with unity gains, no automatic brightness and no rotation. LibRaw handles black subtraction and scaling. The result is clipped to the 16-bit range before we divide by 65535. Inspect `reconstruct` (**Source RGB**). The lack of a mosaic slider here is a property of the reader.

## Linear DNG

In the supported RGB layout, every position already has three channels. One tested example was an Apple ProRAW DNG. The name DNG alone cannot tell you whether the camera combined exposures or applied noise reduction.

For a uint16 DNG stack with no CFA and three colour channels, [the reader](stills.py) takes the first three slots and computes `(value − channel_black) / (white − channel_black)` in float. Inspect `reconstruct`. Earlier processing stays in those numbers. This reader does not handle every legal linear DNG representation.

## RGB OpenEXR

[OpenEXR](https://openexr.com/en/latest/TechnicalIntroduction.html) can carry many kinds of data. [This importer](inputs.py) accepts a single part, full-resolution floating-point R, G and B, and optional alpha. It ignores alpha, so supply unassociated RGB. A `Y` channel exported from a mosaic stage contains site values. It cannot be reopened through this RGB importer.

Use linear RGB for development. For a known source encoding, specify its OCIO colour space with `--from` and choose an output with `--to`. See [colour management](OCIO.md).

This product includes DNG technology under license by Adobe.
