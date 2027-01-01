# Licences and acknowledgements

BDE Pictureformer is an independent project. Camera names identify compatible inputs. The manufacturers do not sponsor or endorse this software.

## Code

- BDE's original colour model, browser code, host tools, exported transforms and other original work are available under the [MIT licence](LICENSE) unless marked otherwise. Keep the licence and copyright notice with copies.
- The [RAW developer](arriraw/LICENSE) includes MIT-licensed components. The [film adapter](arriraw/film_layers.py) and [light study](arriraw/light_study.py) use GPL-3.0-only. The integrated developer with these modules is distributed as a whole under [GNU GPL version 3](arriraw/COPYING.spektrafilm). The individual MIT components retain their MIT terms. The optional [spektrafilm Python package](https://github.com/andreavolpato/spektrafilm) is installed separately.
- [CineKit](arriraw/LICENSE.CineKit) by Ryan Johnson provides the MIT-licensed Phantom P10 lookup values. [OpenColorIO](src/aces.js) provides the BSD-licensed basis for the ACES browser transform and its generated data.
- The WebAssembly EXR reader includes the [OpenEXR wrapper](src/vendor/openexr/LICENSE), [OpenEXR](src/vendor/openexr/licenses/OpenEXR-LICENSE.md), [Imath](src/vendor/openexr/licenses/Imath-LICENSE.md), [OpenJPH](src/vendor/openexr/licenses/OpenJPH-LICENSE), [libdeflate](src/vendor/openexr/licenses/libdeflate-COPYING) and [Emscripten](src/vendor/openexr/licenses/Emscripten-LICENSE). The generated viewer embeds those notices. See the [build notes](research/browser.md).
- Sofia Sans Extra Condensed and Barlow are embedded under the SIL Open Font License 1.1. The copyright and licence texts travel with the [stylesheet](src/darkroom.css) and built HTML.

## Digital Negative

This product includes DNG technology under license by Adobe.

See the [Adobe DNG Specification patent licence](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html). It concerns compliant DNG implementations and does not license other formats.

## Images and film data

- The portrait and chart in the [developer screenshots](arriraw/screenshots/) and [detail crops](arriraw/figures/) are from Best Day Ever’s ALEXA 35 camera test, used with permission for this documentation. The underlying footage and the subject’s likeness are outside the software licence.

- The [camera RAW samples and article](research/plates.md#credits-permissions-and-changes) use photographs by Sascha Eden, lucas facó, Daniel “koolfy” Faucon and Raghu (rmishra). The crops, thumbnails and developed photographic previews retain [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Keep the linked credits, licence and descriptions of changes. The [ratio](arriraw/screenshots/ratios.png) and [negative](arriraw/screenshots/negative.png) comparisons show [Faucon’s Nikon D610 photograph](https://discuss.pixls.us/t/play-raw-tree-leaves-under-a-very-nasty-blue-led-lighting/18226) demosaiced, white-balanced and developed at +2 EV under the same terms.
- The [neon studies](research/neon/README.md) include adapted photographs by Sascha Eden and Daniel “koolfy” Faucon under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Keep attribution and the same licence for adaptations.
- The [500T to 2383 comparison LUT](docs/spektrafilm/CHANGELOG.txt) derives from Andrea Volpato's spektrafilm profiles. Its [CC BY-SA 4.0 terms](docs/spektrafilm/SPEKTRAFILM_LICENSE.txt) and change record accompany the table. The four Pictureformer contrast LUTs are separate BDE work.
- Supply your own authorised LUTs and footage for optional comparisons. Check redistribution rights before sharing any locally built viewer containing additional data.

FFmpeg, ExifTool, RAWtoACES, optional Python dependencies and host applications are separate installations. Their respective licences apply.
