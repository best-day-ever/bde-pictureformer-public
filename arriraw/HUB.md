# Pictureformer from the command line

Use one recipe in the [interactive developer](README.md), at the command line or from a local MCP client. Commands run on your machine.

Run from the repository root with [uv](https://docs.astral.sh/uv/) installed. The launcher installs its Python dependencies on first use. Put FFmpeg on PATH for movies and ExifTool on PATH for extra still-camera tags. On Windows use `uv run --python 3.13 --script arriraw/hub.py` in place of `./pictureformer`.

## Start with one frame

For [RAWtoACES and OpenColorIO](OCIO.md), start with `./pictureformer ocio`. After installing RAWtoACES, try `./pictureformer convert image.NEF --to ACEScg -o plate`.

```sh
./pictureformer --help
./pictureformer inspect shot.mxf
./pictureformer controls shot.mxf --look 500t
./pictureformer convert shot.mxf --stage expose --frame 12 -o linear
./pictureformer convert shot.mxf --look 500t --set ev=-0.5 -o first-print
./pictureformer ui shot.mxf --recipe first-print/recipe.0000000.json
```

The first conversion writes `linear/expose.0000012.exr` with signed, exposed RGB. The second runs the print model. Every job needs a **new output folder**. Each successful job has a manifest and one recipe per selected frame. Each recipe contains the actual settings, decoder metadata and output shapes. The manifest includes source basenames and processing times, so check it before sharing.

### Choose what to keep

| Goal | Options |
|---|---|
| Stored Bayer code values | `--stage codes` |
| Expanded mosaic before black subtraction | `--stage linear` |
| Calibrated mosaic and separate R, Gr, Gb and B planes | `--stage calibration` |
| Reconstructed RGB before white balance | `--stage reconstruct` |
| Linear RGB with unity starting gains | `--mode manual --stage expose` |
| Develop a negative or time a print | `--look 250d --stage negative` or `--look 500t --timing Warm` |
| ALEXA 35 fitted LogC4 or display rendering | `--mode arri` or `--mode arri --reveal /path/to/verified.cub` |
| Every available intermediate of the selected branch | `--stage all` with EXR. Request optional reference and film LUT stages by name. |

EXR is the default. Files use ZIP-compressed 32-bit floats, including negative values and highlights above one where the selected stage retains them. A stage name describes its units. An EXR of a finished print contains display values. Density and code planes are data. Source RGB primaries remain as supplied unless a selected stage changes them. There is no implicit ACES conversion. The [codec guide](CODECS.md) explains why some sources start with planes or RGB and why a linear reconstruction can be an estimate.

## Review a clip interactively

Use `./pictureformer ui shot.mxf --frame 24 --fps 25 --cache-mb 2048` or open a numbered sequence directory. [Playback and zoom](README.md#play-and-zoom) include range caching, stepping, loop playback and source crops. On Apple silicon the local ALEXA 35 viewer can run Metal automatically. Use [Cache settings](README.md#cache-settings) to tune RAM and keep adjusting the image while it plays. Pass `--renderer cpu` for the CPU reference. These accelerators currently apply to `ui`. The viewer’s In and Out marks include both endpoints. Batch frame ranges below use exclusive stops.

## Convert a clip or batch

```sh
./pictureformer convert shot.mxf --frames 0:48 --jobs 2 --stage expose -o plates
./pictureformer convert shot.mxf --frames all --look chrome --format prores --fps 24000/1001 -o editorial
./pictureformer convert ./DNG-sequence --frames all --format h264 --proxy --fps 25 -o review
./pictureformer convert ./stills --batch --jobs 2 --keep-going --look 250d --exif -o contacts
./pictureformer convert a.NEF b.CR3 c.ARW --stage calibration --jobs 2 -o mosaics
./pictureformer convert ./renders --frames all --format ffv1 --look 500t -o print
```

* An input folder normally means one numbered ARI, ARX, RAW still or RGB EXR sequence. Use `--batch` to process supported files in a folder independently, one level deep. Multiple sources get separate indexed subfolders even if their names match.
* Frames start at zero. Choose `--frames all`, `--frame 12` or `--frames 12:48:2` for indices 12 through 46 in steps of two. The stop is exclusive. With no selection, a saved recipe uses its recorded index and otherwise the default is frame zero. EXR filenames use stored indices. Recipes retain source numbers and report sequence gaps. Movies reject gaps within the selected span.
* `--jobs 1` is the default. Use up to four workers across independent sources, or across frames of one clip. Start with one worker for 8K or spectral jobs. A single MXF index serves the whole clip. Decoded frames remain in order. The developer runs independent picture formation bands in a shared pool of up to four threads. Full-resolution spatial operations run before those bands.
* Jobs stage files beside the requested destination. A failure normally discards the staged job. With `--keep-going`, failed clips are discarded, successful ones remain and the manifest reports errors. The CLI returns 1 for any failed source and 2 for argument errors. Successful data commands print JSON to stdout.
* FFmpeg receives normalized RGB through a pipe. Movies have no audio. Playback defaults to **24 fps**, including high-speed sources. Supply `--fps` deliberately. A frame step changes motion cadence. `--proxy` uses the developer's preview sampling, which can retain full size on smaller frames.
* Use a single display or log stage for movies. Samples are clipped to 0–1 and quantized to 16-bit RGB. FFV1 in Matroska preserves those quantized samples. H.264 MP4 uses 4:2:0 and pads odd sizes with a black edge. ProRes MOV uses the 4444 profile with no alpha. Both YUV paths use a BT.709 matrix and video range. No extra display transform is inserted.

## Set every development control

`./pictureformer controls` lists modes, stock indices, look keys, bypass names, outputs, stages and numeric ranges. Each range gives minimum, maximum, UI step and optional vector length. Add a source to see its decoder-specific presets, labels and initial options. The available taps depend on the input, branch, enabled effects and supplied references. An unavailable tap fails explicitly.

```sh
./pictureformer convert shot.mxf --mode manual --set method=edge \
  --set 'black=[256,256,256,256]' --set 'gain=[1,1.01,0.99,1]' \
  --set 'wb=[2.1,1,1.4]' --set scale=2200 --stage expose -o custom

./pictureformer convert shot.mxf --mode dye --enable response --enable local \
  --settings '{"centers":[610,540,460],"sigma":[38,34,32],"local":0.18}' \
  --set stock=4 --set retention=0.25 --bypass grain -o print-test

./pictureformer convert shot.mxf --recipe first-print/recipe.0000000.json \
  --frames 8:16 --set ev=0.25 -o alternate
```

Start from a mode or a recipe. A look replaces the creative settings. The optional `--neutral Y X` samples an 18% grey patch in normalized preview coordinates, then `--timing` applies a printer preset. JSON settings and individual `--set` values override those defaults. Repeat `--enable` and `--bypass` to change specific switches last. Direct mode bypasses the matrix and spectral proxy by default. Enable a stage to see its settings take effect. For a stable grey pick across changing shots, make one recipe and replay it over the range.

Use `--dark` and `--flat` for matching NumPy maps, `--cfa` and `--order` for ARRIRAW overrides, and `--resolve` for a matching ALEXA 35 LogC4 reference EXR. Replay checks source compatibility. Supply the same external maps, LUT or reference again. A reference file is fixed for the job.

For the optional paired film model run `./pictureformer --film convert shot.mxf --mode spektrafilm --comparison fit --stage sf_negative -o pair`. The [film adapter](film_layers.py) uses a separate pinned Python environment. EXRs include both routes. A movie takes the native route.

## Cameras and metadata

`inspect` accepts the same inputs, `--frames` and `--batch`. It reads headers and frame metadata without picture reconstruction. LibRaw may still need to unpack a still. `--no-exif` skips the optional ExifTool pass. Use `convert --exif` to put selected capture tags into recipes. These include camera model, lens, ISO, shutter, aperture, orientation, date and white balance where available. GPS, owner and serial fields are excluded from this tag list. A missing tag stays missing.

* ARRIRAW reports available CFA, black, EI, white balance and texture fields. Phantom exposes capture speed and shutter.
* LibRaw routes 34 still extensions. These include DNG, Canon CRW/CR2/CR3, Nikon NEF/NRW, Sony ARW/ARQ/SR2/SRF, Fujifilm RAF, Panasonic RW2, Leica RWL, Olympus ORF/ORI, Pentax PEF/PTX, Samsung SRW, Minolta MRW, Hasselblad 3FR/FFF, Phase One IIQ and other legacy formats. The exact model, compression and visible layout govern decoding. An extension alone cannot guarantee support.
* Bayer keeps separate sites. X-Trans and supported stacked images use LibRaw's linear 16-bit RGB path. Linear DNG follows the stored RGB values. Monochrome goes through black subtraction and white normalization, then repeats the result into RGB. Orientation remains as stored. Computational corrections and in-camera reconstruction cannot be undone.

Use `./pictureformer encode ./renders ./synthetic --format dng --wb 2 1 1.4` for the [CinemaDNG writer](ENCODE.md). See `encode --help` for the camera controls.

## Connect an MCP client

Choose existing media and output folders. Start the server from the client over stdio. Replace the three paths below with absolute paths. Make sure the client can find uv, FFmpeg and ExifTool in its PATH.

```json
{
  "mcpServers": {
    "pictureformer": {
      "command": "/path/to/bde-pictureformer-public/pictureformer",
      "args": ["mcp", "--input-root", "/media/source", "--output-root", "/media/jobs"]
    }
  }
}
```

Input paths are relative to the first input root or absolute under an allowed root. Repeat `--input-root` to enable more source folders. Add the output directory explicitly as an input root if you want to open earlier results outside the media tree. Use trusted folders. The server checks resolved paths including sequence members and calibration assets. Each output must be a single fresh folder name. The server exposes no shell, arbitrary FFmpeg arguments, network listener or host control.

| Tool | Purpose |
|---|---|
| `development_controls` | Discover the global catalog or pass `source` to inspect its development options. |
| `ocio_catalog` | List OCIO spaces, displays, views and RAWtoACES availability. |
| `inspect_media` | Read metadata for an `inputs` list. |
| `convert_media` | Process clips, batches and sequences with the CLI settings. |
| `job_status` | Poll a background conversion by `job_id`. Keep the same server running. |
| `encode_raw` | Create CinemaDNG from a scene-linear EXR or numbered directory with optional `camera` settings. |

Example arguments for `convert_media` follow.

```json
{
  "inputs": ["roll/shot.mxf"],
  "output": "print-01",
  "format": "prores",
  "frames": "0:48",
  "fps": "24000/1001",
  "jobs_per_clip": 2,
  "background": true,
  "options": {
    "look": "500t",
    "settings": {"ev": -0.5, "grain": 0.1},
    "bypass": ["scatter"]
  }
}
```

The server queues conversions one job at a time, retaining up to 32 background records in memory. A successful job returns a manifest summary. Long-running jobs need a persistent client. Job IDs expire when the process exits. The files and recipes remain on disk.
