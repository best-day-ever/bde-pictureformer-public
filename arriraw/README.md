# Develop camera RAW in Pictureformer

[Follow one Bayer tile](RAW.md), [check a camera format](CODECS.md) or [encode a scene-linear EXR as CinemaDNG](ENCODE.md). ARRIRAW and HDE support is read-only.

Open a packed or [HDE](#read-hde-directly) 13-bit ALEXA 35 MXF, [older ARRIRAW](#open-older-arriraw) or [another camera format](#open-other-cameras). Choose from four standard modes or the optional [spektrafilm layer comparison](#run-the-spektrafilm-layer-comparison), and [try 16 editable looks](#try-the-16-looks) on the same frame. Hold a view, change a setting and drag the wipe across an eye, a highlight or a patch of saturated paint. Every processing stage can be inspected and exported as 32-bit float EXR.

[![Portrait and colour chart in the ALEXA 35 developer, with the Original look on native records at +1 EV.](screenshots/picture.png)](screenshots/picture.png)

*The portrait and chart screenshots use one frame of [BDE’s own ALEXA 35 camera test](../NOTICES.md#images-and-film-data). The camera original stays with BDE. For a downloadable example, use the separate ARRI sample below.*

## Command line and batch jobs

[Open a RAW still in ACEScg](OCIO.md) with `./pictureformer ui image.ARW --to ACEScg`. The OCIO selector on the right switches between colour spaces and display views. Use the usual **Choose RAW** launcher to work directly with the camera records.

[Use Pictureformer as a CLI or local MCP server](HUB.md) for metadata, frame ranges, independent still batches, recipes, float EXR sequences and FFmpeg movies. The interactive developer and hub share the same camera and picture formation controls.

## Open a frame

Download the [whole repository](https://github.com/best-day-ever/bde-pictureformer-public/archive/refs/heads/dev.zip) and unpack it. Get the one-frame MXF under [Helen & John on ARRI’s sample page](https://www.arri.com/en/learn/camera-systems/camera-sample-footage-reference-image), or use your own packed or HDE MXF. From the repository root, with [uv](https://docs.astral.sh/uv/) installed, run

```sh
uv run --script arriraw/develop.py "/path/to/clip.mxf" --frame 0
```

The first run installs Python dependencies. A local browser window opens. Keep the terminal alive while working and press Ctrl+C to stop. The developer binds to a random loopback port. Local clips and numbered sequences get a [playback timeline](#play-and-zoom). It sends no footage to a hosted site. Use `--no-browser` to print the local URL without opening a window. For ARRIRAW MXF only, `--ssh my-host` reads an absolute remote path over an existing verified SSH connection with Python 3 on the other end. It reads the requested frame and metadata without a persistent mount.

The following table describes the ALEXA 35 controls.

| Starting point | What changes | Use it to |
|---|---|---|
| **Manual** | Unity white balance, edge-directed green, editable offsets, scale and gains. Colour matrix and spectral model start bypassed. | Inspect black and green-row differences, compare reconstruction methods or build a new response. |
| **ARRI style** | Bilinear demosaic, sample-based gains, EI and white-balance trims, fitted camera-to-AWG4 approximation and LogC4. Optional REVEAL display LUT. | Compare with an ungraded Resolve Studio decode under similar light. |
| **Pictureformer** | Balanced, scaled camera records enter the same integration, toe and finish expressions as [Pictureformer 01](../src/model.py). Both colour conversion stages start bypassed. | Explore picture formation before a camera colour fit. |
| **Dye print** | A synthetic negative and print replace the final Pictureformer curve. | [Study dye overlap](#develop-a-dye-print) or [compare original and fitted records](#test-the-spektrafilm-conjecture). |
| **spektrafilm** | Optional model with shared RAW settings and two live print paths. | [Compare layer inputs in a linked wipe](#run-the-spektrafilm-layer-comparison). |

Each mode retains its edits until reset. **Inspect** selects an intermediate. **Output** changes the processing path. The default Pictureformer, dye print and ARRI-style gains come from a grey card in ARRI’s Helen & John sample. For another shot click **Pick 18% grey** on a real, evenly lit 18% reference. The picker averages a small patch of reconstructed RGB and resets temperature and tint trims. A white object is usually too bright to establish 18% exposure. You can also enter the three gains and scale directly.

[![A vertical wipe through two chart patches compares Native on the left with Fit on the right.](screenshots/compare.png)](screenshots/compare.png)

*Select **Pictureformer → Original**, add one stop and zoom into a colour patch. Hold **Native** for a wipe and switch to **Fit**. The divider cuts through the same patch so you can see what the camera matrix changes.*

## Play and zoom

Open a local clip or a folder of numbered RAW or EXR frames. Start with a short loop. The timeline counts from zero, so **0–23** covers 24 frames. Change the start and end with **In** and **Out**, then click **Cache**. Orange marks full RAW frames in memory. Lilac marks signed RGB reconstructions retained after the full records have been evicted. Teal shows rendered previews. Brighter sections are decoded in the browser. Open **Cache settings** for memory use, the active renderer and the measured playback rate. **×** clears the cache and refreshes the current frame.

```sh
./pictureformer ui shot.mxf --fps 24 --cache-mb 2048
./pictureformer ui ./plates --frame 12 --from ACEScg --view "ACES 2.0 SDR"
```

| Action | Controls |
|---|---|
| Play, pause, repeat | **Space**, **Play** and **Loop**. Set a review rate between 1 and 120 fps. |
| Seek or step | Drag the timeline, type a frame index and press Enter, or use **←** and **→**. |
| Set a loop | **I** and **O** mark the current frame. The reset arrow restores the full clip. |
| Inspect detail | Scroll over the image or use **+** and **−**. Drag to pan. Click the image for 16×, or press **F** to fit. In a split film view use Shift-drag to pan and a normal drag to wipe. |
| Save the current frame | Pause and choose **Export stage EXR**. The writer uses the complete source frame at the chosen stage’s resolution, even when the viewer is zoomed. |

During playback the browser zooms the cached overview. Pausing requests a fresh crop from the source, with neighbouring pixels for reconstruction and spatial effects. **Live dials** keeps the transport running when you adjust controls on the same stage. Rapid edits are combined so that each frame can finish. Turning it off restores pause-on-edit. Changing inspection stage pauses review. The cache distinguishes the settings, inspection stage, renderer, OCIO selection, crop and film comparison. The same developer settings stay in effect across the range. With RAWtoACES the upstream camera transform is evaluated per image.

The viewer reads ahead and waits for missing frames. Expensive decoders can run below the requested speed on the first pass. **Cache** stops when the range fills or its beginning falls out of memory. Shorten the range or increase `--cache-mb` to fit a longer loop. There is no audio. Sequence gaps follow the available files in numeric order.

### Cache settings

- **Auto** proposes a budget for up to 96 frames, allowing space for the reconstruction. It aims to use at most one fifth of physical RAM, with a 1 GiB minimum and a 16 GiB ceiling. Edit **Server MiB** (16–32768) and **RAW share** (10–95%), then click **Apply**. The server keeps entries that still fit.
- Metal starts with the automatic budget and 85% for camera records. Other paths default to 1024 MiB and 40%. Use `--cache-mb` to override the starting size. With a share of 70% or more the Cache button checks both the source and preview coverage. Smaller shares favour replaying rendered views.
- A full RAW frame lets you change black level, sensor gains and demosaicing without rereading the file. The signed reconstruction sits before white balance and exposure. Once RAW fills the pool, up to half of it can hold these smaller RGB buffers. White balance, exposure, colour matrices, grain, spatial controls and print settings can then change without decoding again. Sensor changes, source crops and exports return to the original records as needed.
- The browser keeps a separate decoded queue up to one quarter of the server budget, capped at 192 MiB. The starting frame, an oversized active frame, a held wipe, browser allocations and temporary CPU and Metal buffers can require extra memory. No cache files are written. Restart after replacing source files or external calibration assets.

### Metal on Apple silicon

Open a local ALEXA 35 ARRIRAW MXF using the independent reader. The viewer compiles its local native helpers with `xcrun clang++` in a private temporary directory. Xcode or Command Line Tools and a Metal-capable Apple GPU are needed for acceleration. No extra Python dependencies are required. The viewer falls back to the CPU when acceleration is unavailable. Use `--renderer cpu` to run the reference path from startup. The **Metal** checkbox switches the monitor renderer during a session and leaves the decoded records in RAM.

Source crops, early data planes, dark or flat maps, OCIO, reference LUTs, paired spektrafilm and full-resolution EXR processing use the CPU. The playback rate is a target. Expensive stages and uncached source reads can run below it. The GUI reports actual frame advances. Rendering a crop, monitoring in Metal and playing at a reduced resolution leave the saved recipe and full-frame export path intact.

### Live grading

**ProMotion · up to 120 Hz** is a separate switch under **Cache settings**. Leave **Metal** and **Live dials** on. Start in **Pictureformer** and move exposure, temperature, tint, mix or contrast. The local browser receives one signed float32 reconstruction per source frame. A [WebGL 2 shader](dial_shader.js) redraws that texture on the display clock while the playhead stays at the clip rate. The Hz readout counts redraws during edits. The fps readout counts video frames. Neither can measure physical panel refresh.

- The fast path covers exposure, Pictureformer, ratio and silver, including white balance, normalization and a forward matrix. Sensor edits such as black level and demosaic request a fresh reconstruction.
- Spatial effects, grain, spectral response, matrix inversion, dye printing, unsupported views and missing WebGL return to the server preview. Detail crops still read the source. Switch ProMotion off for the histogram, range and held wipe. Export always uses the full-resolution pipeline.

## Open other cameras

On macOS, with uv installed, open [choose.command](choose.command) in the downloaded repository or run `zsh arriraw/choose.command`. Pick **File** for a still or clip, or **Sequence folder** for a numbered sequence. The frame prompt chooses the starting position. The left panel identifies what the decoder delivered. **Bayer** starts with a mosaic and exposes black offsets, flat and dark correction, per-filter gain and three reconstruction choices. **Linear RGB** starts after reconstruction. For any input, try **Manual** for unity gains or **Pick 18% grey** for a neutral exposure reference. Hold the image for a wipe, change a look on the right, then inspect or export any available step. EI is available for ARRIRAW. The LogC4 fit, REVEAL and paired spektrafilm experiment require ALEXA 35 input.

| Source | First available data | What to expect |
|---|---|---|
| [Older ARRIRAW](#open-older-arriraw) | 12-bit AL mosaic | Open an ARI or ARX frame, a sequence folder or a supported Mini or Mini LF MXF. |
| Bayer DNG, ARW, SR2, CRW, CR2, CR3, NEF, NRW, RW2, ORF | Visible mosaic counts | Black offsets and phase from LibRaw. Direct and Dye start with as-shot gains if available. |
| Numbered DNG folder | Selected DNG frame | Use a single numbered sequence with one common prefix. Frame 0 is the first file in numeric order. Gaps are skipped. Replay checks that the saved index still selects the same DNG number. Use `--frame` to choose another index. |
| Fuji X-Trans RAF | LibRaw camera RGB | Demosaiced in LibRaw with unity WB, no auto-brightening and linear 16-bit output. The reader clips to that range. |
| Linear RGB DNG, including a tested Apple ProRAW sample | Stored RGB after offset and white normalization | Earlier camera processing remains. Computational photography can alter the records. |
| [Phantom CINE P10](#open-phantom-cine) | 10-bit codes and linear Bayer counts | Independent reader. Select the stored frame index, then inspect each stage before demosaicing. |
| Floating RGB EXR | Linear RGB in the supplied primaries | Develop directly or name the input space for [OCIO](OCIO.md). |

```sh
uv run --script arriraw/develop.py still.ARW --mode manual
uv run --script arriraw/develop.py frame.dng --look 250d
uv run --script arriraw/develop.py "/path/to/DNG sequence" --frame 12 --look chrome
uv run --script arriraw/develop.py linear.exr --look 500t
```

**Stills.** The standard launcher uses Python 3.11 or later and [rawpy](https://letmaik.github.io/rawpy/api/rawpy.RawPy.html). [LibRaw’s camera support](https://www.libraw.org/supported-cameras) varies by model and compression. The [CLI guide](HUB.md#cameras-and-metadata) lists the still families, including PEF, RWL, 3FR, FFF, IIQ and legacy formats. A supported suffix alone cannot guarantee a decode. The reader expects a 16-bit integer buffer, an RGB Bayer tile, a supported X-Trans pattern, monochrome samples or a compatible RGB stack including linear DNG. It keeps stored orientation and drops a final odd row or column on Bayer inputs, reported in the panel. It uses LibRaw's visible buffer, including any corrections already applied when unpacking. DNG opcodes, spatial black patterns and camera profiles are not independently evaluated.

Bayer counts skip ARRI’s log expansion. Inspect **Photosite codes** for the stored values and **Linear mosaic counts** for their float representation. The initial scale is white minus the mean of the two green offsets. That places nominal sensor saturation near 1.0, so a scene may look dark until you set a grey reference or adjust exposure. Black subtraction preserves negative samples. For RGB inputs, inspect **Source RGB**. The initial scale is 1. All paths retain the editable filter model, custom matrix, exposure, spatial effects, 16 looks, dyes and float EXR export. A saved recipe records the decoder, source type and settings without embedding the input path. Replay it on the same input with `--recipe my-frame/recipe.json`. Matching metadata cannot establish that two frames came from the same camera.

**Sample checks.** We checked Bayer, linear DNG and X-Trans paths with [public RAW samples](https://github.com/tellodaniel/revelraw-sample-raw-files) from 13 cameras. Eleven returned Bayer counts. The X-T4 and iPhone 12 Pro entered as RGB. Folder indexing is tested separately. The examples here use local files. No images from these cameras are included.

### Open older ARRIRAW

Choose **File** for one `.ari`, `.arx` or `.mxf`. For an MXF, select **ARRIRAW**. Choose **Sequence folder** for one numbered ARI or ARX take. Frame 0 is the first file in numeric order, even when the filenames start at a higher number. A single ARI or ARX file contains one frame.

**Watch for gaps.** The index counts available files. The viewer warns about missing numbers and shows the selected number’s offset from the first. For files 100, 101 and 103, index 2 selects file 103. Its offset is 3. Use MXF frame 3 for a comparison if both copies start together.

| Tested family | What to open | Stored Bayer layout in the samples |
|---|---|---|
| ALEXA XT | `.ari` | GRBG from RDD 30 |
| ALEXA SXT | `.ari` | GBRG |
| ALEXA LF and ALEXA 65 | `.ari` | GRBG |
| ALEXA Mini | ARRIRAW `.mxf` | RGGB |
| ALEXA Mini LF | ARRIRAW `.mxf` or HDE `.arx` | GRBG |

```sh
uv run --script arriraw/develop.py frame.ari --mode manual
uv run --script arriraw/develop.py "/path/to/ARX sequence" --frame 12 --look 500t
uv run --script arriraw/develop.py mini.mxf --frame 0 --stage linear --export mini-sites
```

**Start with the sensor.** Choose **Manual**, then inspect **ARRIRAW · 12-bit AL codes** and **ARRIRAW · 16-bit linear Bayer**. The first is what the camera stored. The second expands each sample before subtracting black. At **Calibrated sites**, choose **Detail**, hold the image and wipe against **Reconstructed RGB**. The viewer keeps the whole stored raster, including margins. It reports the active picture rectangle separately.

**Start with the camera settings.** Pictureformer and Dye use the recorded white balance gains and EI. Manual starts with unity gains and a neutral EI multiplier. In each mode you can edit the offsets, gains, demosaic, response, matrix and exposure, then try the picture formation controls. The ALEXA 35 colour fit and its LogC4, REVEAL and paired film comparisons stay off these cameras. [See the packing rules and test results](CODECS.md#older-arriraw).


### Open Phantom CINE

In **Choose RAW** select **File**, pick a colour `.cine` and enter a frame index starting at zero. The developer reads that frame directly. You can also run the first line below to open it or the second to export the linear mosaic to a new folder. No host decoder is required.

```sh
uv run --script arriraw/develop.py clip.cine --frame 0 --mode manual
uv run --script arriraw/develop.py clip.cine --frame 0 --stage linear --export phantom-sites
```

Choose **Phantom · P10 codes** under **Inspect** to see the stored numbers. **Phantom · 12-bit linear Bayer** shows the expanded values before black subtraction. **Calibrated sites** and **Reconstructed RGB** make a useful wipe. The camera frame number in the panel can be negative. Use the zero-based stored index for `--frame`. The controls start at unity balance with the camera matrix bypassed. For a neutral reference, pick an evenly lit grey card in the shot.

Only packed P10 colour files with supported Bayer layouts are enabled. [See the format limits, curve and verification](CODECS.md#phantom-cine).

## Try the 16 looks

For ARRIRAW, start with **Native** under the image. Pick a family at the top of **Picture formation** and click a thumbnail. The developer makes these small previews locally from the current exposed records. RAW changes update the thumbnails. Picking a look replaces the right-hand controls and their bypasses, keeping the left side, the record route and exposure fixed. Click **Undo** to recover a custom setup. Use **Hold for wipe** before picking a second look.

| Family | Look names and CLI keys | What to try |
|---|---|---|
| Records | Original `original`, Independent `separate`, Hold ratios `ratio`, Hot light `glow` | Raise exposure two stops. Compare bright signs, skin and chart patches as the channels approach white. |
| Prints | Contact `print`, Hard chrome `chrome`, Rose fog `fog`, Bleach skip `bleach` | Compare tightly separated dyes with a flashed print. Try silver retention, then reduce Print EV to bring the midtones back up. |
| Stocks | 50D `50d`, 250D `250d`, 200T `200t`, 500T `500t` | Compare full treatments, or change only the curve under **Film negative**. |
| Silver | Panchromatic `pan`, Ortho `ortho`, Red filter `red`, Split tone `split` | Watch the red patch and lips as you change the three filter weights. Try cool shadows and warm lights. |

```sh
uv run --script arriraw/develop.py source.mxf --look 500t
uv run --script arriraw/develop.py source.mxf --look bleach --stage retention --export silver-density
uv run --script arriraw/develop.py source.mxf --recipe silver-density/recipe.json --look ortho --export ortho
```

**Independent** applies the Pictureformer response separately to each record with zero mix. **Hold ratios** maps the maximum positive record through that response. Each display-linear channel gets the resulting brightness times its own fraction of the maximum. All-black input stays black. Mix and toe can change ratios before this operation. **Hot light** starts with both local interaction and redistribution of bright light enabled.

[![Nikon D610 blue leaves at +2 EV with Independent on the left and Hold ratios on the right.](screenshots/ratios.png)](screenshots/ratios.png)

*Download [Daniel “koolfy” Faucon’s original NEF](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226). Open the full file in the developer, select +2 EV, hold **Independent** for the wipe and switch to **Hold ratios**. The developer uses its demosaic and as-shot gains here. The [browser sample](../research/plates.md) uses unity gains. Photograph and developed comparisons licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).*

```sh
./pictureformer ui /path/to/20200515_0052.NEF --mode direct
```

The **Silver** looks combine the linear records with normalized, nonnegative filter weights. Setting all weights to zero gives black. Inspect the single-channel **Monochrome record** before the display response. Toning adds opposing red and blue biases to the encoded ramp with zero change at its endpoints. **Bleach skip** instead adds a neutral density proportional to mean print density across the three dye layers. Inspect **Dyes + retained silver** to see how much density the print gains. These are creative models.

[![The same face at +1 EV with Hard chrome on the left and Split tone on the right.](screenshots/silver.png)](screenshots/silver.png)

*Hold **Prints → Hard chrome** and choose **Silver → Split tone**. Watch the change in the lips and the shadows around the eyes.*

**Exposure grain** multiplies all three incoming records by the same random exposure factor after toe protection. Amount sets the scale in stops. Size sets the spacing of a smoothly interpolated noise field in sensor pixels. Grain is repeatable at a given stored frame and position. The overview attenuates fine grain when reduced. Check **Detail** and export **Grain exposure** for the actual values. A zero amount or bypass removes this step. Silver retention behaves the same way at zero.

### Separate stock response from print timing

The four **Stocks** buttons combine a curve with our choices for timing, diffusion, grain and dye controls. For a controlled test start from **Prints → Contact**. Hold for wipe, then change only the **Film negative** dropdown. The small graph shows the three developed density channels for equal inputs from −8 to +8 stops around 0.18. It scales to the larger of nominal D max and the peak response. Keep slope at 0.60 for the original stop spacing. The timing buttons below the thumbnails keep the chosen curve, grain and silver retention.

[![Four stock previews and the selected 500T curve beside the BDE portrait.](screenshots/stocks.png)](screenshots/stocks.png)

[stocks.py](stocks.py) contains approximate readings of the sensitometric plots on page 3 of Kodak’s VISION3 technical sheets for [50D 5203](https://www.kodak.com/content/pdfs/motion/KODAK-VISION3-50D-5203-7203-technical-information.pdf), [250D 5207](https://www.kodak.com/content/pdfs/motion/KODAK-VISION3-250D-5207-7207-technical-information.pdf), [200T 5213](https://www.kodak.com/content/pdfs/motion/KODAK-VISION3-200T-5213-7213-technical-information.pdf) and [500T 5219](https://www.kodak.com/content/pdfs/motion/KODAK-VISION3-500T-5219-7219-technical-information.pdf). Each channel has nine rounded samples spaced two stops apart, with the ends read just inside the chart. We interpolate monotonically, subtract the low endpoint and normalize the span. For a normalized value `t` and its middle-grey value `g`, use `t / (t + (g / (1 − g)) × (1 − t))`. That aligns grey to half of D max before coupling and dye gain. Exposure outside the sampled range holds at either endpoint. Slope changes the stop spacing around grey.

The normalization discards absolute film speed and base density. The D/T labels identify the reference stock. They leave the digital camera’s EI, illuminant and white balance untouched. The dyes, printer, grain and halation are synthetic. Expect a useful comparison of response shapes and artistic interpretations. Accurate reproduction of a physical stock, its spectral sensitivity and a particular lab process would need further measurements.

### Run the spektrafilm layer comparison

For [Troy Sobotka’s prediction](https://mastodon.art/@troy_s/117298558191090364), look at the catchlight, the forehead and the edge of the hair against the white chart. As you add exposure, does one version make it easier to follow a surface through a highlight?

```sh
uv run --script arriraw/film_layers.py "/path/to/clip.mxf" --frame 0
```

This opens the same local developer with a fifth mode. On first use, uv installs Python 3.13 and [Andrea Volpato’s spektrafilm 0.3.4](https://github.com/andreavolpato/spektrafilm/tree/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc) in a separate environment. The script pins the source archive and skips the external GUI packages. The first pair can take a little longer while the model initialises. Use `--offline` before `--script` after the packages are cached. The regular launcher keeps its smaller dependencies.

[![The same ALEXA 35 frame through the 500T and 2383 simulation. A uses Native and B uses Fit plus spectral.](screenshots/layers.png)](screenshots/layers.png)

*Both sides use the same negative and print. Move the divider across the skin and the saturated patches to compare the inputs to the film model.*

1. For a new shot, check black levels, pick a neutral 18% patch and check **Exposure scale**. Both sides share one reconstruction, white balance, normalisation and exposure. The public sample lacks black metadata. Here we use 256 linear counts.
2. Drag the divider or use **A**, **B**, **W** for wipe and **X** for swap. Both sides update together. Use **Detail** or click a point in a solo view to inspect a sensor crop. Adjust exposure and repeat at the same location.
3. Switch **B** between the three paths below. **Inspect** can show signed inputs, the negative-channel mask, layer exposures, negative density, print density and the final scan. The difference readout uses those values before 8-bit conversion. The histogram follows the displayed solo image or the right side of the wipe.

| Side | Input to the 500T negative | What changes |
|---|---|---|
| A · Native | Each balanced sensor channel drives the corresponding red-, green- or blue-sensitive record, with a fixed stock-specific gain. | No camera matrix or scene spectrum estimate. |
| B · Fit + spectral | Apply the [one-frame fit](#how-close-is-the-fit) to linear AWG4, then run spektrafilm’s [RGB-to-layer exposure model](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/runtime/stages/filming.py#L53-L118). | Both the matrix and the exposure model change. This is the ordinary spektrafilm input path. |
| B · Fit only | Apply just the fit, then use A’s channel mapping and gains. | Isolates what the matrix does before the nonlinear stages. |
| B · Fit + inverse | Apply the same matrix and its inverse with no clamp between them, then take A’s route. | Checks numerical reversibility. |

**What “direct” means here.** Native RGB consists of relative camera responses. We have no measured ALEXA 35 spectral sensitivities, so equating each sensor channel with a film record is an experimental choice. To set units, we expose a fixed linear AWG4 grey of (0.18, 0.18, 0.18) through spektrafilm once. Divide its three layer exposures by 0.18 to obtain gains of approximately (5.51452, 5.42915, 5.04564). These are constant across frames. No pixel from the native image passes through the AWG4 fit. Three records cannot uniquely recover the spectrum that hit the camera.

For the direct paths we keep signed values up to the film boundary, then compute `log10(max(record, 0) × gain + 1e-10)`. Fit + spectral leaves that conversion to spektrafilm. Both branches enter the same [simulation](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/runtime/pipeline.py#L170-L189) at `log_e_film`. They develop the negative, expose and develop the Kodak 2383 print, scan it and encode Rec.709 gamma 2.4. The upstream [deterministic settings](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/runtime/params_builder.py#L99-L144) turn off grain, halation, auto exposure and other image-dependent adjustments. The model calculates printing and scanning spectrally. The playground’s display cube and the synthetic dye controls stay out of both paths.

**What we measured.** The 1152 × 791 overview of the public Helen & John frame uses edge-directed green, 4 × 4 linear averaging before formation and the default grey-card gains. The two middle columns are mean absolute RGB differences from A in gamma-encoded 0–1 units. The last columns measure the contrast of one shirt stripe.

| EV | Fit + spectral | Fit only | Stripe on Native | Stripe on Fit + spectral |
|---:|---:|---:|---:|---:|
| −2 | 0.00505 | 0.00367 | 0.6361 | 0.6355 |
| 0 | 0.01244 | 0.00879 | 0.3336 | 0.3336 |
| +2 | 0.01746 | 0.01232 | 0.0759 | 0.0756 |
| +4 | 0.01540 | 0.00960 | 0.0083 | 0.0083 |

To repeat the stripe measurement, linearise the displayed codes with power 2.4 and compute Y using (0.2126, 0.7152, 0.0722). Average Y over rows 495–504 at columns 1016–1018 for the bright cloth and 1012–1014 for the dark stripe. Coordinates start at zero at top left. Divide the difference of those two means by their sum. The overview is a different sampling scale from the full-size EXRs.

The blue backdrop and chart differ visibly. Both paths lose contrast on this stripe at nearly the same rate. The largest Fit + inverse discrepancy over the four overviews was below 0.00000012. At 0 EV, the full 4608 × 3164 A/B scan had a mean absolute difference of 0.01289. Five 16× crops matched their full-resolution pixels exactly on both sides. This single scene gives no clear advantage on the stripe test. A stronger test would hide the route names, randomise presentation and ask viewers to follow moving reflections and translucent edges across different illuminants. The present tool develops single frames.

**Export both** writes separate float EXRs for A and B plus a replayable recipe. The signed input and layer stages keep linear values. The mask records negative inputs as 1. Density stages keep CMY values in RGB channels. The viewer scales layer exposure by 0.18 and density by ¼ for inspection only. The final EXRs are display encoded. A wipe is never baked into the files.

```sh
uv run --script arriraw/film_layers.py source.mxf --comparison fit --export pair
uv run --script arriraw/film_layers.py source.mxf --recipe pair/recipe.json --stage sf_layers --export layers
uv run --script arriraw/film_layers.py source.mxf --comparison round --stage all --export control
```

The [layer adapter](film_layers.py) is distributed under [GPLv3](COPYING.spektrafilm), the licence used by [spektrafilm](https://github.com/andreavolpato/spektrafilm). Volpato’s [profiles](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/SPEKTRAFILM_LICENSE.txt) carry CC BY-SA 4.0. The dependency supplies the profiles at runtime. The two other ways to work with 500T in this developer are the fixed camera LUT and the editable local stock interpretation below.

### Try the neon studies

[See the blue tube and leaf comparisons](../research/neon/README.md). The offline study adds four blind camera comparisons, a simulated veil over a night photograph and a signed gradient test. Each camera uses its own fitted matrix. The ALEXA 35 developer keeps its existing fit. [Build the viewer and replay the measurements](../research/neon/README.md#reproduce-the-six-comparisons).

### Compare with spektrafilm 500T → 2383

1. Choose **ARRI style** and **Fit**. Under **Inspect** pick **500T → 2383**. This applies the [project’s fixed comparison LUT](../research/comparisons.md#a-negative-and-a-print) to the estimated AWG4 LogC4 frame. If you have a matching full-range Resolve export, use **Resolve + 500T → 2383** to feed it directly.
2. Hold that view, choose **Native**, then **Stocks → 500T**. The second side uses the editable negative on the original records. Watch which differences persist when you change **Native** to **Fit** again.
3. For a test with one variable, compare the same editable print on **Native** and **Fit**. Changing from the fixed LUT to the editable model changes several things at once.

[![The 500T to 2383 LUT on the fitted image at left and the editable 500T interpretation on native records at right.](screenshots/film.png)](screenshots/film.png)

The fixed reference uses the repository’s verified 65³ table derived from [Andrea Volpato’s spektrafilm](https://github.com/andreavolpato/spektrafilm), [CC BY-SA 4.0](../docs/spektrafilm/SPEKTRAFILM_LICENSE.txt). [Generation settings and credits](../docs/spektrafilm/CHANGELOG.txt) travel with it. It applies tetrahedral interpolation to AWG4 LogC4 and delivers Rec.709 gamma 2.4 without spatial effects. Using a custom matrix assumes that you have mapped into AWG4. No matrix is inserted automatically. Use `--mode arri --stage film` or `--mode arri --resolve reference.exr --stage reference_film` with `--export` to save a comparison explicitly. Both are excluded from **Export all**.

### Develop a dye print

For a quick start run `uv run --script arriraw/develop.py source.mxf --mode dye`. In any other standard mode, choosing **Dye print** in the right-hand output menu carries the current RAW settings into the print. The four buttons across the top recall separate working settings. Each has its own **Undo** and **Redo** history. The left and right panels scroll independently. **Focus** hides both.

[![The BDE portrait in Dye print mode with neutral print timing and the Contact preset.](screenshots/dye.png)](screenshots/dye.png)

1. Choose **Native** and **Neutral**. Click **Hold for wipe**. Try **Warm**, **Dense** and **Soft**. These timing buttons change only the printer and paper controls and re-enable the printer. Watch the steps of the grey scale and the coloured patches. Drag a dial vertically, hold Shift for finer steps, use the arrow keys or type a value underneath.
2. Select **Negative transmission** under Inspect. Increase **Stops** in RAW decode. A more exposed negative blocks more light. Go back to **Dye print** and increase **Print EV** instead. This exposes the paper more and darkens the positive. A red printer light can move a neutral towards cyan.
3. Disable **Use overlapping dyes**. This gives independent absorption at unit gain. Set **Coupling** and **Mix** to zero as well to separate the three records through the print. Choose **Prints → Contact** to reset the entire formation, then change just the cyan width. Look for changes in the chart and skin together.
4. Open **Bloom & halation**. Dragging a control enables its stage. Bloom redistributes a share of bright detail in all channels. Halation spreads more red than blue. Under **Spatial highlights**, compare the effect of a local change to the record mix with the effect of spreading light. Watch where dark hair meets the bright chart.

[![A wipe across blue leaves shows negative transmission on the left and the positive dye print on the right.](screenshots/negative.png)](screenshots/negative.png)

*On [Daniel “koolfy” Faucon’s Nikon RAW](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226), choose **Dye print** at +2 EV. Hold **Negative transmission** and return to **Dye print**. Photograph and developed comparison licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).*

**What happens between the two sides?** [Andrea Volpato’s Spektrafilm](https://github.com/andreavolpato/spektrafilm) and the [OFX technical paper](https://spektrafilm.114c.de/technical/) motivated the separation of negative development, optical printing and viewing. [Saulala’s controls](https://app.saulala.com/) distinguish exposure and bloom before formation from display limits afterwards. The [model here](dyes.py) is an independent experiment with synthetic dyes. The optional stock curves change only negative development. We supply no scanner profiles or measured camera sensitivities.

| Inspect | What is in the float channels |
|---|---|
| Below zero | A one in each negative channel of the exposed RGB, before spatial processing or toe protection. The overview tests reduced RGB. Use detail or a full EXR to check individual pixels. |
| Negative density | Cyan, magenta and yellow optical densities in the R, G and B channels respectively. Increasing scene exposure builds density. Negative input values contribute zero exposure at this boundary. Coupling shares some of the resulting density between layers. |
| Negative transmission | RGB responses to a flat source passing through the developed negative. The preview shows an inverted image. |
| Print exposure | Transmission multiplied by 2 raised to the sum of Print EV and each RGB light setting, plus an equal flash in each channel. Printer bypass passes the transmission straight through. |
| Print density | A second set of CMY densities driven by the print exposure. The preview divides both density views by their respective D max. Read the actual EXR as data. |
| Paper transmission | Linear RGB responses to light passing through the simulated print, before display adjustment. |
| Dye print | Map the nominal print floor and clear paper to the selected linear black and white levels, bound the result and encode it for a gamma 2.4 display. |

The synthetic negative and the print each use a bounded density curve `D = Dmax / (1 + (pivot / exposure)^slope)` for positive exposures. The negative pivot is 0.18 and the print pivot is 0.081. The dye gains multiply the layers in both emulsions. At each of 16 wavelengths from 400 to 700 nm, three Gaussian absorption weights sum to one. The graph shows these relative weights, before dye gain. Light transmission is `10^(-sum(weight × density))`. The spectral calculation starts with the simulated dyes. The input is still three camera records. The RGB readout bands are illustrative and cannot establish the true scene spectrum.

The optional bloom and halation filter redistributes an intensity-weighted fraction of each positive channel through two box filters with reflected borders. Radius controls the approximate extent in sensor pixels. Knee sets the half-strength point in stops from 18% grey. On constant fields there is no change. Inspect the result before the usual Pictureformer integration and toe. The dye response then replaces the usual Pictureformer finish, so the two display responses never stack.

### Test the Spektrafilm conjecture

[Sobotka’s prediction](https://mastodon.art/@troy_s/117298558191090364) concerns how well the picture holds together when the original records enter formation directly. His [follow-up about gradient continuity](https://mastodon.art/@troy_s/117298692379745511) suggests a concrete question. Does the reflection still read as lying on the same curved surface when exposure changes?

For the native and fitted routes through Volpato’s actual model, use the [linked layer comparison](#run-the-spektrafilm-layer-comparison). For a separate demonstration with our synthetic dyes, choose **Dye print** and keep the negative, print and lighting controls fixed. Use the **Records** buttons under the frame. All three switch off the optional filter approximation. **Native** bypasses the matrix. **Fit** installs the public frame’s camera-to-AWG4 approximation. **Fit + inverse** runs that matrix and its inverse in sequence with no intervening clamp. This last path is a numerical control. The buttons can replace a hand-entered matrix. Use Undo to restore it.

Hold Native, choose Fit and study the cheek and the catchlight at the same stop. Repeat at −2 and +2 with a fresh hold each time. Use **Below zero** to find sign changes. If a difference disappears after the inverse, the coordinate change affected the nonlinear rendering. That alone says nothing about which version better conveys depth. A repeated preference for the fitted version under fixed viewing conditions would weigh against a universal advantage for native records.

On the Helen & John reference frame with the default neutral dye print, these are normalized gamma-encoded channel differences for the 1152 × 791 overview. The grey patch is shared. Only the record route and exposure changed.

| Stops | Mean absolute difference, Fit vs Native | Largest absolute difference, Fit + inverse vs Native |
|---:|---:|---:|
| −2 | 0.001715 | 0.00000030 |
| 0 | 0.003987 | 0.00000036 |
| +2 | 0.006774 | 0.00000036 |

These are measurements of this simulation on one capture. A test of perception needs observations across scenes. The small histogram counts each pixel of the live 8-bit monitor preview with square-root count scaling. It excludes the held side. Use the EXRs for numerical comparisons.


### Work back to the mosaic

Click a point on the frame to inspect a **16× detail**. Try **Manual → Calibrated sites → Hold for wipe → Reconstructed RGB**. The first view shows the mosaic as a single channel. Each position measures just one filter. Compare the eyelash and the reflection in the pupil. The second view estimates missing channels. Red and blue are bilinear in both full-resolution methods. Edge mode chooses the lower-gradient green axis at bracketed red and blue sites. Ties use both directions. Both methods preserve the measured values at their original sites. Bypassing reconstruction gives one RGB triplet per 2 × 2 tile, with the two greens averaged. The original staggered planes remain available.

[![BDE eye detail at 26×, with calibrated photosites on the left and reconstructed camera RGB on the right.](screenshots/sites.png)](screenshots/sites.png)

*Use **+** and **−** to adjust the magnification. [See both crops and the stored codes](RAW.md) at the same position.*

The overview averages down before the interactive colour operations. The error view takes absolute differences at the chosen reconstruction resolution before averaging. Use detail for small edges, full-size EXRs for measurement. Overview extrema belong to the preview. Detail includes a margin for interpolation and the spatial filter. A wipe freezes the displayed image. Click **Release wipe** to start a new comparison.

### Match Resolve and measure the difference

For this study we imported the public one-frame MXF into DaVinci Resolve Studio 21.2.2.9 on macOS, using a fresh unmanaged DaVinci YRGB project. Timeline and export were 4608 × 3164 at 24 fps. We left the camera decode at its defaults, with no grade or output transform. The reported capture settings were EI 800, 4920 K and tint −1. The render was RGB float ZIP OpenEXR with full data levels. Its gamma metadata was Log C4 and the imported source reported Wide Gamut 4. **The comparison EXR carries LogC4 values.** An ordinary scene-linear AWG4 EXR needs a different comparison.

```sh
uv run --script arriraw/develop.py source.mxf --mode arri --resolve resolve-logc4.exr
```

Select Resolve LogC4 and hold it. Switch to LogC4 for the fitted result. Inspect the error view at the chart and at fine edges. Error is magnified 20 times for display. EXRs retain the actual absolute differences. Use the same dimensions, orientation, frame, range and grading state. The developer can verify dimensions only.

For the SDR comparison, add `--reveal /path/to/ARRI_LogC4-to-gamma24_Rec709-D65_v1-65.cub`. Supply your own licensed copy of the table. Its digest must match [the existing pin](../src/references.py). The developer uses OCIO tetrahedral interpolation. Select **Resolve + REVEAL**, hold it and switch to **Pictureformer**. The latter already outputs a full-range Rec.709 D65 gamma 2.4 picture. Applying another view on top changes the comparison.

#### How close is the fit?

We assumed 256 linear counts for black because this older sample omits black metadata. The grey reference starts at (600, 2240) with a 200 × 120 pixel extent. Divide camera counts by channel means / 0.18. Decode the Resolve reference to linear AWG4. Fit a 3 × 3 matrix by least squares to alternating complete 32 × 32 block means using one RGB sample per Bayer tile. Test with full-resolution bilinear RGB and re-encode LogC4. The grey patch is shared. These holdouts test the matrix within one frame. They cannot establish accuracy on another camera, illuminant or exposure.

| Measurement in normalized LogC4 | Result |
|---|---:|
| Blocks fitted / held aside | 7,056 / 7,056 |
| Mean absolute channel error over held-out pixels | 0.002583 |
| Mean absolute error of held-out block averages | 0.000535 |
| Mean absolute channel error over the full frame | 0.002586 |
| 95th percentile absolute channel error | 0.007908 |
| Maximum absolute channel error | 0.150045 |

The large worst-case error matters. A matrix can bring broad patches close while leaving differences in texture, false colour and small highlights. The implementation uses independent interpolation and an empirical matrix. ARRI’s proprietary ADA-7, ACE4 and unit calibration remain outside this model. See [REVEAL](https://www.arri.com/en/learn/image-science/reveal-color-science) and [the LogC4 specification](https://www.arri.com/resource/blob/278790/bea879ac0d041a925bed27a096ab3ec2/2022-05-arri-logc4-specification-data.pdf).

To repeat the experiment, or fit a different camera setup, use the matching MXF and Resolve EXR. Change the card rectangle for your shot. Coordinates are zero-based, from top left, in stored pixels. Choose even x, y, width and height. Include varied colours across the frame. Use a fresh recipe filename.

```sh
uv run --with numpy --with scipy --with OpenEXR python -m arriraw.measure source.mxf resolve-logc4.exr --card 600 2240 200 120 --black 256 --save sample.json
uv run --script arriraw/develop.py source.mxf --recipe sample.json --resolve resolve-logc4.exr
```

The second command opens the saved settings for manual editing. On a new shot the most informative test is to apply that **same** recipe to another exposure without refitting. Use `--frame` to override the saved frame index.

### Read HDE directly

Open a 13-bit HDE MXF with the same command as packed ARRIRAW. The MXF descriptor selects the reader. **HDE** in the header confirms the format. Inspect **Photosite codes** or export `--stage codes` to stop before expansion. Both readers return the same kind of 13-bit AL mosaic. The packed diagnostic `--order rdd54` does not apply to HDE.

The [HDE reader](hde.py) implements the four-plane, 13-bit Bayer subset of [SMPTE RDD 51:2020](https://pub.smpte.org/pub/rdd51/rdd51-2020.pdf) in [RDD 54 MXF](https://pub.smpte.org/pub/rdd54/rdd54-2022.pdf) §6.2.2. It accepts HDE0 version 1, group type 0, configuration 1, with planar or sequential rows. It checks row header parity, lengths, group masks, dimensions, sample ranges and plane IDs. It restores the raster order of mixed-width groups, accumulates signed differences from the row start or last absolute group, then interleaves the planes. RDD 51 Table 8 skips indicator numbers 16–28. We continued the adjacent triangular pattern for widths 5 and 6. The reader fails on unsupported headers and reserved indicators.

We compared matching ALEXA 35 Xtreme **Oberföhring Dam** HDE and packed originals from [ARRI’s sample collection](https://www.arri.com/en/learn/camera-systems/camera-sample-footage-reference-image). The check is before black subtraction, interpolation or any colour operation.

| Public clip | Stored frames | Codes compared | Differences |
|---|---:|---:|---:|
| DW0001C021, 2048 × 1152 | 0–164, whole clip | 389,283,840 | 0 |
| DW0001C036, 4608 × 3164 | 0 only | 14,579,712 | 0 |

To compare every stored frame of two complete local files in order, run

```sh
uv run --with numpy python -m arriraw.verify_hde hde.mxf packed.mxf
```

The check requires matching frame count, dimensions, CFA, black and maximum metadata. It stops on the first unequal code. For C021 the SHA-256 of the concatenated little-endian uint16 rasters was `50a990f4039787c15400224e8b7959d23cb0ab3680a4aa91e45bcdca5f7d4354`. This checks the recorded values independently of any comparison to a Resolve render.

## What the controls do

1. **Codes and expansion.** [SMPTE RDD 54:2022](https://pub.smpte.org/pub/rdd54/rdd54-2022.pdf) describes the MXF, CFA and approximation of linear response in §6.2.3. We found contiguous little-endian LSB-first codes in the packed public frame. Reading §6.2.1.3 literally as MSB-first in little-endian 32-bit words produced poor agreement. Across complete 32 × 32 blocks, expanded green correlated with [ARRI’s scene-linear AWG4 reference](https://www.arri.com/en/learn/camera-systems/camera-sample-footage-reference-image) at 0.999625 versus 0.397717. `--order rdd54` exposes that alternate reading. Samples above an explicit header maximum stop extraction. `--cfa` can override a recognized layout for diagnostics. Use the codes and linear exports to stop before further processing.
2. **Black and photosite calibration.** The [RDD 54 review draft](https://github.com/SMPTE/rdd54/blob/main/20261120-cd.zip) describes black and maximum metadata in AL codes. The reader expands the black code before subtraction. Edit four offsets and four gains in R, Gr, Gb, B order. An absent black value gets a visible 256-count assumption. Supply `--dark residual.npy` and `--flat multiplier.npy` for optional per-site correction. Use finite full-mosaic arrays in stored orientation. Compute residual dark after subtracting the chosen black in linear counts. Compute positive flat multipliers as each filter’s target flat mean divided by its corrected flat measurement. The result is (linear − black − residual) × flat multiplier × filter gain. The calibration bypass skips both maps and gains. Preserve the same map files for recipe replay.
3. **White balance and exposure.** [RDD 55](https://pub.smpte.org/latest/rdd55/rdd55-2022.pdf) provides capture metadata. The ARRI-style preset trims the card gains with a three-wavelength Planckian ratio at 610, 540 and 460 nm relative to 4920 K. The green gain changes by a factor of 10^(−0.035 × (tint + 1)). Treat this as a user-adjustable approximation. EI and stops give a common multiplier of (EI / 800) × 2^stops. Bypass white balance, normalization and exposure to work directly in reconstructed counts.
4. **Spectral approximation and colour matrix.** The optional filter experiment interpolates three surrogate bands at 460, 540 and 610 nm, holding their endpoints to 380 and 780 nm. Each editable Gaussian row is normalized to preserve neutral records. The matrix that follows can be edited separately or bypassed. Sensor-weighted responses cannot uniquely recover spectra or absolute radiant energy. [ARRI Textures](https://www.arri.com/en/learn/image-science/arri-textures) can affect the recording before storage.
5. **Picture formation.** Compare Record Mix zero with 0.14 and vary Flight. The Spatial highlights control varies the mix locally. It compares log RMS of positive channels against the reflected-edge box mean, applies a smooth gate above the chosen stop threshold and bounds the resulting mix between 0 and 0.5. Radius uses sensor pixels. Spatial amount zero restores the pointwise model. Inspect the mix map, integrated records and toe in sequence. The finish bounds the picture, with a zero floor if toe protection was bypassed. A useful test from [Sobotka’s discussion](https://github.com/sobotka/AgX-S2O3/discussions/2) is whether a moving highlight stays attached to the same curved surface through exposure changes. Check for halos and temporal pumping on neighbouring frames.

## Export and verify

Export one stage or every stage in the selected path. The UI writes a new timestamped folder under `~/Pictures/Pictureformer`. Use `--folder` to redirect it. CLI destinations must be new folders with existing parents. The default CLI export writes the selected output only.

```sh
uv run --script arriraw/develop.py source.mxf --export frame-0 --stage all
uv run --script arriraw/develop.py source.mxf --recipe frame-0/recipe.json --export replay
uv run --script arriraw/develop.py source.mxf --export mosaic --stage calibration
uv run --script arriraw/develop.py source.mxf --mode dye --export negative --stage transmission
```

Earlier recipes replay without added grain or retained silver. The original three-mode developer also defaults to no light redistribution. For the public frame, exporting all stages produced 15 float32 EXRs on the standard Pictureformer path (about 1.3 GB) or 21 on the default dye path (about 2.1 GiB). Each export includes a JSON recipe. Single-channel mosaics and the mix map use Y as a data channel. `planes.exr` groups `sensor.R`, `sensor.Gr`, `sensor.Gb` and `sensor.B` at half width and height. Read them as raw data. The signed linear stages retain negative excursions and highlight values. The last picture is display encoded. An imported comparison is excluded from batch export. Select its stage explicitly to save it. A held wipe is a viewer feature and never burns into an export.

ARRIRAW support covers single stored frames of 13-bit ALEXA 35 MXF and the [tested 12-bit layouts](#open-older-arriraw). The developer does not implement ARRICORE, timecode conform, automatic crop, orientation correction, proprietary defect maps or enhanced sensitivity reconstruction. Sequence rendering and calibrated display matching remain untested.

Run the decoder checks from the repository root with `uv run --python 3.13 --with numpy --with scipy --with OpenEXR --with Pillow --with opencolorio==2.5.2 --with rawpy==0.28.0 python -m unittest discover -s arriraw -t .`. For browser checks install the same Python dependencies and Playwright for Node with Chromium. Run `node --test-concurrency=2 arriraw/test_ui.cjs` and `node --test-concurrency=2 arriraw/test_inputs_ui.cjs`. Both use synthetic data. See [licences and credits](../NOTICES.md) for the developer, film model and sample assets. The project is independent and has no camera manufacturer endorsement.

This product includes DNG technology under license by Adobe.
