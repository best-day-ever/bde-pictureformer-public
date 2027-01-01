"""Bound the decoded frames and rendered previews of one local viewer session."""

from __future__ import annotations

import os
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from sys import getsizeof
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .pipeline import Developer


def _layout(frame: Developer) -> dict:
    height, width = frame.codes.shape[:2]
    return {
        "coding": frame.info.get("coding"),
        "CFA": frame.info.get("cfa"),
        "resolution": (
            frame.codes.shape,
            frame.info.get("width", width),
            frame.info.get("height", height),
        ),
        "format": frame.info.get("format"),
        "OCIO working space": frame.ocio.working if frame.ocio is not None else None,
    }


def _frame_bytes(frame: Developer, seen: set[int]) -> int:
    arrays = [frame.codes, frame._linear, frame.dark, frame.flat, frame.resolve]
    if frame._cache is not None:
        arrays.append(frame._cache[1])
    size = 0
    for array in arrays:
        if array is None:
            continue
        # A cropped view can retain an allocation larger than its own nbytes.
        while isinstance(array.base, np.ndarray):
            array = array.base
        owner = array.base if array.base is not None else array
        while isinstance(owner, memoryview):
            owner = owner.obj
        if id(owner) not in seen:
            seen.add(id(owner))
            try:
                size += memoryview(owner).nbytes
            except TypeError:
                size += array.nbytes
    return size


