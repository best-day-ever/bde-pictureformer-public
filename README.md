# BDE Pictureformer

**[Try Pictureformer in your browser](https://best-day-ever.github.io/bde-pictureformer-public/)** · [Develop a RAW file](arriraw/README.md) · [Camera formats](arriraw/CODECS.md) · [Research](research/README.md) · [Licences](NOTICES.md)

Pictureformer lets you trace a RAW measurement through colour reconstruction, exposure and a film or display transform. The playground opens on a red enamel sphere. Choose **Compare** and raise **Exposure** to see where the reflection ends and the paint begins. No installation or sample files required.

[![ALEXA 35 portrait and colour chart in Pictureformer. RAW controls are on the left and the four record previews are on the right.](arriraw/screenshots/picture.png)](arriraw/screenshots/picture.png)

*BDE’s ALEXA 35 camera test, developed from HDE at +1 stop. [Inspect the mosaic](arriraw/RAW.md) or [compare film looks](arriraw/README.md#try-the-16-looks).*

[Inspect unmodified Bayer counts in the browser](https://best-day-ever.github.io/bde-pictureformer-public/?wipe=base-pf&ev=2#neon). The four photographic samples come from single camera exposures. Each download contains an upright crop of the unpacked sensor mosaic. The probe shows all four site values before any processing.

To try the local developer, install [uv](https://docs.astral.sh/uv/), download [Daniel “koolfy” Faucon’s Nikon RAW](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226) and run these commands from the repository root with the path to the original NEF.

```sh
./pictureformer inspect /path/to/20200515_0052.NEF
./pictureformer ui /path/to/20200515_0052.NEF --mode direct
```

The developer runs locally. The first launch installs its Python dependencies. On Windows, use `uv run --python 3.13 --script arriraw/hub.py` in place of `./pictureformer`.

The Study 01 output is **full-range SDR Rec.709, D65, display gamma 2.4**. Use it once as the final view on a scene-referred branch. Keep the original data. Skip any additional display transform, tone mapping or output LUT on this branch. This is an experimental look with no inverse or HDR mode.

## What does RAW give you?

[Follow four Bayer samples through the developer](arriraw/RAW.md#follow-four-sites). Each site measures one channel. Demosaicing estimates the other two from neighbouring sites.

[![A wipe across the same eye shows individual filter sites on the left and reconstructed RGB on the right.](arriraw/screenshots/sites.png)](arriraw/screenshots/sites.png)

[![Four Bayer codes, their linear values and their black-corrected measurements](arriraw/figures/arri-tile.svg)](arriraw/RAW.md)

[Compare all inputs](arriraw/RAW.md#what-can-i-change) · [Read the decoder notes and measurements](arriraw/CODECS.md) · [Open your own file](arriraw/README.md#open-other-cameras)

## Get the tools

[Develop stills into ACES with OpenColorIO](arriraw/OCIO.md). Use RAWtoACES to convert a supported still to ACEScg. Choose the built-in Studio configuration or supply your own OCIO configuration.

[Use the CLI and local MCP server](arriraw/HUB.md) to inspect capture metadata, develop numbered sequences or batch a folder of stills. Run `./pictureformer controls` to see the available formats and settings. Try `./pictureformer convert shot.mxf --frames 0:24 --look 500t --format prores -o first-print` to make a one-second review movie.

| Host | File | Use |
|---|---|---|
| 3D render → synthetic RAW | [Encode an EXR or sequence](arriraw/ENCODE.md) | Create 16-bit CinemaDNG with animated lens and exposure settings. |
| Phantom CINE P10 | [Open a high-speed frame](arriraw/README.md#open-phantom-cine) | Inspect stored 10-bit codes, [expand to 12-bit linear Bayer](arriraw/CODECS.md#phantom-cine) and choose a demosaic. |
| Stills, DNG and RGB EXR | [Other cameras](arriraw/README.md#open-other-cameras) | Start with Bayer counts where available, or develop from linear RGB. |
| ALEXA XT, SXT, LF, 65, Mini and Mini LF | [Open older ARRIRAW](arriraw/README.md#open-older-arriraw) | Inspect [12-bit Bayer codes](arriraw/CODECS.md#older-arriraw) in ARI frames, HDE ARX sequences and Mini family MXF clips. |
| ALEXA 35 MXF | [Local RAW developer](arriraw/README.md) | Start at the photosites. Compare a Resolve decode, work manually or feed Pictureformer directly. Export any stage as float EXR. |
| Resolve Studio | [Pictureformer_01.dctl](exports/Pictureformer_01.dctl) | Put the file in Resolve's LUT directory, refresh the list and select it inside the DCTL effect for sliders. Check the actual signal arriving at the node. |
| Nuke | [Pictureformer_01.nk](exports/Pictureformer_01.nk) | Paste or import the native Group and connect its input. Use a raw viewer path for the encoded output on a matching display. Keep the main scene-linear EXR branch separate. |
| Fusion | [Pictureformer_01.setting](exports/Pictureformer_01.setting) | Drag the macro into the flow, or paste its text. Feed a float image. It uses native CustomTool nodes. |
| Browser | [Live playground](https://best-day-ever.github.io/bde-pictureformer-public/) | Try the built-in scenes, inspect four camera RAW crops or drop in your own EXR. For offline use, open `docs/index.html` from a local copy. |

Use **Download raw file** on GitHub for a single artifact. The host tools use the same seven controls. For predictable edges, feed a complete opaque composite or straight RGB. Nuke and Fusion pass alpha through. A display transform of associated edge RGB can produce dark fringes. Handle emission at zero alpha separately.

[Why mix the channels?](https://best-day-ever.github.io/bde-pictureformer-public/why.html) Try the linked enamel samples and see where this experiment differs from ACES 2.0, OpenDRT, T-CAM v3, AgX and ARRI. **Pictureformer (Mix Off)** is the same model with zero Record Mix, Flight and Local mix.

The [colourimetry study](https://best-day-ever.github.io/bde-pictureformer-public/why.html#colourimetry) follows the signal from photosite to display. Blend two spectra that give an example camera identical RGB, compare two [Bayer estimates](https://best-day-ever.github.io/bde-pictureformer-public/why.html#debayer) and [trace one pixel](https://best-day-ever.github.io/bde-pictureformer-public/why.html#formation) through the mix. The browser takes RGB. The [local RAW developer](arriraw/RAW.md) also lets you begin with individual photosites on supported recordings.

## Compare display transforms

[Compare Pictureformer and ACES 2.0 on Leaves](https://best-day-ever.github.io/bde-pictureformer-public/?wipe=pf-aces&ev=2#leaves) or [try a 500T negative and 2383 print](https://best-day-ever.github.io/bde-pictureformer-public/?wipe=pf-spektrafilm#neon). Drag the divider and press **X** to swap. **A** and **B** show either view alone. **W** returns to the wipe.

Only the external comparisons assume linear Rec.709 for the camera channels. They illustrate a rendering choice without a measured camera profile. The live viewer loads the selected mosaic and film table on demand. On disk, choose the matching file from `docs/plates/` and `docs/spektrafilm/500T-2383_LogC4_Rec709.cube` when prompted. Other reference views require your own licensed tables in a [local offline build](research/comparisons.md#files-and-offline-use).

## Four camera RAW samples

Try [Neon](https://best-day-ever.github.io/bde-pictureformer-public/#neon) for a bright tube and its halo, [Seoul](https://best-day-ever.github.io/bde-pictureformer-public/#seoul) for glowing signs, [Leaves](https://best-day-ever.github.io/bde-pictureformer-public/#leaves) for blue LEDs and [Plumage](https://best-day-ever.github.io/bde-pictureformer-public/#plumage) for daylight detail.

**Original RAW** links to the photographer’s full camera file. **Download Bayer crop** saves the exact counts used here. The browser subtracts the site black levels, averages the two greens in each 2 × 2 tile and applies one common scale. There is no white balance or camera colour matrix. Camera RGB is signed. To keep the display curves independent too, select **Pictureformer (Mix Off)**. See [source credits, file layout and measurements](research/plates.md).

## Start with the camera

[Explore the neon studies](research/neon/README.md) with blue LEDs, a red shirt in mixed light, a simulated veil and a gradient test. Compare the images here or build the blind offline viewer from five openly licensed RAW photographs.

[Compare native sensor records with a colourimetric fit](arriraw/README.md#run-the-spektrafilm-layer-comparison) using Andrea Volpato’s spektrafilm model. Run `uv run --script arriraw/film_layers.py "/path/to/clip.mxf"` for a linked A/B wipe through the same Kodak 500T negative and 2383 print. The developer can also export both sides as float EXRs.

For packed or [HDE](arriraw/README.md#read-hde-directly) 13-bit ALEXA 35 MXF, [open the RAW developer](arriraw/README.md). It lets you compare the same capture before and after a camera colour fit. Choose **Pictureformer** to work directly with the reconstructed records, **Manual** to set each step or **ARRI style** to try a fit measured against Resolve on one public frame. The [16 editable looks](arriraw/README.md#try-the-16-looks) include independent and shared shoulders, optical printing, four Kodak-inspired negative curves and monochrome filters. Hold the dyes fixed and compare native records with the same records after a colour fit. For the source version, run locally with [uv](https://docs.astral.sh/uv/).

```sh
uv run --script arriraw/develop.py "/path/to/clip.mxf" --frame 0 --look 500t
```

[Develop other camera formats](arriraw/README.md#open-other-cameras) with the same looks and EXR exports. DNG sequences and supported Bayer stills expose the sensor controls. X-Trans RAF, linear RGB DNG and EXR enter as RGB.

Set **Input Space** to the signal that actually reaches the node. Leave **Formation Basis** on **Direct** for a camera original. This decodes the transfer curve, keeps each linear record in its own coordinates and applies the creative interaction there. The default **Sensor Linear** expects already prepared three-channel records. Change it for log and named RGB sources.

| Signal at the node | Input Space | Formation Basis |
|---|---|---|
| Prepared native sensor RGB before a colour-correction matrix | Sensor Linear | Direct, always |
| Original ARRI LogC3 EI800 or linear AWG3 | LogC3 EI800 or Linear AWG3 | Direct |
| Original ARRI LogC4 or linear AWG4 | LogC4 or Linear AWG4 | Direct |
| Linear Rec.709 or linear Rec.2020 render | Linear Rec709 or Linear Rec2020 | Direct |
| AWG4 plate carried in unclipped linear Rec.2020 | Linear Rec2020 | AWG4 to return to the plate coordinates |

**Sensor Linear** needs linear RGB after black-level correction, demosaicing and known channel gains, with a neutral reference balanced and exposure normalized so that 18% grey lands near 0.18. Keep signed noise and headroom. The host nodes need the developer or another RAW reader to prepare a mosaic first. No universal matrix exists for arbitrary sensor sensitivities, so this input ignores basis overrides. The playground disables them. If a decoder already delivered AWG4, select that space. Assigning Sensor Linear cannot remove earlier processing.

For mixed cameras and CG, agree on one scene-linear working space before combining layers. Linear Rec.2020 is a useful D65 option when supported. Preserve negative coordinates and use the analytic node. There is no single original camera for a mixed image. A basis override can invert a known matrix conversion. It cannot undo clipped channels, a baked look or unknown gamut compression.

**Try the camera experiment.** Choose RGB wedge, set Origin to AWG4, Form in to Rec.2020 and Inspect to Negatives. Green lights up in the red sweep. Switch Form in to Direct and the mask clears. Origin assigns meaning to the same synthetic samples. With Direct selected, changing Origin alone keeps the picture identical. See [the numerical example](research/README.md#camera-round-trip).

**Updating an earlier copy** · Replace the whole node and reselect both menus. The first two input options and the first formation option have changed meaning. Check any saved presets before use.

## Adjust the image

- **Exposure EV** applies linear gain from −6 to +6 stops.
- **Contrast** pivots the response around 18% neutral, which encodes to 0.41 at zero exposure. Match a LUT with the values below.
- **Record Mix** lets weaker records rise as the strongest ones approach their limits. Zero tests independent channels. Higher amounts can erase material colour early.
- **Flight** biases the interaction of green with red and blue. It depends on Record Mix. It has no effect at zero mix.
- **View** selects Picture, Negative Records or Toe Mask. The masks flag each affected RGB component separately. Negative Records checks after basis conversion and exposure with a −0.000001 threshold. Toe Mask shows where the signed continuation acts after mixing. Return to Picture for output.

## Four 65³ LUTs

All four cubes take **full-range ARRI LogC3 EI800 / ARRI Wide Gamut 3** on [0,1] and produce the SDR output above. Prefer tetrahedral interpolation. For another source, use an explicit scene-to-scene conversion to LogC3 EI800 / AWG3 upstream, with creative or display rendering disabled. Check for values outside the cube domain. Use the analytical node if those values matter.

| [Soft](exports/Pictureformer_01_LogC3_Soft.cube) | [Base](exports/Pictureformer_01_LogC3_Base.cube) | [Firm](exports/Pictureformer_01_LogC3_Firm.cube) | [Hard](exports/Pictureformer_01_LogC3_Hard.cube) |
|---|---|---|---|
| 0.82 | 1.00 | 1.16 | 1.34 |

For a direct comparison, set Input Space to LogC3 EI800, Formation Basis to Direct, Exposure to 0, Record Mix to 0.14 and Flight to 0.35. For original LogC4 or prepared sensor records, the matching analytical input avoids an extra conversion for the LUT. Each cube samples only the pointwise model. The optional local mix experiment runs solely in the playground.

## Rebuild and test

Use Python 3.10+ and NumPy. The independent LUT checks use PyOpenColorIO 2.5 and the arithmetic harness uses a C++17 compiler. The reference build used Python 3.14, NumPy 2.5.5 and OpenColorIO 2.5.2.

```sh
python3 -m pip install numpy opencolorio
python3 build.py
python3 build.py --check
python3 -m unittest discover -s tests -v
```

With Playwright and Chromium available to Node.js, run `node tests/playground.cjs` to check the diagnostic masks and pixel probe for all four named bases and the sensor path. Run `node tests/plates.cjs` to verify every camera RGB sample and interactive loading.

Every build generates the three tools, four cubes, [checksums](exports/manifest.json) and viewer from [the model](src/model.py). Use `python3 build.py --out ../study-01` for a separate output directory. Generated files with the same names are replaced. Compare changes in the generator and tests before replacing a previous experiment.

**Offline use** · In the standard build, open `docs/index.html` and choose the matching file from `docs/plates/` when prompted. Browsers restrict direct local file access. For one self-contained HTML with all four Bayer crops and the film comparison, run `python3 build.py --inline --out ../pictureformer-offline` and open the resulting `docs/index.html`. Keep the companion `why.html` beside it for the illustrated article. The default build keeps the plates separate.

**Verification scope** · Resolve's native DCTL validator accepted the shader. Fusion Studio 21 rendered test patches. The Nuke expressions passed an arithmetic check, and licensed Nuke import and rendering remain unverified. Run `Nuke15.0 -t --safe tests/nuke_smoke.py` from a fresh licensed terminal process. The public examples are still frames. Calibrated viewing and realtime playback remain untested.

## Attribution

This independent experiment draws on [Troy Sobotka’s writing](https://hg2dc.com/), [Scise](https://github.com/sobotka/scise/wiki/Picture-Formation) and his [AgX discussion](https://github.com/sobotka/AgX-S2O3/discussions/2). See [research notes](research/README.md) for other influences, our assumptions and tests that could disprove them. No endorsement is implied.

The standalone playground includes [Sofia Sans Extra Condensed](https://fontsource.org/fonts/sofia-sans-extra-condensed) and [Barlow](https://fontsource.org/fonts/barlow). Their SIL Open Font License notices are embedded in the HTML.

## Licences

BDE’s original colour tools and host exports use the [MIT licence](LICENSE). The integrated RAW developer with the film adapter is distributed under [GPLv3](arriraw/COPYING.spektrafilm). See [component licences and asset credits](NOTICES.md) before reusing code or media.

This product includes DNG technology under license by Adobe.
