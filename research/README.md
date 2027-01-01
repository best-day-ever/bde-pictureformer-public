# Study 01 · When does a highlight become a patch?

A saturated red object crosses a light. Does the reflection still belong to one curved painted surface? Is a pale streak in front of it a veil or a change of paint? These are two different judgments. A test of RGB values alone cannot settle either one.

## Starting points

- [Troy Sobotka’s Scise definition](https://github.com/sobotka/scise/wiki/Picture-Formation) describes picture formation in terms of intended forms, qualities and relationships. His [discussion of a glossy sphere](https://github.com/sobotka/AgX-S2O3/discussions/2) suggests that a change in the gradient can change apparent geometry. That motivates our first scene.
- [The Hitchhiker’s Guide, Q37](https://hg2dc.com/2025/12/23/question-37/) separates the data from the operation applied to it. We separate input decoding, choice of working records, creative shaping and presentation. [AgX-S2O3](https://github.com/sobotka/AgX-S2O3) motivates adding contributions before independent nonlinear responses. The equations below are our experiment.
- [Jed Smith’s OpenDRT](https://github.com/jedypod/open-display-transform/tree/main/display-transforms/opendrt) is a useful comparison for exposing closely related controls in multiple host applications. [Christophe Brejon’s picture formation tests](https://chrisbrejon.com/articles/what-makes-a-good-picture-formation/) inform the coloured-light, fire and gradient stress cases.
- [Anderson and Winawer](https://pubmed.ncbi.nlm.nih.gov/15744303/) show how layer interpretation can change lightness judgments of identical textures. [Anderson and Khang](https://pubmed.ncbi.nlm.nih.gov/20616125/) examine contour relationships, colour and opacity. [Faul, Ekroll and Wendt](https://pubmed.ncbi.nlm.nih.gov/18484836/) supply an important control. Local border contrast can account for effects that are easy to attribute to the whole surround.

These observations inform how we test pictures. None establishes that the following transform predicts perception. In particular Sobotka’s [spatial exposure proposal](https://mastodon.art/@troy_s/115787388014114392) and [Abney effect conjecture](https://mastodon.art/@troy_s/117604112032344846) remain research questions.

## Where to start formation

In a [September 2026 discussion about Spektrafilm](https://mastodon.art/@troy_s/117298558191090364), Sobotka predicts that starting from sensor records before a colourimetric fit can better preserve the depicted space. He raises [the meaning of zero](https://mastodon.art/@troy_s/117298581770931222) and [continuity of gradients](https://mastodon.art/@troy_s/117298692379745511). This is a hypothesis specific enough to test. No numerical round trip proves it. His earlier [Camera-AgX workflow](https://github.com/sobotka/AgX-Resolve/blob/40dce3acfaf8ae0bdf9a540ea7433a43c4a75153/README.md) used AWG3 and LogC3 as practical defaults for colourists. These are different starting points.

**Our choice** is to start on the earliest reliable set of linear records. For a known sensor use prepared, balanced native channels. For camera files decode the documented curve and stay in the delivered camera basis. Direct has no intermediate colour space. AWG3 and AWG4 already include camera processing. Neither reconstructs a sensor. A normalized channel response has an instrument-dependent spectral weighting. The RMS drive below is a heuristic.

For CG or mixed plates choose a known common scene-linear basis. [Sobotka discusses BT.2020](https://github.com/sobotka/AgX-S2O3/discussions/2) as a possible input while reasoning back from the final picture. We support linear Rec.2020 and Rec.709. Direct feeds the decoded records to the same creative operator in every case. The same numbers therefore give the same picture. Two cameras filming the same object need not give the same numbers.

**A falsifiable test.** From a single RAW exposure make one prepared sensor branch and a second through a measured camera matrix, keeping all signed values. On a third branch invert the matrix before formation. Match a neutral, fix the viewing conditions and randomize the labels. Compare the visible curvature of saturated paint, separation of a veil and the apparent position of a moving reflection. Verify the third branch matches the first numerically before judging the second. A consistent preference for the second on those spatial tasks would count against the prediction. Record colour fidelity separately. No paired RAW trial is claimed here.

## Camera round trip

Input Space is a decoding contract. Formation Basis is an experiment in how to interpret the resulting linear records. For an unclipped, matrix-converted source the two paths below should agree within floating point error.

```text
LogC4 → linear AWG4                               → Direct
LogC4 → linear AWG4 → linear Rec.2020 → inverse   → form in AWG4
```

With a unit AWG4 red the linear Rec.2020 coordinates are approximately (1.119469, −0.058484, 0.001547). Green is a signed coordinate. Flooring green discards information before the nonlinear stage even starts. At four times that input the default operator gives the following normalized gamma 2.4 codes.

| Treatment of AWG4 red at 4 | R | G | B |
|---|---:|---:|---:|
| Form directly in AWG4 | .9606 | .4647 | .3594 |
| Rec.2020, then back to AWG4 | .9606 | .4647 | .3594 |
| Rec.2020, zero negatives, back to AWG4 | .9608 | .6065 | .3804 |
| Keep signed Rec.2020 and form there | .9657 | .2519 | .3851 |

The last row shows how changing the working basis changes the path. Each basis is treated as a set of creative RGB records that drive the output primaries. This is deliberately not a colorimetric conversion to Rec.709. Check familiar colours, charts and skin before choosing a basis. Camera RGB is already a processed representation. Changing basis cannot recover sensor spectra or make a previous nonlinear transform reversible.

Optional conversions use one precomputed matrix M_destination⁻¹ M_source. Build the two RGB-to-XYZ matrices from the primary chromaticities and common D65 white in [ARRI LogC3, pp. 9–10](https://www.arri.com/resource/blob/31918/66f56e6abb6e5b6553929edf9aa7483e/2017-03-alexa-logc-curve-in-vfx-data.pdf), [ARRI LogC4, pp. 8–9](https://www.arri.com/resource/blob/278790/dc29f7399c1dc9553d329e27f1409a89/2022-05-arri-logc4-specification-data.pdf), [BT.709](https://www.itu.int/rec/R-REC-BT.709/en) and [BT.2020](https://www.itu.int/rec/R-REC-BT.2020/en). Neither XYZ nor any other intermediate RGB is carried between nodes. The tests compare the derived matrices to tabulated XYZ columns and encode linear samples independently using the ARRI reference curves. LogC3 here is EI800 only. Log decoding includes exponent bounds for speculative evaluation in hosts. Use finite scene data and normal camera code ranges.

## The pointwise operator

The units are relative scene signals. The scalar drive below is a design proxy, with no calibration to watts, luminance or retinal activity. Only the diagnostic luminance measurement later in this document uses display Y.

1. Decode, optionally change linear basis without a zero clamp, and multiply by 2^EV. Direct and matching bases bypass all conversion matrices. Sensor Linear always uses Direct.
2. Let D be the root mean square of the positive parts of the three records. Retain the signed records themselves. Set h = D/(D+4), a = mix·(0.25+2.25h)/(1+1.6·mix·h), and f = 0.68·flight. The cross contribution increases gradually with exposure. The asymmetry steers the green record relative to red and blue.
3. Apply the following simultaneously. Each row preserves equal input. At the specified slider limits the weights are nonnegative.

```text
R' = R + a [(G−R) + (B−R)(1−f)] / 3
G' = G + a [(R−G) + (B−G)](1+f) / 3
B' = B + a [(G−B) + (R−B)(1−f)] / 3
```

4. Recompute the positive RMS on the mixture and set t = 0.32·mix·RMS. Above t retain the channel x. Below t use t²/(2t−x), with a small denominator guard. The two branches share value and slope at positive t. This gives weak signed channels room to change. A completely nonpositive triplet becomes black. No original negative can be retrieved from the output. At zero mix the response reduces to a zero floor.
5. For each protected value u compute the following. The small second factor reduces lift around the LogC3 black lattice cell. The contrast family shares a neutral anchor. Different records approach their limits at different rates.

```text
p = (u / 0.18)^(1.42·contrast) · [(u / (u + 0.0011)) · (1 + 0.0011 / 0.18)]^3.6
display linear = p / (p + 0.41^(−2.4) − 1)
output code = display linear^(1/2.4)
```

## Measurements

A 96-unit pure red record reaches relative display Y ≈ 0.9813 on Base. With zero mixing, green and blue stay zero, so Y cannot exceed 0.2126. The increased Y has a cost in colour separation. Brightness alone is a poor criterion for preferring the mixed result.

The tests cover six primary and secondary rays, signed coordinates, alternative bases, added neutral veils and a synthetic red light falling off across a rising haze. The reference red profile has one luminance minimum. A new extremum could signal a ring. Absence of that extremum does not prove a convincing depiction.

Each 65³ LUT was evaluated through OpenColorIO 2.5.2 with tetrahedral interpolation on 100,000 uniform random LogC3 RGB triples in [0,1] with seed 42. The errors below are absolute channel differences in normalized display code against the float64 implementation. Black is measured separately at LogC3 code 0.092809357. Values are sampled statistics, not error bounds.

| Contrast | 99th percentile | Largest sampled | Black output |
|---|---:|---:|---:|
| Soft | .000414 | .003849 | .000722 |
| Base | .000515 | .003039 | .000345 |
| Firm | .000669 | .002340 | .000179 |
| Hard | .000857 | .001682 | .000085 |

Without the near-black factor the Soft cube returned about .01404 at black. The revised response trades some deep-shadow separation for less interpolation lift. Test dark textured shots and noise before keeping it.

The [portability harness](../tests/test_ports.py) runs exported DCTL arithmetic with float math and translates each Nuke Expression stage into simultaneous C++ assignments. It does not exercise either host's parser, UI, precision settings or playback. The separate native tests on this build included Resolve DCTL validation and 25 Fusion Studio 21 float renders of constant patches. The Fusion comparison used black, neutral, signed RGB, log inputs, all twelve named basis conversions, both diagnostic modes and alpha 0.5. All channels matched within 0.000001 at the reported precision. Licensed Nuke verification remains open.

## Spatial branch and next tests

The [playground](https://best-day-ever.github.io/bde-pictureformer-public/) adds an optional neighborhood operation. Using the original linear source records, take L = log₂(max(10⁻⁸, RMS(R,G,B))) and subtract its mean over a 49 × 49 source-pixel window cropped at the image boundary. Add local·tanh((L−mean)/2) to Record Mix, bounded to [0,0.5]. The surround is composited afterwards. At zero the neighborhood has no effect. This is an exploratory local model, separate from the spatial behavior of pointwise nonlinear curves. A 3D LUT cannot encode it.

1. In the red sphere scene, compare fixed and local mixing at the same view size, then invert the local adjustment. Inspect the reflection edge, dark block and veil. Record the first exposure where the base appears discontinuous or the highlight floats free.
2. In the strip, hold RGB fixed and change the surround. Record hue, surface ownership and apparent opacity separately. Repeat with matched immediate borders before attributing a difference to distant context.
3. In the wedge and fog scenes, track where nonzero steps disappear. Compare actual zero channels with contamination just above zero. Introduce moving highlights, pans and cuts in a subsequent motion test. Reject a local version that creates rims, shimmer or adaptation trails.
4. Compare with held-out footage in matched conditions. Randomize operator order, include duplicates and collect descriptions before preferences. Retain the more complex option only if the intended reading improves beyond observer repeatability without a new failure.

The [four Bayer samples](plates.md) supplement these synthetic tests with single exposures of neon, market signs, blue-lit leaves and a bird in daylight. The playground is a static SDR visualization. Motion, calibrated appearance, skin reproduction, mixed illuminants and performance on full-resolution timelines remain open.
