# RAW to ACES and OpenColorIO

**Choose what you want to measure.** Open a still in the [native developer](README.md#open-other-cameras) to inspect its sites and control black subtraction or reconstruction. Choose the [Academy’s RAWtoACES](https://github.com/AcademySoftwareFoundation/rawtoaces/tree/v2.3.0) route to start with a developed, scene-linear ACES image. A colour transform needs a known RGB space. A sensor mosaic alone supplies no such coordinates.

## Set up once

Run these commands at the repository root with [uv](https://docs.astral.sh/uv/) installed.

```sh
./pictureformer ocio
```

For **RAW stills**, install the [RAWtoACES 2.3 command line tool and spectral database](https://github.com/AcademySoftwareFoundation/rawtoaces/blob/v2.3.0/src/docs/getting_started.rst). On macOS try `brew install rawtoaces` and check `rawtoaces --version` and `rawtoaces --list-cameras`. The adapter checks `$HOME/.local/share/pictureformer/rawtoaces-2.3.0/bin/rawtoaces` first, then PATH. A private installation can keep the database under `share/rawtoaces/data` alongside `bin`. Other installations can use `RAWTOACES_DATA_PATH`. Camera and compression support depend on the installed OpenImageIO and LibRaw.

For **EXRs and calibrated cinema RGB** you only need the OCIO configuration. Choose `--ocio-config studio` for the built-in ACES 2.0 Studio config, or `--ocio-config /path/to/config.ocio` for a trusted local config or archive. The default is `studio`. Use the same switch on `./pictureformer ocio` to list names and roles. Existing development commands keep their original pipeline until you select a colour route.

## Open one frame

```sh
./pictureformer ui image.ARW --to ACEScg
./pictureformer ui shot.mxf --mode arri --to ACEScg
```

[![The ALEXA 35 test portrait with Fit selected, OCIO output under Inspect and ACEScg in the output menu.](screenshots/ocio.png)](screenshots/ocio.png)

*The BDE camera test with the built-in Studio configuration. The viewer applies a display transform for the monitor. Exporting this stage writes linear ACEScg.*

On macOS you can also double-click [aces.command](aces.command) to choose a still. The right-hand OCIO menu offers two kinds of output.

* **Colour spaces** save the chosen RGB values. Pick ACEScg for lighting or compositing, ACES2065-1 for AP0 values, or ACEScct for a log grading test. The browser uses the config’s default display view to preview the result. The min and max readout describes the exported signal before monitoring.
* **Display views** bake the selected rendering into the pixels. Try ACES 2.0 SDR on the same exposure. Pin the first rendering and change the view to wipe between them. The browser PNG is an 8-bit preview. Use a suitable monitor and application to judge HDR.

Choose **OCIO output** in Inspect and click **Export stage EXR**. The transform starts at **Exposed RGB**. It runs in parallel with the picture and dye controls. Select the corresponding formation stage to see those looks. To adjust exposure when reading a log EXR, Pictureformer first decodes it into the config’s linear working space.

## Make plates or review movies

```sh
./pictureformer convert stills --batch --to ACEScg --jobs 2 --exif -o plates
./pictureformer convert still.CR3 --to ACES2065-1 -o interchange
./pictureformer convert still.NEF --to ACEScct --set ev=-1 -o log
./pictureformer convert plate.exr --from ACEScg --to "ARRI LogC4" -o logc4
./pictureformer convert frames --frames all --from ACEScg --view "ACES 2.0 SDR" --format prores -o rushes
./pictureformer convert still.DNG --display "Rec.1886 Rec.709 - Display" --view "ACES 2.0 SDR" -o sdr
./pictureformer convert still.NEF --recipe log/recipe.0000000.json -o replay
```

Use a fresh destination every time. The default OCIO stage writes `ocio.0000000.exr` and `recipe.0000000.json`. Choose `--stage expose` for the signal feeding OCIO, or `--stage all` for the developer’s available intermediates. Jobs reuse OCIO processors across frames. RAWtoACES runs once per still in an isolated temporary folder. Budget for an extra full-frame EXR per worker and use `--jobs 1` on large stills if memory is tight.

| Source | How Pictureformer identifies the signal |
|---|---|
| RAW still or numbered still sequence | With `--to` or `--view`, the default reader is RAWtoACES. It applies the camera transform and white balance before Pictureformer receives AP0. Omitting colour options keeps the original native reader. |
| RGB EXR | `--from` names the encoding. Without it we accept an `ocio:ColorSpace` tag or an ACES container flag together with matching AP0 chromaticities. |
| ALEXA 35 | `--mode arri` uses our empirical [AWG4 fit](README.md). Disabling, replacing or inverting the fit removes the basis for this automatic assignment. This is an approximation to the reference decode. |
| Phantom, older ARRIRAW or a custom calibration | Supply a calibrated linear RGB space with `--from`. This declaration describes the values after your own matrix and exposure. It makes no camera calibration for you. On stills this explicitly selects the native reader in place of RAWtoACES. |

The EXR writer preserves signed values and values above one when the transform does. It uses ZIP-compressed float32 RGB and tags the output space, with chromaticities for AP0, ACEScg and linear Rec.709. The Academy tool produces a half-float ACES intermediate. Expanding it to float32 cannot recover precision lost there. Pictureformer’s AP0 float plate carries no ACES container flag. Use the [standalone utility](https://github.com/AcademySoftwareFoundation/rawtoaces/blob/v2.3.0/src/docs/user_guide.rst) when delivery requires its ACES container.

Display EXRs carry the display and view names. Movies require `--view` and clamp to the normalized range. H.264 and ProRes use a BT.709 matrix for review. Use float EXR or normalized RGB FFV1 for other displays. The writer does not author HDR mastering metadata.

## Control the camera transform

```sh
./pictureformer convert image.ARW --rta-matrix spectral --rta-illuminant D55 --to ACEScg -o d55
./pictureformer convert image.ARW --rta-matrix metadata --rta-headroom 3 --rta-demosaic DCB --rta-highlight 1 --to ACEScg -o metadata
```

* `--rta-matrix auto` uses a measured profile when available, otherwise metadata. `spectral` requires a match in the [camera database](https://github.com/AcademySoftwareFoundation/rawtoaces-data/tree/5cfa53707b053594b2d0d48e8019fb56e6582d6c/data/camera). `metadata` uses the DNG transform or the decoder’s camera matrix path. `Adobe` selects LibRaw’s Adobe coefficients. `custom` takes nine row-major camera-to-AP0 values with `--rta-custom-matrix`.
* White balance defaults to camera metadata. Choose `--rta-illuminant D55` or `--rta-illuminant 3200K` for spectral white balance, or give four camera gains with `--rta-wb R G B G2`. The ordinary developer WB controls act later on the developed RGB.
* Headroom is a linear multiplier, initially 6. Changing 6 to 3 halves the signal. Demosaicing defaults to AHD. Highlight mode 0 clips, 1 preserves unbounded values, 2 blends and 3–9 request reconstruction. The adapter uses hard crop and honours the utility’s orientation. Native site coordinates can differ.

Read `metadata.rawtoaces` in the recipe for the requested parameters, observed method and available `rta:` diagnostics. The method is marked `unconfirmed` when the auto decision cannot be established. For non-DNG metadata or Adobe conversions, the decoder may already have converted camera RGB to XYZ. The reported matrix may therefore describe only the remaining transform. See [the upstream implementation](https://github.com/AcademySoftwareFoundation/rawtoaces/blob/v2.3.0/src/cpp/rawtoaces_util/image_converter.cpp#L2136-L2290). A spectral fit uses measured camera sensitivities to estimate a mapping. The resulting three numbers cannot recover the scene spectrum or absolute photon counts.

The `ocio` entry identifies the source, working space, destination or view, config revision and processor. Replay with `pictureformer ui` or `pictureformer convert` requires the same OCIO version and configuration. A single-stage receipt restores that stage unless you request another target or stage. Pass custom files explicitly again. Keep the same RAWtoACES build and camera database for comparisons. The [integration test](test_color.py) compares a generated DNG against a separate RAWtoACES invocation and a direct OCIO transform.

## Use MCP

Start the [local server](HUB.md) and call `ocio_catalog`. Set `config` to `studio` or `server`. The operator can select a trusted config at startup with `pictureformer mcp --ocio-config /path/to/config.ocio` alongside the media roots. Custom file paths are unavailable to tool callers. Use `ocio_config` set to `server` when replaying a custom config.

Example arguments for `convert_media` follow.

```json
{
  "inputs": ["stills"],
  "batch": true,
  "output": "cg-01",
  "options": {
    "ocio_config": "studio",
    "output_space": "ACEScg",
    "rta_matrix": "auto",
    "rta_headroom": 6,
    "settings": {"ev": -0.5}
  }
}
```

For a baked view replace `output_space` with `view` and optionally `display`. To declare an EXR source use `input_space`. The remaining RAWtoACES switches use the same names with underscores.
