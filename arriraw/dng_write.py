# This product includes DNG technology under license by Adobe.
"""Encode a synthetic Bayer mosaic as an uncompressed CinemaDNG frame."""

import math
import re
import struct
from fractions import Fraction
from io import BytesIO
from numbers import Integral, Real
from xml.sax.saxutils import escape

import numpy as np

# D65 XYZ to linear sRGB / Rec.709, using the sRGB primaries and D65 white.
_XYZ_TO_SRGB = (
    (3.24096994, -1.53738318, -0.49861076),
    (-0.96924364, 1.87596750, 0.04155506),
    (0.05563008, -0.20397696, 1.05697151),
)
_MAKE = "BDE Pictureformer Synthetic"
_MODEL = "Synthetic Bayer Camera"
_SOFTWARE = "BDE Pictureformer Synthetic RAW Encoder"
_INT32_MAX = (1 << 31) - 1
_UINT32_MAX = (1 << 32) - 1
# TIFF field type -> struct format and bytes per element.
_TYPES = {
    1: ("B", 1),  # BYTE
    2: ("", 1),  # ASCII
    3: ("H", 2),  # SHORT
    4: ("I", 4),  # LONG
    5: ("II", 8),  # RATIONAL
    7: ("", 1),  # UNDEFINED
    10: ("ii", 8),  # SRATIONAL
}


