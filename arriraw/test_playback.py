"""Synthetic frame and preview checks for the local playback cache."""

import json
import unittest
import weakref
from types import SimpleNamespace

import numpy as np

from .pipeline import Developer
from .playback import Cache, Stream


def developer(index=0, codes=None, **metadata):
    if codes is None:
        codes = np.zeros((8, 8), dtype=np.uint16)
    return Developer(
        codes,
        {
            "frame": index,
            "frames": 5,
            "coding": "bayer",
            "cfa": "RGGB",
            "format": "DNG",
            **metadata,
        },
    )


class StreamChecks(unittest.TestCase):
    def test_consumes_one_fresh_frame_per_request_even_on_replay(self):
        reads = []

        def load(i):
            reads.append(i)
            return developer(i)

        cache = Cache(developer(), load)
        before = cache.stats()
        stream = Stream(cache)
        self.addCleanup(stream.close)
        for i, j in [(0, 1), (1, 2), (2, 0), (0, None)]:
            self.assertEqual(stream.frame(i, j).info["frame"], i)
        self.assertEqual(reads, [0, 1, 2, 0])
        self.assertEqual(cache.stats(), before)
        stream.close()
        self.assertEqual(stream.frame(3).info["frame"], 3)

    def test_validate_ahead_and_propagate_decoder_errors_only_when_consumed(self):
        def load(i):
            return developer(i, cfa="GBRG" if i == 2 else "RGGB")

        stream = Stream(Cache(developer(), load))
        self.addCleanup(stream.close)
        for bad in (False, -1, 5, 1.0, "2"):
            with self.assertRaises(ValueError):
                stream.frame(0, bad)
        self.assertEqual(stream.frame(1, 2).info["frame"], 1)
        self.assertEqual(stream.frame(4, 2).info["frame"], 4)
        with self.assertRaisesRegex(ValueError, "CFA"):
            stream.frame(2)
        self.assertEqual(stream.frame(3).info["frame"], 3)


