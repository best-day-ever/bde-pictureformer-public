# Open a shot in Pictureformer

Use **Open EXR** in the [playground](https://best-day-ever.github.io/bde-pictureformer-public/), or drop a file on the page.
Pick an RGB layer, check **Input space**, and start with **Form in → Direct**.
Use **1:1** to inspect the full resolution, **W** for the wipe and **X** to swap sides.
**Save PNG** writes the complete visible Pictureformer view at source resolution in
8-bit sRGB. You can save either side of a wipe when it shows Pictureformer.
The divider, surround and probe stay out of the file.

## What goes into the model

The browser reads half or float RGB at full sampling. It keeps signed values and
highlights above 1.0, ignores alpha and leaves premultiplied samples as stored.
The first choice is plain RGB, followed by named beauty, Combined or RGBA layers.
Select another layer for multipart or multilayer inputs. The viewer shows the
[data window](https://openexr.com/en/latest/TechnicalIntroduction.html#display-window-and-data-window)
at square pixel aspect. It omits display-window padding.

If the header's RGB chromaticities and white point match Rec.709, Rec.2020, AWG3
or AWG4, the initial input is linear in that space. A chromaticities tag says
nothing about the transfer curve. Select LogC3 EI800 or LogC4 yourself for
encoded ARRI material. Log inputs are decoded before exposure on both sides.
Other tags and untagged files open as **Linear / native**. This passes the records
straight through to formation and disables a basis conversion. External comparisons
assume Rec.709 when the primaries are unknown. That assumption can make the
comparison misleading. Choose a known input when possible.

For instance, take a linear AWG4 export, choose **Linear AWG4** and switch
**Inspect** to **Negatives**. Try **Form in → Rec.709**, then return to Direct.
A channel that lights up only after conversion shows a signed value introduced
by that change of basis. A previously applied gamut map or clipping step cannot
be undone here. A camera-native experiment requires an appropriately developed
file from the [RAW developer](../arriraw/README.md).

## Execution and privacy

The browser reads the selected file on this device. A dedicated worker decodes
the bytes with OpenEXRCore in WebAssembly and transfers a float RGB buffer back
to the viewer. Changing the layer reads the same file again. Replacing the
source or resetting the viewer discards the local session. The page never sends
the file, pixels or filename to a server and never writes them into shared links
or browser storage. The [film comparison](comparisons.md) uses the bundled table. Other LUTs
require an offline build with your own licensed copies.

The DCTL, JavaScript and WGSL compute shader share the stages in
[model.py](../src/model.py). A browser runs generated math, without a Resolve
runtime. [WebGPU adapter availability](https://developer.mozilla.org/en-US/docs/Web/API/GPU/requestAdapter)
depends on the browser, device and secure context. The viewer shows the active
backend for local EXRs. It uses a CPU renderer if the adapter is unavailable,
the device fails or a sample exceeds the GPU path's supported range. The
spatial experiment and comparison transforms use the CPU. The model produces
Rec.709 gamma 2.4 full range. The final canvas and PNG use the corresponding
sRGB encoding. Match the display path when comparing against Resolve.

The input limit is 512 MiB. The selected data window can have up to 24 million
pixels and at most 8192 pixels per side. Memory limits vary by device. A 4K
4096 × 2160 frame needs about 101 MiB for RGB alone, plus decoding buffers,
canvas storage and GPU memory. Smaller files can still exceed available memory.
Deep samples, Y-only images, incomplete chunks, NaN and infinity are rejected.
For an unsupported codec such as Zstandard, export flat RGB with ZIP compression.

## Reproduce the build

Run `python3 build.py` with NumPy. The regular page contains the decoder, shader,
controls and licenses. No decoder or JavaScript download happens at runtime.
The [offline build options](../README.md#rebuild-and-test) also embed the example
plates and approved reference files.

The files under `src/vendor/openexr/` are from
[@scenegrade/exr-wasm 0.1.0](https://www.npmjs.com/package/@scenegrade/exr-wasm/v/0.1.0)
with OpenEXRCore 3.4.9. To reproduce them, use
`npm pack --ignore-scripts @scenegrade/exr-wasm@0.1.0` and extract the package's
LICENSE and dist-wasm contents. The bundle includes the
[Emscripten license](https://github.com/emscripten-core/emscripten/blob/6.0.13/LICENSE).
At build time the wrapper replaces the module URL with the worker URL and
removes the default export to support classic workers in downloaded HTML.
The binary is embedded unmodified. Keep the third-party notices with it.

| File | SHA-256 |
| --- | --- |
| scenegrade-exr-wasm-0.1.0.tgz | `2987b3867e721a428541005a9162012eaec581a6dc8e60a8d37591939f1e3f52` |
| openexr.mjs | `d34a77aea713c8618b9615d5577bf774223402be969d86796a5c9c093e89d80c` |
| openexr.wasm | `876e16ecc0e43d727e03d7efb0e2237d6012bf3c0560be15b22abef6347c0260` |

With Playwright, Chromium, NumPy and Python OpenEXR installed, run the two
browser checks below. Set `PYTHON` or `CHROMIUM_PATH` to choose executables.
`WEBGPU_ANGLE=swiftshader` uses Chromium's software backend.
`WEBGPU_4K=1` adds a 4097 × 2161 test to each suite.

```sh
node --test-concurrency=2 tests/webgpu.cjs
node --test-concurrency=2 tests/local-exr.cjs
```

The first reads back real compute results across input spaces, formation bases
and diagnostic views. It allows one byte of rounding error for pictures and
requires exact mask matches on the test samples. The second generates its own
EXRs, checks GPU and CPU rendering, the wipe, file replacement, rejected files,
PNG dimensions and network isolation.
