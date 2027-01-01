"""Indexed, local frame access for the development hub."""

import re
from itertools import chain
from pathlib import Path

import OpenEXR

from . import cine, inputs, legacy, mxf, sensor, stills


def supported():
    return inputs.STILLS | {"ari", "arx", "mxf", "cine", "exr"}


def expand(paths, batch):
    for path in map(Path, paths):
        if not batch or not path.is_dir():
            yield path
            continue
        files = sorted(
            f
            for f in path.iterdir()
            if not f.name.startswith(".")
            and f.suffix[1:].lower() in supported()
            and f.is_file()
        )
        if not files:
            raise ValueError(f"No supported files in {path}")
        yield from files


class MXF:
    """Scan KLV boundaries once. Read each requested package with its own seek cursor."""

    def __init__(self, path, *, through=None):
        self.path = path
        self.header = []
        self.packages = []
        current = self.header
        with path.open("rb", buffering=65536) as f:
            for item in mxf.klvs(f):
                key = item[0]
                if (
                    key == mxf.MINI_PICTURE
                    or (key.startswith(mxf.PICTURE) and key[14] == 0x1C)
                ):
                    if through is not None and len(self.packages) > through:
                        break
                    current = []
                    self.packages.append(current)
                current.append(item)
        if not self.packages:
            raise ValueError("No supported ARRIRAW pictures in MXF")

    def get(self, frame, order, metadata_only):
        items = self.packages[frame]
        with self.path.open("rb", buffering=65536) as f:
            # Replay only the common header and this picture's own supplemental tags.
            def package():
                for item in chain(self.header, items):
                    f.seek(item[1])
                    yield item

            item = mxf.locate(f, package=package())
            item.info["frame"] = frame
            if metadata_only:
                return None, item.info
            return sensor.read_item(f, item, order or "lsb")


class Source:
    def __init__(self, path, *, check=None):
        self.path = Path(path)
        self.index = None
        self.numbers = None
        self.count = 1
        self.ext = self.path.suffix[1:].lower()
        if self.path.is_dir():
            entries = {}
            groups = set()
            for f in self.path.iterdir():
                ext = f.suffix[1:].lower()
                if (
                    f.name.startswith(".")
                    or ext not in inputs.STILLS | {"ari", "arx", "exr"}
                    or not f.is_file()
                ):
                    continue
                if check:
                    check(f)
                m = re.fullmatch(r"(.*?)([0-9]+)", f.stem)
                if not m or int(m[2]) in entries:
                    raise ValueError(
                        "Expected one numbered sequence. Try --batch for independent files."
                    )
                groups.add((m[1], ext))
                entries[int(m[2])] = f
            if len(groups) != 1:
                raise ValueError("Choose one numbered sequence or use --batch")
            _, self.ext = groups.pop()
            self.entries = entries
            self.numbers = sorted(entries)
            self.count = len(entries)
        elif not self.path.is_file():
            raise ValueError(
                f"Expected a local media file or sequence folder: {self.path}"
            )
        elif self.ext == "mxf":
            self.index = MXF(self.path)
            self.count = len(self.index.packages)
        elif self.ext == "cine":
            self.count = cine.read_frame(self.path, header_only=True)[1]["frames"]
        elif self.ext not in supported():
            raise ValueError(f"Unsupported file extension: {self.ext}")

    def file(self, frame):
        if type(frame) is not int or not 0 <= frame < self.count:
            raise ValueError(f"Frame outside 0–{self.count - 1}")
        return self.entries[self.numbers[frame]] if self.numbers else self.path

    def annotate(self, info, frame):
        info.update(frame=frame, frames=self.count)
        if info.get("coding") in ("packed13", "hde13"):
            info.setdefault("format", "ARRIRAW")
        if self.numbers:
            n = self.numbers
            info["sequence_number"] = n[frame]
            missing = n[-1] - n[0] + 1 - len(n)
            if missing:
                info.update(sequence_missing=missing, sequence_offset=n[frame] - n[0])
        return info

    def read(
        self,
        path,
        frame,
        *,
        order=None,
        exr_transfer=None,
    ):
        actual = self.file(frame)
        if self.index:
            if exr_transfer is not None:
                raise ValueError("Incompatible MXF decoder options")
            result, info = self.index.get(frame, order, False)
        else:
            result, info = inputs.read(
                actual,
                0 if self.numbers else frame,
                order=order,
                exr_transfer=exr_transfer,
            )
        return result, self.annotate(info, frame)

    def metadata(self, frame=0, exif=True):
        f = self.file(frame)
        if self.index:
            _, info = self.index.get(frame, None, True)
        elif self.ext in ("ari", "arx"):
            with f.open("rb") as source:
                info = legacy.header(source.read(legacy.HEADER_SIZE), self.ext.upper())
        elif self.ext == "cine":
            _, info = cine.read_frame(f, frame, header_only=True)
            info.update(format="Phantom CINE", coding="cine_p10")
        elif self.ext == "exr":
            with OpenEXR.File(str(f), header_only=True) as image:
                h = image.header()
                lo, hi = h["dataWindow"]
                info = {
                    "format": "EXR",
                    "width": int(hi[0] - lo[0] + 1),
                    "height": int(hi[1] - lo[1] + 1),
                    "channels": [c.name for c in h["channels"]],
                    "parts": len(image.parts),
                    "compression": h["compression"].name,
                }
                for k in (
                    "tech_details_color_space",
                    "tech_details_gamma_space",
                    "framesPerSecond",
                    "isoSpeed",
                    "aperture",
                    "expTime",
                    "focus",
                    "utcOffset",
                ):
                    if k in h:
                        info[k] = str(h[k])
        else:
            _, info = stills.read(f, metadata_only=True)
            if exif:
                info["exif"] = stills.metadata(f)
        return self.annotate(info, frame)


def inspect(paths, frames=None, batch=False, exif=True, check=None):
    from .jobs import selection

    clips = []
    for path in expand(paths, batch):
        if check:
            check(path)
        source = Source(path, check=check)
        clips.append(
            {
                "source": path.name,
                "frames": source.count,
                "metadata": [
                    source.metadata(i, exif) for i in selection(frames, source.count)
                ],
            }
        )
    if not clips:
        raise ValueError("Choose at least one source")
    return {"clips": clips}
