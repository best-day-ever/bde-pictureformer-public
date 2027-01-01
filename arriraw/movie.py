"""Stream normalized RGB directly to a single local FFmpeg process per clip."""

import shutil
import subprocess
from contextlib import contextmanager
from fractions import Fraction
from tempfile import TemporaryFile

import numpy as np

FORMATS = {"h264": "mp4", "prores": "mov", "ffv1": "mkv"}
DISPLAY = {
    "picture",
    "ratio",
    "silver",
    "dye",
    "film",
    "reveal",
    "reference_sdr",
    "reference_film",
    "log",
    "reference",
    "spektrafilm",
}


def rate(value):
    try:
        n = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as e:
        raise ValueError("Invalid movie frame rate") from e
    if not 0 < n <= 1000 or max(n.numerator, n.denominator) > 2147483647:
        raise ValueError("Choose a positive movie rate up to 1000 fps")
    return str(n)


def pixels(rgb):
    if rgb.ndim != 3 or rgb.shape[2] != 3 or not np.isfinite(rgb).all():
        raise ValueError("Movies require finite RGB. Use EXR for monochrome data.")
    return np.rint(np.clip(rgb, 0, 1) * 65535).astype("<u2", order="C")


@contextmanager
def stream(path, fmt, fps, shape):
    binary = shutil.which("ffmpeg")
    if not binary:
        raise ValueError("Movie output requires ffmpeg on PATH")
    h, w, _ = shape
    codec = {
        "h264": [
            "-c:v",
            "libx264",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
        ],
        "prores": ["-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuv444p10le"],
        "ffv1": ["-c:v", "ffv1", "-level", "3", "-pix_fmt", "gbrp16le"],
    }[fmt]
    if fmt != "ffv1":
        vf = "scale=in_range=full:out_range=tv:out_color_matrix=bt709"
        if fmt == "h264" and (w % 2 or h % 2):
            vf = "pad=ceil(iw/2)*2:ceil(ih/2)*2," + vf
        codec += ["-vf", vf, "-colorspace", "bt709", "-color_range", "tv"]
    command = [
        binary,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb48le",
        "-video_size",
        f"{w}x{h}",
        "-framerate",
        rate(fps),
        "-i",
        "pipe:0",
        "-an",
        *codec,
        "-threads",
        "4",
        str(path.absolute()),
    ]
    with TemporaryFile() as log:
        proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log
        )
        try:

            def write(data):
                if data.shape != shape:
                    raise ValueError("Movie changed dimensions")
                proc.stdin.write(memoryview(data).cast("B"))

            broken = False
            try:
                yield write
                proc.stdin.close()
            except BrokenPipeError:
                broken = True
            if proc.wait() or broken or not path.is_file() or not path.stat().st_size:
                log.seek(0)
                raise RuntimeError(
                    "FFmpeg failed. " + log.read(2048).decode(errors="replace")
                )
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                proc.stdin.close()