def _tiff_rational(value, name, *, signed=False):
    limit = _INT32_MAX if signed else _UINT32_MAX
    if not isinstance(value, Real) or isinstance(value, (bool, np.bool_)):
        raise TypeError(f"{name} must be a finite number")
    if not -limit <= value <= limit or (not signed and value <= 0):
        raise ValueError(f"{name} is outside the TIFF rational range")
    exact = value if isinstance(value, Fraction) else Fraction(float(value))
    # Bound both fields and retain precision for ordinary camera metadata.
    rational = exact.limit_denominator(
        min(100_000_000, limit // max(1, math.ceil(abs(exact))))
    )
    if not signed and not rational:
        raise ValueError(f"{name} is too small to represent as a TIFF rational")
    return rational.numerator, rational.denominator


def _numeric_array(values, shape, name):
    error = f"{name} must have shape {shape} and contain finite real numbers"
    try:
        values = np.asarray(values)
    except (TypeError, ValueError) as exc:
        raise ValueError(error) from exc
    if (
        values.shape != shape
        or values.dtype.kind not in "iuf"
        or not np.isfinite(values).all()
    ):
        raise ValueError(error)
    return values.astype(np.float64)


def _integer_tuple(values, ranges, error):
    try:
        values = tuple(values)
    except TypeError as exc:
        raise ValueError(error) from exc
    if len(values) != len(ranges) or any(
        not isinstance(value, Integral)
        or isinstance(value, (bool, np.bool_))
        or int(value) not in allowed
        for value, allowed in zip(values, ranges)
    ):
        raise ValueError(error)
    return tuple(map(int, values))


def _timing(fps, timecode):
    fps = _integer_tuple(
        fps,
        (range(1, _INT32_MAX + 1),) * 2,
        "fps must be two positive signed 32-bit integers",
    )
    rate = Fraction(*fps)
    nominal = math.ceil(rate)
    if rate < 1 or (
        rate > 30
        and rate not in (48, 50, 60, Fraction(48000, 1001), Fraction(60000, 1001))
    ):
        raise ValueError("fps must be 1–30, 48, 50, 60, 48000/1001, or 60000/1001")
    hours, minutes, seconds, frames = _integer_tuple(
        timecode,
        (range(24), range(60), range(60), range(nominal)),
        "timecode must be non-drop (hours, minutes, seconds, frames) at fps",
    )
    # ST 331 stores the four BCD fields first, then four zero user bytes.
    # Rates above 30 store a frame-pair count and mark the second frame's phase.
    phase = [0, 0, 0, 0]
    if nominal > 30:
        frames, field = divmod(frames, 2)
        phase[3 if nominal == 50 else 1] = field << 7
    packed = bytes(
        flag | ((value // 10) << 4) | (value % 10)
        for value, flag in zip((frames, seconds, minutes, hours), phase)
    )
    return fps, rate, packed + bytes(4)


def _checked_text(value, name):
    if not isinstance(value, str) or re.search(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value
    ):
        raise ValueError(f"{name} must be text with valid XML characters")
    if len(value.encode("utf-8")) > 4096:
        raise ValueError(f"{name} must be at most 4096 UTF-8 bytes")
    return value


def _ascii(value):
    return value.encode("ascii", errors="replace") + b"\x00"


def _xmp(*, reel, scene, take, lens, artist, project, description):
    take_tag = "takeNumber" if re.fullmatch(r"[0-9]+", take) else "shotName"
    fields = {
        "xmp:CreatorTool": _SOFTWARE,
        "xmpDM:tapeName": reel,
        "xmpDM:scene": scene,
        f"xmpDM:{take_tag}": take,
        "xmpDM:artist": artist,
        "xmpDM:projectName": project,
        "xmpDM:logComment": description,
        "aux:Lens": lens,
    }
    properties = "".join(
        f"<{tag}>{escape(value)}</{tag}>" for tag, value in fields.items() if value
    )
    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/"'
        ' xmlns:xmpDM="http://ns.adobe.com/xmp/1.0/DynamicMedia/"'
        ' xmlns:aux="http://ns.adobe.com/exif/1.0/aux/">'
        f'{properties}</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode()


def _write_ifd(stream, tags):
    """Write one classic TIFF directory and return the inline value positions."""
    stream.write(struct.pack("<H", len(tags)))
    entry_offset = stream.tell()
    # Tag entries are 12 bytes, followed by a zero offset for the next IFD.
    stream.write(bytes(12 * len(tags) + 4))
    positions = {}
    for tag, field_type, values in sorted(tags):
        fmt, size = _TYPES[field_type]
        if isinstance(values, bytes):
            data = values
        elif field_type in (5, 10):
            data = b"".join(struct.pack("<" + fmt, *pair) for pair in values)
        else:
            data = struct.pack("<" + fmt * len(values), *values)
        if len(data) > 4:
            field = struct.pack("<I", stream.tell())
            stream.write(data)
            if len(data) % 2:
                stream.write(b"\x00")
        else:
            field = data.ljust(4, b"\x00")
        data_end = stream.tell()
        stream.seek(entry_offset)
        stream.write(struct.pack("<HHI", tag, field_type, len(data) // size) + field)
        positions[tag] = entry_offset + 8
        entry_offset += 12
        stream.seek(data_end)
    return positions


def encode(
    sites,
    *,
    cfa="GRBG",
    wb=(1.0, 1.0, 1.0),
    matrix=None,
    fps=(24, 1),
    timecode=(1, 0, 0, 0),
    ei=800,
    shutter=180.0,
    focal_length=50.0,
    focus=None,
    aperture=2.8,
    reel="SYN001",
    scene="1",
    take="1",
    lens="Virtual",
    artist="",
    project="Synthetic",
    description="",
    baseline_exposure=0.0,
) -> bytes:
    """Return one 16-bit CinemaDNG frame with stored counts and orientation preserved.

    ``matrix`` maps D65 XYZ to camera RGB. ``wb`` contains positive R, G, B
    gains, whose reciprocals are stored as AsShotNeutral. ``shutter`` is in
    degrees, ``focal_length`` in millimetres, and ``aperture`` is an f-number.
    ``fps`` contains the exact numerator and denominator. ``timecode`` is a
    non-drop (hour, minute, second, frame) tuple. ``baseline_exposure`` is
    an optional signed exposure adjustment in stops for the RAW developer.
    """
    if (
        not isinstance(sites, np.ndarray)
        or sites.ndim != 2
        or sites.dtype.newbyteorder("=") != np.uint16
    ):
        raise ValueError("sites must be a two-dimensional uint16 NumPy array")
    height, width = sites.shape
    if any(size < 32 or size > 8192 or size % 2 for size in sites.shape):
        raise ValueError("sites dimensions must be even and in 32..8192")
    if not isinstance(cfa, str) or cfa not in ("RGGB", "GRBG", "GBRG", "BGGR"):
        raise ValueError("cfa must be RGGB, GRBG, GBRG, or BGGR")

    gains = _numeric_array(wb, (3,), "wb")
    # A reciprocal must fit in an unsigned rational with up to 8 decimals.
    if np.any(gains < 1 / _UINT32_MAX) or np.any(gains > 100_000_000):
        raise ValueError("wb gains must be in 1/4294967295..100000000")
    neutral = [_tiff_rational(1.0 / gain, "AsShotNeutral") for gain in gains]
    matrix = _numeric_array(
        _XYZ_TO_SRGB if matrix is None else matrix, (3, 3), "matrix"
    )
    color = [
        _tiff_rational(coefficient, "matrix coefficient", signed=True)
        for coefficient in matrix.flat
    ]
    stored_matrix = np.array([num / den for num, den in color]).reshape(3, 3)
    if np.linalg.matrix_rank(stored_matrix) != 3:
        raise ValueError("matrix must be invertible after TIFF rational conversion")
    baseline = _tiff_rational(baseline_exposure, "baseline_exposure", signed=True)
    fps, rate, packed_tc = _timing(fps, timecode)
    if (
        not isinstance(ei, Integral)
        or isinstance(ei, (bool, np.bool_))
        or not 1 <= ei <= 65535
    ):
        raise ValueError("ei must be an integer in 1..65535")
    if (
        not isinstance(shutter, Real)
        or isinstance(shutter, (bool, np.bool_))
        or not 0 < shutter <= 360
    ):
        raise ValueError("shutter angle must be in (0, 360] degrees")
    exposure = _tiff_rational(Fraction(float(shutter)) / (360 * rate), "ExposureTime")
    f_number = _tiff_rational(aperture, "aperture")
    focal = _tiff_rational(focal_length, "focal_length")

    reel = _checked_text(reel, "reel")
    scene = _checked_text(scene, "scene")
    take = _checked_text(take, "take")
    lens = _checked_text(lens, "lens")
    artist = _checked_text(artist, "artist")
    project = _checked_text(project, "project")
    description = _checked_text(description, "description")
    label = "Synthetic camera RAW"
    full_description = f"{label}. {description}" if description else label
    xmp = _xmp(
        reel=reel,
        scene=scene,
        take=take,
        lens=lens,
        artist=artist,
        project=project,
        description=description,
    )

    # The first and only image IFD is the RAW plane. EXIF is a separate IFD.
    tags = [
        (254, 4, (0,)),  # NewSubfileType, full resolution
        (256, 4, (width,)),
        (257, 4, (height,)),
        (258, 3, (16,)),
        (259, 3, (1,)),  # BitsPerSample, Compression (none)
        (262, 3, (32803,)),  # PhotometricInterpretation, CFA
        (270, 2, _ascii(full_description)),
        (271, 2, _ascii(_MAKE)),
        (272, 2, _ascii(_MODEL)),
        (273, 4, (0,)),  # StripOffsets, patched below
        (274, 3, (1,)),  # Orientation, top left
        (277, 3, (1,)),
        (278, 4, (height,)),
        (279, 4, (sites.nbytes,)),
        (282, 5, ((72, 1),)),
        (283, 5, ((72, 1),)),
        (284, 3, (1,)),  # PlanarConfiguration, contiguous
        (296, 3, (2,)),  # ResolutionUnit, inches
        (305, 2, _ascii(_SOFTWARE)),
        (339, 3, (1,)),  # SampleFormat, unsigned integer
        (700, 1, xmp),
        (33421, 3, (2, 2)),
        (33422, 1, tuple("RGB".index(channel) for channel in cfa)),
        (34665, 4, (0,)),  # EXIF IFD pointer, patched below
        (50706, 1, (1, 4, 0, 0)),
        (50707, 1, (1, 1, 0, 0)),  # DNG versions
        (50708, 2, _ascii(_MODEL)),  # UniqueCameraModel
        (50710, 1, (0, 1, 2)),
        (50711, 3, (1,)),  # CFAPlaneColor, rectangular CFALayout
        (50713, 3, (1, 1)),
        (50714, 5, ((256, 1),)),
        (50717, 4, (65535,)),
        (50718, 5, ((1, 1), (1, 1))),  # DefaultScale
        (50719, 4, (0, 0)),
        (50720, 4, (width, height)),  # DefaultCropOrigin, DefaultCropSize
        (50721, 10, color),
        (50728, 5, neutral),
        (50730, 10, (baseline,)),
        (50778, 3, (21,)),  # CalibrationIlluminant1, D65
        (50829, 4, (0, 0, height, width)),  # ActiveArea
        (51043, 1, packed_tc),
        (51044, 10, (fps,)),
    ]
    if artist:
        tags.append((315, 2, _ascii(artist)))
    if reel:
        tags.append((51081, 2, _ascii(reel)))
    exif = [
        (33434, 5, (exposure,)),
        (33437, 5, (f_number,)),
        (34855, 3, (int(ei),)),  # ISOSpeedRatings
        (36864, 7, b"0230"),
        (37386, 5, (focal,)),
        (40960, 7, b"0100"),
        (40961, 3, (65535,)),  # FlashpixVersion, uncalibrated ColorSpace
        (40962, 4, (width,)),
        (40963, 4, (height,)),
    ]
    if lens:
        exif.append((42036, 2, _ascii(lens)))
    if focus is not None:
        exif.append((37382, 5, (_tiff_rational(focus, "focus"),)))  # SubjectDistance, m

    with BytesIO() as stream:
        stream.write(struct.pack("<2sHI", b"II", 42, 8))
        positions = _write_ifd(stream, tags)
        exif_offset = stream.tell()
        _write_ifd(stream, exif)
        strip_offset = stream.tell()
        for tag, offset in ((34665, exif_offset), (273, strip_offset)):
            stream.seek(positions[tag])
            stream.write(struct.pack("<I", offset))
        stream.seek(strip_offset)
        stream.write(memoryview(np.ascontiguousarray(sites, dtype="<u2")))
        return stream.getvalue()