class CacheChecks(unittest.TestCase):
    def test_indices_are_exact_and_a_still_keeps_its_original_index(self):
        initial = developer(3)
        cache = Cache(initial)
        self.assertEqual((cache.initial_index, cache.count), (3, 1))
        self.assertIs(cache.frame(3), initial)
        for invalid in (None, False, True, 0, 4, 3.0, "3", np.int64(3), -1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                cache.preview(invalid, "a", self.fail)
        del initial.info["frame"]
        self.assertIs(Cache(initial).frame(0), initial)

    def test_configured_budgets_are_validated(self):
        for mb in (None, False, 15, 16.0, "16", 32769):
            with self.subTest(mb=mb), self.assertRaises(ValueError):
                Cache(developer(), mb=mb)
        stats = Cache(developer(), mb=16).stats()
        self.assertEqual(stats["frame_budget"] + stats["preview_budget"], 16 * 1024**2)
        self.assertEqual(json.loads(json.dumps(stats)), stats)

    def test_resize_preserves_warm_raw_frames_and_evicts_on_shrink(self):
        def load(i):
            return developer(i, np.zeros((1024, 2048), dtype=np.uint16))

        cache = Cache(load(0), load, mb=64)
        for i in range(3):
            cache.preview(i, "A", lambda _: (bytes(3 * 1024**2), {}))
        cache.resize(16, 85)
        self.assertEqual(cache.resident(), [0, 1, 2])
        self.assertEqual(cache.indices("A"), [])
        cache.resize(16, 40)
        self.assertEqual(cache.resident(), [2])
        before = cache.stats()
        for mb, pct in [(16, 5), (16, 100), (16, False), (16, 55.0), (32769, 80)]:
            with self.assertRaises(ValueError):
                cache.resize(mb, pct)
            self.assertEqual(cache.stats(), before)

    def test_decoded_frames_use_lru_and_evicted_frames_are_loaded_again(self):
        reads = []

        def load(index):
            reads.append(index)
            return developer(index, np.zeros((1024, 1024), dtype=np.uint16))

        first = load(2)
        cache = Cache(first, load, mb=16)
        self.assertIs(cache.frame(2), first)
        cache.frame(1)
        cache.frame(3)
        cache.frame(2)
        cache.frame(4)
        cache.frame(2)
        cache.frame(1)
        self.assertEqual(reads, [2, 1, 3, 4, 1])
        self.assertEqual(cache.stats()["frames"], 3)
        for invalid in (-1, True, 5):
            with self.assertRaises(ValueError):
                cache.frame(invalid)
        self.assertEqual(reads, [2, 1, 3, 4, 1])

    def test_loader_rejects_mismatched_frames_and_recovers(self):
        initial = developer(0)
        initial.ocio = SimpleNamespace(working="ACEScg")
        for changes, expected in (
            ({"index": 2}, "index"),
            ({"index": True}, "index"),
            ({"coding": "packed13"}, "coding"),
            ({"cfa": "GBRG"}, "CFA"),
            ({"codes": np.zeros((4, 16), dtype=np.uint16)}, "resolution"),
            ({"width": 10}, "resolution"),
            ({"format": "CINE"}, "format"),
            ({"working": "ACES2065-1"}, "OCIO working space"),
            ({"working": None}, "OCIO working space"),
        ):
            with self.subTest(changes=list(changes)):
                args = {"index": 1, **changes}
                working = args.pop("working", "ACEScg")
                bad = developer(**args)
                bad.ocio = SimpleNamespace(working=working) if working else None
                good = developer(1)
                good.ocio = initial.ocio
                results = iter([bad, good])
                cache = Cache(initial, lambda _, results=results: next(results), mb=16)
                with self.assertRaisesRegex(ValueError, expected):
                    cache.frame(1)
                self.assertEqual(cache.stats()["frames"], 1)
                self.assertIs(cache.frame(1), good)

    def test_preview_hit_reuses_headers_without_loading_decoded_frame(self):
        reads, renders = [], []

        def load(index):
            reads.append(index)
            return developer(index, np.zeros((2048, 2048), dtype=np.uint16))

        def render(frame):
            index = frame.info["frame"]
            renders.append(index)
            return bytes([index]), {"X-Frame": str(index)}

        initial = load(0)
        initial_ref = weakref.ref(initial)
        cache = Cache(initial, load, mb=16)
        del initial
        data, headers, hit = cache.preview(0, "a", render)
        self.assertEqual((data, headers, hit), (b"\0", {"X-Frame": "0"}, False))
        headers["X-Frame"] = "changed"
        cache.preview(1, "a", render)
        self.assertEqual(cache.stats()["frames"], 1)
        self.assertIsNone(initial_ref())
        self.assertEqual(
            cache.preview(0, "a", self.fail), (data, {"X-Frame": "0"}, True)
        )
        self.assertEqual((reads, renders), ([0, 1], [0, 1]))
        self.assertEqual(cache.preview(0, "b", render)[2], False)
        self.assertEqual((reads, renders), ([0, 1, 0], [0, 1, 0]))

    def test_preview_lru_skips_oversized_results_and_reports_resident_indices(self):
        cache = Cache(developer(), developer, mb=16)
        payload = bytes(4 * 1024**2)

        def render(_):
            return payload, {}

        cache.preview(2, "view", render)
        cache.preview(0, "view", render)
        self.assertEqual(cache.indices("view"), [0, 2])
        self.assertTrue(cache.preview(2, "view", self.fail)[2])
        cache.preview(1, "view", render)
        self.assertEqual(cache.indices("view"), [1, 2])
        self.assertLessEqual(
            cache.stats()["preview_bytes"], cache.stats()["preview_budget"]
        )

        def oversized(_):
            return bytes(cache.stats()["preview_budget"] + 1), {}

        for _ in range(2):
            self.assertFalse(cache.preview(3, "view", oversized)[2])
        self.assertEqual(cache.indices("view"), [1, 2])
        self.assertEqual(cache.indices("different"), [])

    def test_decoded_accounting_counts_shared_backing_once(self):
        owner = np.zeros((16, 16), dtype=np.uint16)
        initial = developer(0, owner[::2, ::2])
        initial._cache = ("test", owner[1::2, 1::2])
        cache = Cache(initial, lambda index: developer(index, owner[:8, :8]), mb=16)
        cache.frame(1)
        self.assertEqual(cache.stats()["frame_bytes"], owner.nbytes)
        self.assertEqual(cache.stats()["frames"], 2)

    def test_render_growth_trims_decoded_frames_even_when_render_fails(self):
        def load(index):
            return developer(index, np.zeros((1024, 1024), dtype=np.uint16))

        for fail in (True, False):
            with self.subTest(fail=fail):
                active = load(2)
                cache = Cache(active, load, mb=16)
                cache.frame(0)
                cache.frame(1)

                def render(frame, fail=fail):
                    frame._cache = (
                        "test",
                        np.zeros(frame.codes.shape, dtype=np.float32),
                    )
                    if fail:
                        raise RuntimeError("could not render")
                    return b"preview", {}

                if fail:
                    with self.assertRaisesRegex(RuntimeError, "could not render"):
                        cache.preview(2, "view", render)
                else:
                    cache.preview(2, "view", render)
                self.assertEqual(cache.stats()["frames"], 1)
                self.assertEqual(cache.stats()["frame_bytes"], 6 * 1024**2)
                self.assertEqual(cache.indices("view"), [] if fail else [2])
                self.assertIs(cache.frame(2), active)

    def test_clear_releases_decoded_frames_but_preserves_a_nonreloadable_still(self):
        initial = developer(3)
        initial._linear = np.zeros(initial.codes.shape, dtype=np.float32)
        initial._cache = ("test", initial._linear)
        cache = Cache(initial, mb=16)
        cache.preview(3, "a", lambda _: (b"preview", {}))
        cache.clear()
        self.assertIs(cache.frame(3), initial)
        self.assertEqual(cache.stats()["frame_bytes"], initial.codes.nbytes)
        self.assertEqual(cache.stats()["preview_bytes"], 0)

        cache = Cache(initial, developer, mb=16)
        cache.frame(1)
        cache.preview(3, "a", lambda _: (b"preview", {}))
        cache.clear()
        self.assertEqual((cache.stats()["frames"], cache.stats()["previews"]), (0, 0))
        self.assertIsNot(cache.frame(3), initial)
