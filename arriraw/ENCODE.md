# Turn a render into CinemaDNG

A render gives you three colour values at each pixel. This experiment samples one per position on a Bayer grid. Reopen the result and change the demosaic to see what happened to fine lines, colour edges and highlights. Keep the original EXR.

This product includes DNG technology under license by Adobe.

## Create a sequence

From the repository root, use [uv](https://docs.astral.sh/uv/) or open [encode.command](encode.command) on macOS. Supply your own scene-linear Rec.709 render. This procedure makes synthetic data for testing the encoder.

```sh
./pictureformer encode /path/to/render.exr sample-dng --format dng --space linear-srgb
./pictureformer ui sample-dng/SYN001_C001.0000000.dng --mode manual
```

Pass a folder of consecutively numbered EXRs for a sequence. Use RGB or RGBA files with identical dimensions and matching data and display windows. Alpha is ignored. The destination must be new.

```sh
./pictureformer encode renders take-dng --space acescg --fps 24000/1001 --timecode 10:11:12:23 --cfa RGGB --wb 1.6 1 1.35 --keyframes camera.json
```

## Animate the camera

For a sequence of at least three frames, save this as `camera.json`. Frame numbers start at zero. Each setting stays in effect until another key changes it.

```json
{
  "0": {"focus": 1.25},
  "1": {"focal_length": 85, "aperture": 4, "stops": -1},
  "2": {"focus": 2, "blur": 0.6}
}
```

Exposure in stops and Gaussian blur in pixels change the image. Focus in metres, focal length in millimetres, aperture, shutter angle and exposure index are metadata. Use `--space camera` to sample supplied records directly. The other options (`linear-srgb`, `acescg`, `awg3`) convert linear RGB to virtual camera channels using the chosen white balance. The default array is GRBG.

The [writer](dng_write.py) stores a single uncompressed 16-bit TIFF strip. Black is 256 and white is 65535. The default three stops of headroom put an input of 8 at white for a unity response. Use `--headroom` to change this. BaselineExposure requests compensation during development. Hosts can interpret metadata differently.

Inspect `manifest.json` for the settings, frame count and number of samples clipped low or high. The sequence uses generated camera identifiers. It does not copy source filenames or EXR attributes. See [Adobe’s specification and patent licence](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html).
