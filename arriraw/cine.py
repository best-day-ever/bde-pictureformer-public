"""Read stored photosite codes from one colour Phantom CINE v1 P10 frame."""

import operator
import struct

import numpy as np

_FILE_HEADER = struct.Struct("<2sHHHiIiIIII8x")
_BITMAP_HEADER = struct.Struct("<IiiHHII16x")
_IMAGE_OFFSET = struct.Struct("<Q")
_UINT32 = struct.Struct("<I")
_SETUP_MARK = struct.Struct("<2sH")
_SETUP_MARK_OFFSET = 140
_SETUP_REQUIRED = 5740  # Through WhiteLevel, the last field the reader uses.
_MAX_PIXELS = 50_000_000
_MAX_FRAMES = 10_000_000
_CFA_LAYOUTS = {3: "GBRG", 4: "RGGB"}


def _integer(value, name):
    if not isinstance(value, (bool, np.bool_)):
        try:
            return operator.index(value)
        except TypeError:
            pass
    raise ValueError(f"CINE {name} must be an integer")


def _payload_size(width, height):
    if width <= 0 or width % 4 or height <= 0 or height % 2:
        raise ValueError(
            "CINE P10 needs positive dimensions, width divisible by 4 and even height"
        )
    pixels = width * height
    if pixels > _MAX_PIXELS:
        raise ValueError(f"CINE dimensions exceed the {_MAX_PIXELS:,}-pixel limit")
    return pixels * 5 // 4


def unpack10(payload: bytes, width: int, height: int) -> np.ndarray:
    """Unpack four successive 10-bit codes from every five bytes, MSB first."""
    width = _integer(width, "width")
    height = _integer(height, "height")
    expected = _payload_size(width, height)
    if len(payload) != expected:
        raise ValueError(
            f"CINE P10 needs {expected} payload bytes, found {len(payload)}"
        )

    packed = np.frombuffer(payload, dtype=np.uint8).reshape(-1, 5)
    codes = np.empty((packed.shape[0], 4), dtype=np.uint16)
    codes[:, 0] = np.left_shift(packed[:, 0], 2, dtype=np.uint16) | (packed[:, 1] >> 6)
    codes[:, 1] = np.left_shift(packed[:, 1] & 63, 4, dtype=np.uint16) | (
        packed[:, 2] >> 4
    )
    codes[:, 2] = np.left_shift(packed[:, 2] & 15, 6, dtype=np.uint16) | (
        packed[:, 3] >> 2
    )
    codes[:, 3] = np.left_shift(packed[:, 3] & 3, 8, dtype=np.uint16) | packed[:, 4]
    return codes.reshape(height, width)


def _read(source, offset, length, section):
    source.seek(offset)
    data = source.read(length)
    if len(data) != length:
        raise ValueError(f"Truncated CINE {section}")
    return data


def _read_bitmap(source, offset):
    size, width, height, planes, bits, compression, image_size = _BITMAP_HEADER.unpack(
        _read(source, offset, _BITMAP_HEADER.size, "bitmap header")
    )
    if (size, planes, bits, compression) != (_BITMAP_HEADER.size, 1, 16, 256):
        raise ValueError("Unsupported CINE bitmap header for P10")
    expected = _payload_size(width, height)
    if image_size != expected:
        raise ValueError(
            f"CINE bitmap image size differs from the {expected}-byte P10 payload"
        )
    return width, height, expected


def _read_setup(source, offset, table_offset):
    marker, size = _SETUP_MARK.unpack(
        _read(source, offset + _SETUP_MARK_OFFSET, _SETUP_MARK.size, "SETUP marker")
    )
    if marker != b"ST":
        raise ValueError("Invalid CINE SETUP marker")
    if not _SETUP_REQUIRED <= size <= table_offset - offset:
        raise ValueError(
            "CINE SETUP length is too short or overlaps the image offset table"
        )

    fields = _read(source, offset, _SETUP_REQUIRED, "SETUP")
    (capture_fps,) = _UINT32.unpack_from(fields, 768)
    (cfa,) = _UINT32.unpack_from(fields, 808)
    (real_bpp,) = _UINT32.unpack_from(fields, 896)
    (shutter_ns,) = _UINT32.unpack_from(fields, 1568)
    black_code, white_code = struct.unpack_from("<ii", fields, 5732)
    if cfa not in _CFA_LAYOUTS:
        raise ValueError(f"Unsupported CINE colour filter array {cfa}")
    if real_bpp != 10:
        raise ValueError(f"Unsupported CINE P10 bit depth {real_bpp}")
    if not 0 <= black_code < white_code <= 1023:
        raise ValueError("CINE P10 requires 0 <= black code < white code <= 1023")
    return {
        "cfa": _CFA_LAYOUTS[cfa],
        "capture_fps": capture_fps,
        "shutter_ns": shutter_ns,
        "black_code": black_code,
        "white_code": white_code,
    }


