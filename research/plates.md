# Camera RAW samples

[Open Neon](https://best-day-ever.github.io/bde-pictureformer-public/?wipe=base-pf&ev=2#neon) and move the probe across a tube. **RAW counts** shows the four unsigned values on the Bayer tile in row order. **Camera RGB** shows the signed values after black subtraction and a shared scale, before exposure or picture formation. **Mix Off** applies the display curves to each channel independently. The normal Pictureformer view also mixes records.

## Credits, permissions and changes

Each photographer posted one original camera file on PIXLS.US under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The Bayer crops, article excerpts, thumbnails and photographic adaptations retain that licence. Keep the photographer, original link, licence and description of changes with copies. Follow each credit to get the complete camera file.

| Playground | Photographer and original | Bayer crop | Sites at or above white |
|---|---|---|---:|
| [Neon](https://best-day-ever.github.io/bde-pictureformer-public/#neon) | [Sascha Eden · DSC08176.ARW](https://discuss.pixls.us/t/neon-staircase-toilet-sign/33920) | [3072 × 2560 · GBRG](../docs/plates/neon.raw) | 30,801 |
| [Seoul](https://best-day-ever.github.io/bde-pictureformer-public/#seoul) | [lucas facó · 2025_0730_1331_3.arw](https://discuss.pixls.us/t/an-alley-at-seoul/53031) | [3456 × 3456 · GBRG](../docs/plates/seoul.raw) | 138,966 |
| [Leaves](https://best-day-ever.github.io/bde-pictureformer-public/#leaves) | [Daniel “koolfy” Faucon · 20200515_0052.NEF](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226) | [3456 × 2592 · RGGB](../docs/plates/leaves.raw) | 1,666 |
| [Plumage](https://best-day-ever.github.io/bde-pictureformer-public/#plumage) | [Raghu (rmishra) · IMG_5406.CR3](https://discuss.pixls.us/t/dealing-with-blue-background/56054) | [4096 × 3072 · RGGB](../docs/plates/plumage.raw) | 19 |

## What is in a download?

The `.raw` files are headerless crops of LibRaw’s unpacked visible Bayer array, one little-endian unsigned 16-bit integer per site in row order. We rotated the two Sony arrays 90° counterclockwise and cropped all four on whole-tile boundaries. Each number is the decoder’s original count. There is no black subtraction, resampling, demosaic, white balance, 3×3 colour fit, highlight repair or display curve in the file. The camera and codec can still introduce clipping, noise and compression artifacts.

[Source metadata](../docs/plates/sources.json) gives the crop rectangle (left, top, width, height in upright photosites), rotation, CFA order, per-site black and white levels, common scale, credits and SHA-256 digests of the original file and crop. Black and white arrays follow the four letters in the CFA, including both green positions. A flag marks a site at or above the lower of the decoder limit and valid camera white. The viewer keeps the count.

## From the four sites to the picture

[The browser](../src/camera.js) reads one non-overlapping 2 × 2 tile per preview pixel. It subtracts the matching black levels, averages the two greens and divides R, G and B by the same number (decoder white minus red black). Gains stay at unity. A cast is expected. The crop has twice the width and height of the RGB preview. The thumbnails show the Base look at +2 EV and never supply the main view.

At Neon pixel (673, 417), the upright GBRG counts are 1772, 256, 4848 and 4464. Black is 512 and the scale is 15871. Blue is (256 − 512) / 15871, about −0.01613. [Compare the signed result with clipping](https://best-day-ever.github.io/bde-pictureformer-public/why.html#tube) at +2 EV. The displayed blue code falls from 32 to 7 when we preserve that negative value through the mix.

Pictureformer locks these samples to Direct. Mix Off still produces a display picture. External views such as ACES and spektrafilm assume linear Rec.709 for comparison only. That assumption cannot provide a camera characterisation. A local EXR import starts with whatever RGB its producer stored.

## Reproduce the input checks

Save the originals as `33920.ARW`, `53031.arw`, `18226.NEF` and `56054.CR3` respectively. The [extractor](../arriraw/native_plates.py) verifies their digests before unpacking. Run from the repository root with a new output directory.

```sh
uv run --script arriraw/native_plates.py /path/to/originals /path/to/new-crops
diff -r docs/plates /path/to/new-crops
```

With Playwright and Chromium installed, run `node --test-concurrency=2 tests/plates.cjs`. Its reference digests cover every float32 RGB value calculated independently from the original photosites. It also checks the four-count probe, signed values, Direct, one-to-one zoom, cancellation and offline selection.

## Image studies in Why

[The article](https://best-day-ever.github.io/bde-pictureformer-public/why.html#market) loads five smaller crops of the same mosaics. [Coordinates](../src/studies.py) are in preview pixels except for the leaf detail, which uses photosites and includes a two-site border. All crops retain the original counts. For the leaf detail the browser reconstructs missing values using bilinear and [Malvar, He and Cutler](https://web.stanford.edu/class/ee367/reading/Demosaicing_ICASSP04.pdf#page=3) filters. The grey option displays each measured site alone. No complete RGB ground truth is available.

Run `node --test-concurrency=2 tests/studies.cjs` to compare every crop row against the larger mosaic and exercise the interactive views. Run `node --test-concurrency=2 tests/bayer.cjs` for the filter tests.