def recommended_mb(raw_bytes: int, count: int) -> int:
    """Aim for four seconds at 24 fps. Leave most of unified memory for other apps."""
    try:
        physical = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):
        return 1024
    ceiling = min(16384, max(1024, physical // (5 * 1024**3) * 1024))
    per_frame = raw_bytes / 1024**2 + 16
    return min(
        ceiling,
        max(1024, int(np.ceil(min(count, 96) * per_frame / 0.85 / 1024)) * 1024),
    )


@dataclass(frozen=True)
class Reconstruction:
    """A signed pre-WB RGB overview. Never passed to source or export operations."""

    info: dict
    shape: tuple[int, int]
    key: tuple
    pixels: np.ndarray


class Cache:
    """Use from the viewer's request thread with one immutable source layout."""

    def __init__(
        self,
        initial: Developer,
        load: Callable[[int], Developer] | None = None,
        *,
        mb: int = 1024,
    ):
        self.initial_index = initial.info.get("frame", 0)
        self.count = initial.info.get("frames", 1) if load is not None else 1
        self._load = load
        if type(self.count) is not int or self.count < 1:
            raise ValueError("Invalid frame count")
        self._validate_index(self.initial_index)
        self._layout = _layout(initial)
        self._frames = OrderedDict([(self.initial_index, initial)])
        self._previews = OrderedDict()
        self._rgb = OrderedDict()
        self._rgb_bytes = 0
        self._preview_bytes = 0
        self.resize(mb, 40)

    def resize(self, mb: int, raw_percent: int) -> None:
        if type(mb) is not int or not 16 <= mb <= 32768:
            raise ValueError("Cache size must be an integer from 16 to 32768 MiB")
        if type(raw_percent) is not int or not 10 <= raw_percent <= 95:
            raise ValueError("RAW share must be an integer from 10 to 95 percent")
        total = mb * 1024**2
        self._preview_budget = total * (100 - raw_percent) // 100
        self._frame_budget = total - self._preview_budget
        while self._preview_bytes > self._preview_budget:
            _, (_, _, removed) = self._previews.popitem(last=False)
            self._preview_bytes -= removed
        self._trim_frames()

    def resident(self) -> list[int]:
        return sorted(self._frames)

    def reconstructed(self, key: tuple) -> list[int]:
        return sorted(i for i, record in self._rgb.items() if record.key == key)

    def _validate_index(self, index: int) -> None:
        if type(index) is not int or index < 0:
            raise ValueError("Frame index must be a nonnegative integer")
        if self._load is None:
            if index != self.initial_index:
                raise ValueError(f"Only frame {self.initial_index} is available")
        elif index >= self.count:
            raise ValueError(f"Frame index outside 0–{self.count - 1}")

    def _trim_frames(self) -> int:
        seen = set()
        # A long loop may exceed the full RAW budget. Preserve signed RGB from
        # evicted frames for downstream edits, using at most half the frame pool.
        sizes = [_frame_bytes(f, seen) for f in reversed(self._frames.values())]
        size = sum(sizes)
        limit = self._frame_budget
        while len(sizes) > 1 and size + min(self._rgb_bytes, limit // 2) > limit:
            index, frame = self._frames.popitem(last=False)
            size -= sizes.pop()
            if frame._cache is not None and frame._cache[0][:1] == ("Metal",):
                key, pixels = frame._cache
                self._rgb[index] = Reconstruction(
                    frame.info, frame.codes.shape, key, pixels
                )
                self._rgb_bytes += pixels.nbytes
        while self._rgb and self._rgb_bytes > min(limit - size, limit // 2):
            _, old = self._rgb.popitem(last=False)
            self._rgb_bytes -= old.pixels.nbytes
        return size + self._rgb_bytes

    def fresh(self, index: int) -> Developer:
        self._validate_index(index)
        if self._load is None:
            raise ValueError("Streaming requires an indexed source")
        frame = self._load(index)
        number = frame.info.get("frame")
        if type(number) is not int or number != index:
            raise ValueError("Decoder returned an unexpected frame index")
        for name, value in _layout(frame).items():
            if value != self._layout[name]:
                raise ValueError(f"Frame {index} has a different {name}")
        return frame

    def frame(self, index: int) -> Developer:
        self._validate_index(index)
        frame = self._frames.get(index)
        if frame is None:
            frame = self.fresh(index)
            old = self._rgb.pop(index, None)
            if old is not None:
                self._rgb_bytes -= old.pixels.nbytes
            self._frames[index] = frame
        self._frames.move_to_end(index)
        self._trim_frames()
        return frame

    def preview(
        self,
        index: int,
        key: str,
        render: Callable[[Developer], tuple[bytes, dict[str, str]]],
        *,
        warm: tuple | None = None,
        reuse: Callable[[Reconstruction], tuple[bytes, dict[str, str]] | None]
        | None = None,
    ) -> tuple[bytes, dict[str, str], bool]:
        self._validate_index(index)
        if type(key) is not str:
            raise ValueError("Preview key must be a string")
        entry = (index, key)
        if entry in self._previews:
            if (
                warm is None
                or index in self._frames
                or (index in self._rgb and self._rgb[index].key == warm)
            ):
                self._previews.move_to_end(entry)
                data, headers, _ = self._previews[entry]
                return data, headers.copy(), True
            # A bitmap hit alone cannot satisfy a request for editable frames.
            _, _, removed = self._previews.pop(entry)
            self._preview_bytes -= removed

        result = (
            reuse(self._rgb[index])
            if reuse is not None and index in self._rgb
            else None
        )
        if result is not None:
            self._rgb.move_to_end(index)
            data, headers = result
        else:
            frame = self.frame(index)
            try:
                data, headers = render(frame)
            finally:
                # A render can grow the frame's linear or reconstruction buffers.
                self._trim_frames()
        stored_headers = dict(headers)
        size = (
            getsizeof(entry)
            + getsizeof(key)
            + getsizeof(data)
            + getsizeof(stored_headers)
            + sum(getsizeof(k) + getsizeof(v) for k, v in stored_headers.items())
        )
        if size <= self._preview_budget:
            while self._preview_bytes + size > self._preview_budget:
                _, (_, _, removed) = self._previews.popitem(last=False)
                self._preview_bytes -= removed
            self._previews[entry] = (data, stored_headers, size)
            self._preview_bytes += size
        return data, headers, False

    def indices(self, key: str) -> list[int]:
        return sorted(
            index for index, cached_key in self._previews if cached_key == key
        )

    def clear(self) -> None:
        self._previews.clear()
        self._rgb.clear()
        self._rgb_bytes = 0
        self._preview_bytes = 0
        if self._load is None:
            initial = self._frames[self.initial_index]
            initial._linear = None
            initial._cache = None
        else:
            self._frames.clear()

    def stats(self) -> dict[str, int]:
        frame_bytes = self._trim_frames()
        return {
            "preview_bytes": self._preview_bytes,
            "frame_bytes": frame_bytes,
            "rgb_bytes": self._rgb_bytes,
            "previews": len(self._previews),
            "frames": len(self._frames),
            "preview_budget": self._preview_budget,
            "frame_budget": self._frame_budget,
        }


class Stream:
    """One decode in flight. A seek drops speculative work. No LRU reads or writes."""

    def __init__(self, cache, initializer=None):
        self.cache = cache
        self.initializer = initializer
        self.worker = None
        self.pending = None

    def frame(self, index, following=None):
        self.cache._validate_index(index)
        if following is not None:
            self.cache._validate_index(following)
        if self.worker is None:
            self.worker = ThreadPoolExecutor(
                max_workers=1, initializer=self.initializer
            )
        pending, self.pending = self.pending, None
        if pending and pending[0] == index:
            frame = pending[1].result()
        else:
            if pending:
                pending[1].cancel()
            frame = self.worker.submit(self.cache.fresh, index).result()
        if following is not None and following != index:
            self.pending = (following, self.worker.submit(self.cache.fresh, following))
        return frame

    def close(self):
        self.pending = None
        if self.worker:
            self.worker.shutdown(cancel_futures=True)
            self.worker = None
