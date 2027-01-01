# When the blue tube meets its glow

Follow the blue tube into the bend. Does it still stand out from the light on the tiles? At the original exposure the direct sensor path gives the higher relative contrast. Four stops up, the fitted path does. The direct path keeps a larger absolute difference in luminance at both exposures. This answers a narrow version of [Troy Sobotka’s prediction about spektrafilm](https://mastodon.art/@troy_s/117298558191090364). Whether one picture conveys depth better remains a question for viewers.

| Exposure | Native → 500T → 2383 | Fit + spectral → 500T → 2383 |
| --- | --- | --- |
| 0 EV | ![Native, blue neon tube on the right at 0 EV](33920_0_native.webp) | ![Fit and spectral mapping, blue neon tube at 0 EV](33920_0_fit.webp) |
| +4 EV | ![Native, blue and orange tubes with broad light on the tiles at plus four](33920_4_native.webp) | ![Fit and spectral mapping, blue tube distinct from its glow at plus four](33920_4_fit.webp) |

[Photograph by Sascha Eden](https://discuss.pixls.us/t/neon-staircase-toilet-sign/33920). Cropped, binned and developed for this comparison. Images licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

## A case where the spectral step helps

Look at the blue leaf just right of centre. In the middle picture the shading changes direction between the two sample patches. The third picture uses the same camera matrix with spektrafilm’s own RGB-to-layer model. The ordering returns.

| Native | Fit only | Fit + spectral |
| --- | --- | --- |
| ![Blue-lit leaves through direct layer gains](18226_2_native.webp) | ![Blue-lit leaves through fitted RGB and direct layer gains](18226_2_matrix.webp) | ![Blue-lit leaves with the full spectral step](18226_2_fit.webp) |

[Photograph by Daniel “koolfy” Faucon](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226). Cropped, binned and developed at +2 EV. Images licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

## What the probes say

These are signed contrasts. A positive value means patch 1 is brighter. A value near zero means little separation relative to the sum of the two patch luminances. This ratio alone cannot tell us how easily someone can see the edge. A change of sign means the ordering reversed. We chose the regions after inspecting the photographs. They illustrate mechanisms and do not estimate how often a failure occurs.

| Probe pair | EV | Native | Fit only | Fit + spectral |
| --- | ---: | ---: | ---: | ---: |
| Neon edge and halo | 0 | +0.864 | +0.563 | +0.544 |
| Neon edge and halo | +4 | +0.350 | +0.545 | +0.526 |
| Upper and lower leaf | +2 | −0.181 | +0.060 | −0.271 |
| Red shirt across a blue light boundary | 0 | +0.135 | +0.109 | +0.173 |
| Red shirt across a blue light boundary | +4 | +0.114 | −0.006 | −0.042 |
| Bird’s breast against a blue background | 0 | −0.431 | −0.431 | −0.430 |

- **Split neon** shows that the choice of metric matters. At +4 EV the two patch means on Native are 0.5915 and 0.2847. On Fit + spectral they are 0.1827 and 0.0567. The fitted halo is much darker, which raises its relative contrast even though the absolute difference is about 0.126 against Native’s 0.307. We deliberately avoid the clipped centre of the tube. Sony reports white at 15,360 counts, below the decoder maximum of 16,383. The edge patch and its one-pixel margin peak at 14,004.
- **Stage spill** supports one practical reason to try direct records. The upper patch stays brighter on Native. On Fit + spectral it becomes darker at +4 EV. Neither patch contains a negative fitted channel. A negative-channel mask alone would miss this case.
- **Blue leaves** show why the sign mask needs interpretation. At +2 EV, 75% of the samples in patch 1 and every sample in patch 2 have at least one negative fitted channel. Feeding those coordinates straight to the positive layer gains reverses the order. The full spectral step keeps it.
- **Winter plumage** is a useful near-tie. At 0 EV the contrast difference between Native and Fit + spectral is below 0.001.

For each patch we moved the rectangle by −1, 0 or +1 preview pixel on each axis, independently. Across all 81 combinations the relative neon contrast crossover and the +4 EV stage reversal on Fit + spectral survive. The +4 EV stage ranges are +0.099 to +0.127 on Native and −0.073 to −0.019 on Fit + spectral. Fit only ranges from −0.034 to +0.015, so its small reversal at the central position is uncertain. This checks placement sensitivity within a scene.

## Two more predictions from Mastodon

### Can a sign appear to come through fog?

[Petrikas described a road sign that seems to emerge from fog as saturation rises](https://mastodon.online/@petrikas/117603927813548070). [Sobotka boosted that post](https://mastodon.art/api/v1/statuses/117605506634125171) and [separately described a blue object behind a veil](https://mastodon.art/@troy_s/117707325281106234). Our test uses a Seoul night photograph with a **simulated** veil. It tests a related mechanism. We do not have Petrikas’s source scene or his saturation operator.

Start with the Native print decoded to linear display RGB and bounded to 0–1. Increase saturation around relative luminance Y with `S = Y + 3 × (RGB − Y)`. Add a constant neutral 0.12 to 45% of that signal. A surface behind this veil cannot contribute less than the veil itself in any channel if all its contributions are nonnegative.

- Floor the object first with `0.12 + 0.45 × max(S, 0)`. The veil holds everywhere.
- Floor the combined image with `max(0.12 + 0.45 × S, 0)`. At 0 EV, **64.8%** of pixels in this crop have at least one channel more than 0.000001 below the veil. This includes dark surroundings as well as signs.

Both variants share a display ceiling of 1. Without the nonlinear floor, this saturation operation commutes with the neutral veil. The value crossing is measurable. Whether a sign seems to jump forward is a separate judgment.

### Does the matrix break a blue gradient?

[Sobotka suggested testing blue attenuation from BT.2020 to BT.709](https://mastodon.art/@troy_s/117452277875560339) and [discussed continuity across zero](https://mastodon.art/@troy_s/117452277891225988). In our linear test the matrix alone preserves smoothness. Multiplying a smooth vector function by a constant matrix preserves its derivatives. A hard zero floor adds a corner when the slope through zero is nonzero.

The chart uses 1,025 positions from 0 to 1. A pure attenuated blue alone stays on the same side of zero. We add a neutral pedestal of 0.025 to all three channels so the signed red output can cross zero. The blue increment is `0.8 × 2^EV × exp(−5x)`. At 0 EV the matrix gives 174 negative red samples. Flooring them creates 173 flat intervals. At −2 EV the curves agree everywhere. This experiment isolates linear RGB and flooring. It does not evaluate logarithmic or perceptual coordinates.

## Reproduce the six comparisons

Get the original camera files from the photographers’ posts. Save each one under the local name below in a fresh folder. The generator verifies each SHA-256 digest before decoding. It makes no requests for imagery and does not send files anywhere.

| Local name | Original and credit |
| --- | --- |
| `33920.ARW` | [DSC08176.ARW · Sascha Eden](https://discuss.pixls.us/t/neon-staircase-toilet-sign/33920) |
| `18226.NEF` | [20200515_0052.NEF · Daniel “koolfy” Faucon](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226) |
| `36063.RW2` | [2023-03-10_19-12-33_P1080015.RW2 · István Kovács](https://discuss.pixls.us/t/foul-blue-led-lights/36063) |
| `56054.CR3` | [IMG_5406.CR3 · Raghu (rmishra)](https://discuss.pixls.us/t/dealing-with-blue-background/56054) |
| `53031.arw` | [2025_0730_1331_3.arw · lucas facó](https://discuss.pixls.us/t/an-alley-at-seoul/53031) |

All five photographers released their files under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The photographic adaptations use the same licence. Each image was rotated as needed, binned, white-balanced, cropped and developed. The Seoul variants also have a simulated veil and saturation treatment. Andrea Volpato’s [spektrafilm profiles](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/SPEKTRAFILM_LICENSE.txt) carry CC BY-SA 4.0. Keep the credits and licence with any images you share.

Run from the repository root with [uv](https://docs.astral.sh/uv/). The output folder must be new.

```sh
uv run --script arriraw/light_study.py /path/to/photographs /path/to/results
```

Open **Neon studies.html**. It works offline and contains all the previews. Each trial randomizes the labels and holds them across exposure changes. Drag to wipe, use A or B to view one route, W to wipe, X to swap and D to enlarge the detail. Select **Probes** for measurements, then vote or reveal. Votes stay in the tab. The adjacent **measurements.json** records the source digests, matrices, crops, probes, mean luminances, clipping thresholds, signed contrasts and sensitivity ranges.

### What changes between pictures

These are still-camera RAWs. They test the [ARRIRAW developer’s film paths](../../arriraw/README.md#run-the-spektrafilm-layer-comparison) on other sensors. The [study script](../../arriraw/light_study.py) subtracts each channel’s black level, divides by the decoder maximum minus the channel black level, averages same-colour photosites over each 4 × 4 Bayer block and applies as-shot white balance relative to green. For clipping checks we use the lower of the decoder limit and each available camera channel white level. Neither a probe nor its one-pixel margin can include a photosite at or above that threshold. Other areas can clip. EV multiplies this shared array digitally. The photographs are single captures.

The approximate camera fit follows [LibRaw’s matrix normalization](https://github.com/LibRaw/LibRaw/blob/0.22.0/src/utils/utils_dcraw.cpp) with linear AWG4 primaries. Multiply the camera’s XYZ-to-sensor matrix by AWG4-to-XYZ, normalize each row to sum to one, then invert. As-shot gains and a single matrix can misrepresent narrow-band LEDs. Direct channel correspondence is an assumption too. These measurements do not reconstruct spectral energy.

Native and Fit only use the same fixed grey gains with a nonnegative layer boundary. Fit + spectral uses the same camera matrix as Fit only and [spektrafilm’s layer model](https://github.com/andreavolpato/spektrafilm/blob/3bb2c2d2801ff68b92019cf1dbcbb133d60832bc/src/spektrafilm/runtime/stages/filming.py#L53-L118). The negative, print and scanner are shared. Decode the float Rec.709 scan with power 2.4, calculate Y using (0.2126, 0.7152, 0.0722), then compute `(mean Y₁ − mean Y₂) / (mean Y₁ + mean Y₂)` before preview quantization. [Exact crop and probe coordinates](../../arriraw/light_cases.py) use the upright binned frame. The browser shows losslessly compressed 8-bit previews, with no monitor calibration imposed.
