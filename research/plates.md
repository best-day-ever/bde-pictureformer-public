# Open EXR studies

[Open the viewer](https://best-day-ever.github.io/bde-pictureformer-public/#light) or select a file below. Each download is the exact image used by the viewer. Start in Direct, exposure 0, Base, Record Mix 0.14 and Flight 0.35. Turn Local mix off to match a host node. The thumbnail strip is a fixed preview, separate from the source.

| Study | Scene RGB file | Suggested test |
|---|---|---|
| [Lamplight](https://best-day-ever.github.io/bde-pictureformer-public/#light) | [2048 × 1080](../docs/plates/light.exr) | Lift exposure two stops. Compare the sheen on the actors’ cheeks against the lamp and the edge of the green screen. |
| [On set](https://best-day-ever.github.io/bde-pictureformer-public/#stage) | [2048 × 1080](../docs/plates/stage.exr) | Read the pink spill and the lamp through the glasses. Inspect negative records before changing the mix. |
| [Salvage](https://best-day-ever.github.io/bde-pictureformer-public/#machine) | [1920 × 800](../docs/plates/machine.exr) | Follow the metal in front of the haze. Does local mixing create a rim? |
| [Junk Shop](https://best-day-ever.github.io/bde-pictureformer-public/#shop) | [2160 × 1080](../docs/plates/shop.exr) | Check glossy painted parts, coloured signs and small point reflections at 1:1. |
| [Shanghai](https://best-day-ever.github.io/bde-pictureformer-public/#shanghai) | [2304 × 1296](../docs/plates/shanghai.exr) | Lower exposure three stops. Look at individual neon strokes and their reflections. Very bright light sources may remain white. |

## Credits, permissions and changes

**Tears of Steel** © Blender Foundation, 2012. [Project](https://mango.blender.org/) / [distribution notice](https://media.xiph.org/tearsofsteel/README.txt) / [Creative Commons Attribution 3.0](https://creativecommons.org/licenses/by/3.0/). The [production notes](https://mango.blender.org/production/4-tb-original-4k-footage-available-as-cc-by/) describe the Sony F65 source and the conversion to scene-linear Rec.709. The two camera examples are processed production plates. They retain signed RGB, lens effects and the green backing. They cannot establish the result of a pre-matrix sensor experiment. The performers retain their likeness and privacy rights. This use is a technical demonstration.

- Lamplight comes from [04_4i_00141.exr](https://media.xiph.org/tearsofsteel/tearsofsteel-footage-exr/04_4i/linear/04_4i_00141.exr). On set comes from [04_5f_01822.exr](https://media.xiph.org/tearsofsteel/tearsofsteel-footage-exr/04_5f/linear/04_5f_01822.exr). The linked originals are 4096 × 2160. OpenImageIO reduced both to half width and height in linear RGB with a box filter.
- Salvage is [08_4c_000347.exr](https://media.xiph.org/tearsofsteel/tearsofsteel-frames-exr/08_4c/08_4c_000347.exr), a finished VFX frame. Its RGB samples retain the distributed resolution. The viewer assumes the production's linear Rec.709 convention for this composite. It is a different shot from either camera plate.

**[The Junk Shop](https://download.blender.org/archive/gallery/blender-splash-screens/blender-2-81/)** by Alex Treviño, original concept by Anaïs Maamar. The linked Blender 2.81 gallery entry identifies the licence as `cc-by`. It does not specify a version. See the [Creative Commons attribution terms](https://creativecommons.org/share-your-work/cclicenses/). We rendered frame 1 of the Extended scene in Blender 5.2.1 Cycles, linear Rec.709, with 64 samples maximum, adaptive threshold 0.012, Open Image Denoise, no compositor and no sequencer. The EXR contains linear render values. The playground supplies the display rendering.

**[Shanghai Bund](https://polyhaven.com/a/shanghai_bund)** by Greg Zaal, Poly Haven, [CC0](https://polyhaven.com/license). From the [16K EXR](https://dl.polyhaven.org/file/ph-assets/HDRIs/exr/16k%2B/shanghai_bund_16k.exr) we took a 3136 × 1764 equirectangular crop starting at (8270, 2912), with a box reduction to 2304 × 1296. Its primaries are unconfirmed. We disable basis conversion. To compare in the host use the unmodified linear RGB path, Sensor Linear with Direct. This file is a merged HDR panorama, not a sensor plate.

These five EXRs are uncompressed scanline RGB, 16-bit floating point. The viewer reads them without a display transform, gamut mapping, black clamp or per-image exposure correction. The 1:1 setting maps an image pixel to one CSS pixel. Physical screen pixels depend on display scaling. The viewer reads only these five verified assets. The [manifest](../exports/manifest.json) records their SHA-256 digests.

## Reproduce the input checks

Run `node tests/plates.cjs` with Playwright and Chromium. It compares all decoded RGB samples against hashes from the OpenEXR 3.5.5 reader in interleaved little-endian float32. It also checks the probe, 1:1 linked scrolling, returning to a synthetic subject, an interrupted load and an incomplete file. To verify the deployed assets, pass the playground URL as the first argument.

The downloadable 4K sources and the HDR panorama are larger than the study files. The following SHA-256 digests identify the exact upstream inputs used here.

| Source | SHA-256 |
|---|---|
| 04_4i_00141.exr | `39a5f2793a65bc2f4a06dd7f9dfa80fb62a5493d4f0c73073fd016298e8d1787` |
| 04_5f_01822.exr | `a0e6762ea401476f54658d0b819f4ec8fd9d759c42b2fc89cb4ac5d2ce6f6bf6` |
| 08_4c_000347.exr | `cbaf447cb5c22de42e97eecab24cdc88d3213c025b3f2f7f1165763629527f9b` |
| The Junk Shop .blend | `33191670ef370dcaa5fa2483c7d75abc9b8ce106ecea33cd155dbfc95ff649d2` |
| Shanghai Bund 16K | `fa5391e0a1bd1723cb54128e3ca09e142e9407bb2f00ed3a751a5ffbbe3a6901` |

## Image studies in Why

[The illustrated article](https://best-day-ever.github.io/bde-pictureformer-public/why.html#skyline) renders five crops from the EXRs above. [Crop coordinates](../src/studies.py) use zero-based (x, y) from the top left. The build copies the original half-float samples into compact, interleaved little-endian RGB files. Each loads near the viewport and is checked against its SHA-256 digest before use. The article needs neither whole EXRs nor vendor tables. The `--inline` build embeds the samples for offline use. For a standard download opened directly from disk, choose the named file in `docs/studies/` when prompted.

- Shanghai Bund and Lamplight share the Mix Off and default Pictureformer views. The Salvage crop compares the same embedded ACES 2.0 SDR reference as the full viewer with Pictureformer. Full-frame links carry the selected exposure.
- The eyepiece comparison clamps negative source values on one side before the mix. Its mask marks any negative input component. Both readouts sample the same pixel (936, 344) in Lamplight and show the final browser sRGB bytes.
- The Junk Shop experiment retains one linear component per site in an RGGB pattern. The two-pixel border supplies all taps of the [Malvar, He and Cutler filters](https://web.stanford.edu/class/ee367/reading/Demosaicing_ICASSP04.pdf#page=3). Both reconstructions preserve measured samples and keep signed results. The original shows the full RGB render through the same display transform. This tests reconstruction on a known input. The [ARRIRAW developer](../arriraw/README.md) handles physical camera measurements separately.

With Node and Playwright installed, run `node --test-concurrency=2 tests/bayer.cjs` for the filter tests and `node --test-concurrency=2 tests/studies.cjs` for the image comparisons. The browser test also accepts a hosted or inline article URL.
