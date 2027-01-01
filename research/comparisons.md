# Comparing display transforms

Open [Pictureformer and ACES 2.0 on Neon](https://best-day-ever.github.io/bde-pictureformer-public/?wipe=pf-aces#neon). Drag the line across a tube and its halo. Raise Exposure together, then try the same pair on the RGB wedge. Check whether a highlight stays distinct from a neighbouring surface, where each channel stops changing and how the hue travels toward white.

Choose A from the menu and B from the buttons. **A** and **B** show either frame alone. **W** opens the wipe, **X** swaps the two transforms and **Compare** places them side by side. With the divider focused, use Left and Right for 1% steps, Shift for 10%, Home and End for the extremes. Double-click to centre it. With an image focused, the arrows move the pixel probe instead. At 1:1, scrolling either side pans both.

On the hosted playground the wipe URL records the pair, exposure and selected Bayer crop. Formation controls, synthetic subjects, zoom and divider position are local to the session. Wait for the refining indicator to disappear before comparing individual pixels.

## What the two sides receive

Both sides start with the same signed linear samples and the same gain of 2 raised to Exposure. Each side runs its own transform once. Origin defines the source primaries. The external references use a direct D65 matrix from those primaries to their expected linear input. For the Bayer crops, Sensor RGB and uncharacterised local inputs, the viewer explicitly marks a linear Rec.709 assumption for the external views. This is a visual experiment. Those sources carry no measured camera characterisation.

**Pictureformer** still defaults to Direct. **Pictureformer (Mix Off)** runs the same model with zero Record Mix, Flight and Local mix. Look, Form in and Inspect belong to these two paths. The comparison transforms ignore those controls. Their inputs never pass through Pictureformer. AP1 and AP0 operations inside the ACES reference stay inside that comparison. The host nodes and four exported LUTs retain the Direct model.

The standard viewer includes ACES and spektrafilm. The remaining rows document measurements made with separately sourced tables. You can repeat them with your own licensed copies.

| Reference | Processing and source |
|---|---|
| [ACES 2.0](https://docs.acescentral.com/system-components/output-transforms/) | Linear Rec.709 into the [OpenColorIO 2.5.2](https://github.com/AcademySoftwareFoundation/OpenColorIO/tree/v2.5.2) studio config's ACES 2.0 SDR 100 nits Rec.709 view. The browser port uses the generated shader's input limits, JMh model, tone scale, chroma and gamut compression, and Rec.1886 display encoding. The [source](../src/aces.js) carries the OpenColorIO license. |
| [ARRI REVEAL](https://www.arri.com/en/learn/camera-systems/image-science/log-c) | AWG4 → LogC4 → Rec.709 D65 gamma 2.4 v1, 65³. The pinned Truelight table agrees with the LogC4 v1.1 package's original cube within 0.00000053 per entry. This tests ARRI's display LUT, without REVEAL RAW processing. |
| [ARRI K1S1](https://github.com/chrisbrejon/ARRI-K1S1-OCIO-Config/blob/main/config.ocio) | AWG3 → LogC3 EI800 → Classic 709, 33³. The pinned cube is byte-identical to the Classic cube in [ARRI's LogC3 v1.2.1 download](https://www.arri.com/en/learn/camera-systems/image-science/log-c). The separate v1 Rec.709 LUT produces a different result. |
| [AgX](https://github.com/blender/blender/blob/v5.2.1/release/datafiles/colormanagement/config.ocio) | Blender 5.2.1 AgX Base, Rec.1886. FilmLight E-Gamut → log₂ allocation from −12.47393 to +12.5260688117 → 57³ base table, with no additional look. |
| [T-CAM v3](https://github.com/RolandVyens/AIO-OCIO/tree/792d6a55432531c6946a9d6aea5afdeb7f8bf040/TCAMv3) | AIO-OCIO's Rec.1886 port of the [FilmLight](https://www.filmlight.ltd.uk/support/customer-login/colourspaces/colourspaces.php) transform. E-Gamut 2 → inverse of the 1,024-entry T-Log decoding table → 64³ display table → 2.2 to 2.4 power conversion. Native Baselight parity is unverified. |
| [spektrafilm](https://github.com/andreavolpato/spektrafilm) | Kodak VISION3 500T → Kodak 2383. The 65³ LUT accepts AWG4 LogC4 and delivers Rec.709 BT.1886. [Settings and limitations](#a-negative-and-a-print) appear below. |

The browser uses tetrahedral interpolation for each 3D LUT and clamps coordinates at the LUT faces. Probes report unexposed input values separately from the two 8-bit sRGB previews. The views convert the Rec.709 gamma 2.4 results to sRGB for the browser. The neutral surround changes the context without changing any samples. Differences in middle grey and peak behaviour are intentionally visible. There is no per-view exposure matching.

## A negative and a print

[Wipe Pictureformer against spektrafilm on Neon](https://best-day-ever.github.io/bde-pictureformer-public/?wipe=pf-spektrafilm#neon). Look at the white core of the tube and the blue light beside it. Try a neutral patch too. The renderings put middle grey in different places.

The browser uses [one combined 65³ LUT](../docs/spektrafilm/500T-2383_LogC4_Rec709.cube) derived from [spektrafilm by Andrea Volpato](https://github.com/andreavolpato/spektrafilm), licensed [CC BY-SA 4.0](../docs/spektrafilm/SPEKTRAFILM_LICENSE.txt). Best Day Ever [generated the table and added attribution](../docs/spektrafilm/CHANGELOG.txt). This comparison asset is separate from the four Pictureformer contrast LUTs. Use full-range AWG4 LogC4 as its input, then view the result directly on a Rec.709 gamma 2.4 display. Applying another display transform would render it twice.

The [500T negative profile](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/data/profiles/kodak_vision3_500t.json) names [2383](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/data/profiles/kodak_2383.json) as its target print. The [RGB to film exposure step](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/utils/spectral_upsampling.py#L336-L411) estimates layer responses using a library of spectra. Developing the negative changes its spectral transmission. The light that passes through it exposes the print, which is developed and scanned in turn. [LUT mode](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/runtime/params_builder.py#L99-L144) disables spatial, random and image-dependent operations such as halation, grain and auto exposure. This comparison covers a particular simulation, with no claim of matching a physical print or an OFX implementation.

[Troy Sobotka’s prediction](https://mastodon.art/@troy_s/117298558191090364) concerns how the model gets its input. RGB converted to AWG4 already assumes colourimetry. Decoding the log curve cannot reveal the scene spectrum. Our [ARRIRAW Dye print experiment](../arriraw/README.md#test-the-spektrafilm-conjecture) can compare native records, a fitted matrix and the matrix round trip using synthetic dyes. A direct test with Volpato’s profiles would require a separately defined sensor-to-layer exposure model. Feeding camera-native numbers into a LogC4 LUT would mislabel them.

### Reproduce this reference

With [spektrafilm 0.3.4](https://github.com/andreavolpato/spektrafilm/tree/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc) installed separately, run its [LUT Creator](https://github.com/andreavolpato/spektrafilm/tree/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm_lut_creator) with this specification. The project build reads the checked-in table and needs no spektrafilm installation.

```python
from pathlib import Path
from spektrafilm_lut_creator.builders import BundleBuilder
from spektrafilm_lut_creator.bundles import BundleSpec
from spektrafilm_lut_creator.formats.cube import CubeFormat

spec = BundleSpec(
    film_profile="kodak_vision3_500t", print_profiles=("kodak_2383",),
    input_color_space="ARRI LogC4", output_color_space="Rec.709",
    topology="1lut", resolution=65, stops_above_midgray=None,
)
bundle = BundleBuilder(spec).build()
target = Path("docs/spektrafilm/500T-2383_LogC4_Rec709.cube")
credit = [line[2:] for line in target.read_text().splitlines() if line.startswith("# ")]
CubeFormat().write(bundle.luts[0][1], Path("comparison.cube"), header_lines=credit)
```

Unity exposure gain and the stock LUT Creator settings were used, including xy input and CAM16-UCS output gamut compression. Compare numeric entries if the installed package names the table differently.

### What the cube approximates

We compared tetrahedral OCIO interpolation against the same spektrafilm pipeline in LUT mode, before browser encoding. A fixed sample of 4,096 LogC4 grid points agreed within 0.00000003 per channel. Interpolation between points is a separate source of error.

The following historical interpolation check used the five processed RGB files in [the earlier release](https://github.com/best-day-ever/bde-pictureformer-public/tree/745c3d9892914158192f303af7631bf9b7011da3/docs/plates). It does not measure the new Bayer samples. For each EXR, sample every 16th row and column from the top left at 0 and +2 EV. Convert linear Rec.709 to AWG4, encode LogC4 and clamp to the unit cube on both paths. For the direct evaluation decode those coordinates, run from `rgb_in` to `rgb_out` and encode Rec.709 BT.1886. The table shows absolute differences in gamma-encoded channels on a 0–1 scale. For Shanghai we used the viewer’s Rec.709 assumption.

| Plate | Samples per exposure | 99th percentile at 0 EV | 99th percentile at +2 EV | Largest at either exposure |
|---|---:|---:|---:|---:|
| Lamplight | 8,704 | 0.00340 | 0.00377 | 0.02452 |
| On set | 8,704 | 0.00403 | 0.00310 | 0.04677 |
| Salvage | 6,000 | 0.00366 | 0.00319 | 0.00564 |
| Junk Shop | 9,180 | 0.00304 | 0.00320 | 0.00706 |
| Shanghai | 11,664 | 0.00319 | 0.00237 | 0.00710 |

Treat small local differences with care. On set at +2 EV contains the largest discrepancy we sampled. These numbers measure the cost of representing this model with a cube. The OCIO check below instead measures whether the browser evaluates that cube correctly.

## Files and offline use

The [reference manifest](../src/references.py) pins each table by filename and SHA-256. The viewer loads the spektrafilm table from this project, verifies the contents and offers Retry if loading fails. It never requests comparison tables from external hosts.

Use `python3 build.py --inline --out ../study` to embed the Bayer crops and spektrafilm table. For a private offline copy of every reference, place the five external files listed in the manifest in one local folder with the original filenames. With permission to use those tables, run `python3 build.py --inline --reference-dir /path/to/tables --out ../private-study`. Open the resulting `docs/index.html`. Keep that version local.

## Reproducing the checks

Run `node tests/references.cjs` with Playwright and Chromium available. This checks the available views, absence of external downloads, OCIO sample values, the probe, exposure linkage, swaps, draggable and keyboard wipe, panning and mobile layout. Run `node tests/spektrafilm.cjs` to check the film reference, corrupted data retry and downloaded cube on a local server. Pass a private build's index file URL to either script to exercise the offline path.

For the numeric comparison use OpenColorIO 2.5.2, NumPy and Node. Place the five tables and these files together in the same folder.

- [AIO-OCIO config](https://raw.githubusercontent.com/RolandVyens/AIO-OCIO/792d6a55432531c6946a9d6aea5afdeb7f8bf040/config_COMP_Lin709.ocio) saved as `all.ocio`, [xyz_E_to_D65.spimtx](https://raw.githubusercontent.com/RolandVyens/AIO-OCIO/792d6a55432531c6946a9d6aea5afdeb7f8bf040/luts/xyz_E_to_D65.spimtx) and [the E-Gamut 2 matrix](https://raw.githubusercontent.com/RolandVyens/AIO-OCIO/792d6a55432531c6946a9d6aea5afdeb7f8bf040/TCAMv3/FilmLight_TLog_EGamut2_2_FilmLight_Linear_EGamut2.spimtx).
- The original ARRI package files `ARRI_LogC3-to-Gamma24_Rec709_D65-Classic_33.cube` and `ARRI_LogC4-to-Gamma24_Rec709-D65_v1_65.cube`.

Run `python3 tests/check_references.py /path/to/tables /path/to/blender/colormanagement/config.ocio`. Use Blender 5.2.1's intact colour management folder. To regenerate the ACES lookup data separately run `python3 src/extract_aces.py`.

Each comparison used 18,119 linear Rec.709 triplets including signed coordinates, saturated colours and highlights. ARRI checks use the D65 conversions and LogC encoders in AIO-OCIO with the original vendor cubes. An ACES interchange route into AWG can produce different results, especially around a channel crossing zero. Peak absolute channel differences before browser conversion were below 0.000008 for ACES, 0.000010 for REVEAL, 0.000097 for K1S1, 0.000015 for AgX, 0.000009 for T-CAM and 0.000011 for spektrafilm. These measurements apply to the sampled set and the stated processors.