def _read_payload(source, table_offset, frame, frame_count, file_size, payload_size):
    # Read only this entry and its immediate neighbours. Each record must have
    # room for at least the two size fields and the expected pixel data.
    table_end = table_offset + frame_count * _IMAGE_OFFSET.size
    before = max(0, frame - 1)
    after = min(frame_count, frame + 2)
    offsets = _read(
        source,
        table_offset + before * _IMAGE_OFFSET.size,
        (after - before) * _IMAGE_OFFSET.size,
        "image offset table",
    )
    minimum_size = 8 + payload_size
    (start,) = _IMAGE_OFFSET.unpack_from(offsets, (frame - before) * _IMAGE_OFFSET.size)
    if frame > 0:
        (previous,) = _IMAGE_OFFSET.unpack_from(offsets)
        if not table_end <= previous <= start - minimum_size:
            raise ValueError("Invalid previous CINE frame offset")
    end = file_size
    if frame + 1 < frame_count:
        (end,) = _IMAGE_OFFSET.unpack_from(offsets, len(offsets) - _IMAGE_OFFSET.size)
        if end > file_size - minimum_size:
            raise ValueError("Invalid next CINE frame offset")
    if not table_end <= start <= end - minimum_size:
        raise ValueError("Invalid CINE frame offset or truncated frame record")

    (annotation_size,) = _UINT32.unpack(_read(source, start, 4, "annotation size"))
    if not 8 <= annotation_size <= end - start - payload_size:
        raise ValueError("Invalid CINE frame annotation size")
    data_offset = start + annotation_size
    (image_size,) = _UINT32.unpack(
        _read(source, data_offset - 4, 4, "frame image size")
    )
    if image_size != payload_size:
        raise ValueError(
            f"CINE frame image size differs from the {payload_size}-byte P10 payload"
        )
    return _read(source, data_offset, payload_size, "P10 data")


def read_frame(
    path, frame: int = 0, *, header_only=False
) -> tuple[np.ndarray | None, dict]:
    """Return a top-down P10 mosaic and capture metadata for a zero-based frame."""
    frame = _integer(frame, "frame index")
    with open(path, "rb") as source:
        file_size = source.seek(0, 2)
        (
            magic,
            header_size,
            compression,
            version,
            _first_movie_image,
            _total_image_count,
            first_image_no,
            frame_count,
            bitmap_offset,
            setup_offset,
            table_offset,
        ) = _FILE_HEADER.unpack(_read(source, 0, _FILE_HEADER.size, "file header"))
        if (magic, header_size, compression, version) != (
            b"CI",
            _FILE_HEADER.size,
            2,
            1,
        ):
            raise ValueError(
                "Expected a Phantom CINE v1 file with compression 2 (uninterpolated colour)"
            )
        if not 1 <= frame_count <= _MAX_FRAMES:
            raise ValueError(f"CINE frame count must be between 1 and {_MAX_FRAMES:,}")
        if not 0 <= frame < frame_count:
            raise ValueError(f"CINE frame index outside 0–{frame_count - 1}")
        if (
            bitmap_offset < header_size
            or bitmap_offset + _BITMAP_HEADER.size > setup_offset
            or setup_offset + _SETUP_MARK_OFFSET + _SETUP_MARK.size > table_offset
            or table_offset + frame_count * _IMAGE_OFFSET.size > file_size
        ):
            raise ValueError(
                "Invalid CINE header offsets or truncated image offset table"
            )

        width, height, payload_size = _read_bitmap(source, bitmap_offset)
        info = _read_setup(source, setup_offset, table_offset)
        payload = (
            None
            if header_only
            else _read_payload(
                source, table_offset, frame, frame_count, file_size, payload_size
            )
        )

    info.update(
        width=width,
        height=height,
        frame=frame,
        frames=frame_count,
        first_image_no=first_image_no,
    )
    return (None if header_only else unpack10(payload, width, height)), info


def read(path, frame=0):
    """Provide the original codes with black and white in expanded units."""
    from .p10 import expand

    codes, info = read_frame(path, frame)
    low, high = info["black_code"], info["white_code"]
    black, white = expand([low, high]).tolist()
    if black >= white:
        raise ValueError("Phantom black and white collapse to the same linear level")
    notes = [
        f"P10 {low}–{high} → linear {black}–{white}",
        "Unity balance. No camera matrix.",
    ]
    if np.max(codes) > high:
        notes.append("Above-white codes retained. These can mark bad sites.")
    info.update(
        coding="cine_p10",
        format="Phantom CINE",
        decoder="Independent P10",
        sensor="",
        code_max=1023,
        black_counts=[black] * 4,
        white_counts=white,
        wb_gains=[1.0, 1.0, 1.0],
        notes=notes,
    )
    return codes, info
