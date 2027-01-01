"""Synthetic fixtures for the pre-RDD 54 ARRIRAW paths."""

import io
import json
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import numpy as np
import OpenEXR

from . import develop, inputs, legacy, mxf, pipeline, sensor
from .test_hde import _header, _raw, _row
from .test_sensor import _klv, _tag

SITES = np.array(
    [
        [0, 1, 255, 256, 257, 511, 1023, 1024],
        [1025, 1535, 1536, 2048, 2730, 3072, 4094, 4095],
    ],
    dtype=np.uint16,
)


def word_packed(codes):
    # Reference encoder works on the bit string, independent of the word unpacker.
    bits = "".join(f"{n:012b}" for n in codes.reshape(-1, 2)[:, ::-1].ravel())
    return b"".join(
        int(bits[i : i + 32], 2).to_bytes(4, "little") for i in range(0, len(bits), 32)
    )


def lsb(codes):
    return sum(int(v) << (12 * i) for i, v in enumerate(codes.ravel())).to_bytes(
        codes.size * 3 // 2, "little"
    )


def image_header(fmt="ARI", cfa=b"GBRG", size=24, offset=4096):
    b = bytearray(b"\xff" * 4096)
    struct.pack_into(
        "<4s8I",
        b,
        0,
        b"CDXA" if fmt == "ARX" else b"ARRI",
        0x78563412,
        4096,
        3,
        60 if fmt == "ARI" else 68,
        8,
        2,
        {"ARI": 1, "ARX": 6, "MXF": 66}[fmt],
        1,
    )
    struct.pack_into("<10I", b, 36, 1, 0, 6, 2, 0, 0, 8, 2, offset, size)
    struct.pack_into("<3I4f3I", b, 84, 252, 5, 3200, 2.0, 1.1, 1, 2.25, 0, 400, 256)
    b[316:320] = cfa
    struct.pack_into("<II", b, 352, 432, 2 if fmt == "ARI" else 9)
    b[736:748] = b"AlexaSXT_1.0"
    b[1024:1031] = b"PRIVATE"
    return bytes(b)


def replace(data, offset, value):
    raw = struct.pack("<I", value) if isinstance(value, int) else value
    return data[:offset] + raw + data[offset + len(raw) :]


def mini(*frames, width=8, depth=12, coding=mxf.MINI_CODING, extra=b"", tail=32):
    def field(tag, val):
        return _tag(tag, struct.pack(">I", val))

    desc = (
        field(0x3203, width)
        + field(0x3202, 2)
        + field(0x3213, 44)
        + field(0x3214, tail)
    )
    desc += field(0x3301, depth) + _tag(0x3201, coding)
    primer = struct.pack(">IIH16s", 1, 18, 0x8016, mxf.MINI_HEADER)
    h = image_header("MXF", b"RGGB", 0xFFFFFFFF, 0xFFFFFFFF)
    h = replace(h, 356, 4)
    padding = b"\x80\x17\x81\x01\x00"
    meta = padding + b"\x80\x16\x83\x00\x10\x00" + h + padding + extra
    return (
        _klv(mxf.PRIMER, primer)
        + _klv(mxf.MINI_DESCRIPTOR, desc)
        + _klv(mxf.MINI_METADATA, meta)
        + b"".join(
            _klv(mxf.MINI_PICTURE, b"A" * 44 + lsb(frame) + b"B" * 32)
            for frame in frames
        )
    )


def arx():
    payload = _header(8, 2, ids=b"????", bits=12)
    for i in range(4):
        payload += _row(i, _raw(list(SITES[i // 2, i % 2 :: 2]) + [0] * 12, bits=12))
    wrapped = struct.pack(">4s5I", b"HXAR", 16, 0, 66, 1, 0) + payload
    return (
        image_header("ARX", b"GRBG", len(wrapped)) + wrapped + b"external calibration"
    )


class TestLegacy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ari = self.root / "trial.009.ARI"
        self.data = (
            image_header(offset=4100)
            + b"skip"
            + word_packed(SITES)
            + b"trailing metadata"
        )
        self.ari.write_bytes(self.data)

    def test_ari_word_order_offset_and_signed_response(self):
        codes, info = inputs.read(self.ari)
        np.testing.assert_array_equal(codes, SITES)
        self.assertEqual(info["cfa"], "GBRG")
        self.assertEqual(info["active_area"], [1, 0, 6, 2])
        self.assertNotIn("PRIVATE", json.dumps(info))
        self.assertNotIn("trial", json.dumps(info))
        dev = pipeline.Developer(codes, info)
        direct = pipeline.defaults(info)
        manual = pipeline.defaults(info, "manual")
        self.assertEqual((direct["ei"], manual["ei"]), (400, 800))
        np.testing.assert_allclose(direct["wb"], [1.1, 1, 2.25])
        self.assertEqual(manual["wb"], [1] * 3)
        self.assertIn("matrix", direct["bypass"])
        self.assertAlmostEqual(direct["scale"], 65535 / 36)
        lin = dev.stage(manual, "linear")
        self.assertEqual((lin[0, 7], lin[1, 0], lin[1, 7]), (1024, 1026, 65503))
        np.testing.assert_array_equal(dev.stage(manual, "black"), lin - 256)
        self.assertEqual(dev.stage(manual, "reconstruct")[0, 1, 2], -255)
        self.assertAlmostEqual(
            float(dev.stage(direct, "expose")[0, 1, 2]),
            -255 * 2.25 * 18 / 65535,
            places=6,
        )

    def test_picked_grey_survives_as_shot_ei_and_exposure_bypass(self):
        _, info = inputs.read(self.ari)
        codes = np.tile(np.array([[616, 436], [496, 616]], "u2"), (8, 8))
        engine = pipeline.Developer(codes, {**info, "width": 16, "height": 16})
        for ei, bypass, trim, target in (
            (400, False, 0, 0.18),
            (1600, False, 0, 0.18),
            (400, True, 0, 0.18),
            (400, False, 1, 0.36),
        ):
            settings = pipeline.defaults({**info, "ei": ei})
            settings["ev"] = trim
            if bypass:
                settings["bypass"].append("expose")
            settings.update(develop.neutral_patch(engine, settings, [0.5, 0.5]))
            self.assertEqual(settings["ei"], ei)
            np.testing.assert_allclose(
                engine.stage(settings, "expose"), target, atol=1e-6
            )

    def test_xt_before_layout_extension_uses_documented_phase(self):
        data = replace(replace(self.data, 84, 224), 316, b"\xff" * 4)
        self.ari.write_bytes(replace(data, 120, 0xFFFFFFFF))
        _, info = inputs.read(self.ari)
        self.assertEqual((info["cfa"], info["black_al"]), ("GRBG", 256))

    def test_every_code_survives_both_packings(self):
        expected = np.arange(4096, dtype=np.uint16).reshape(32, 128)
        for fmt, encode in (("ARI", word_packed), ("MXF", lsb)):
            info = {"container": fmt, "width": 128, "height": 32}
            actual = legacy.unpack(encode(expected), info)
            np.testing.assert_array_equal(actual, expected)

    def test_mini_descriptor_primer_and_padding(self):
        path = self.root / "test.mxf"
        path.write_bytes(mini(SITES[::-1], SITES))
        codes, info = inputs.read(path, 1)
        np.testing.assert_array_equal(codes, SITES)
        self.assertEqual((info["cfa"], info["frame"]), ("RGGB", 1))
        with self.assertRaises(ValueError):
            inputs.read(path, 2)
        with self.assertRaises(ValueError):
            inputs.read(path, order="rdd54")

    def test_mini_descriptor_and_metadata_fail_closed(self):
        for bad in (
            mini(SITES, width=16),
            mini(SITES, depth=13),
            mini(SITES, tail=0),
            mini(SITES, coding=mxf.PACKED13),
            mini(SITES).replace(
                mxf.MINI_PICTURE, mxf.PICTURE + bytes.fromhex("011700")
            ),
            mini(SITES, extra=b"\x80\x16\x00"),
            mini(SITES, extra=b"\x80\x17\x80"),
            mini(SITES, extra=b"\x80\x17\x01"),
            mini(SITES).replace(mxf.MINI_HEADER, bytes(16)),
            mini(SITES)[:-1],
        ):
            with self.assertRaises(ValueError):
                sensor.read_stream(io.BytesIO(bad))

    def test_arx_and_packed_mxf_agree_on_codes_and_linear_counts(self):
        path = self.root / "HDE.arx"
        path.write_bytes(arx())
        a, ai = inputs.read(path)
        # Match Mini LF header, rather than the original Mini's RGGB.
        data = mini(SITES).replace(b"RGGB", b"GRBG")
        data = replace(data, data.index(b"ARRI") + 356, 9)
        b, bi = sensor.read_stream(io.BytesIO(data))
        np.testing.assert_array_equal(a, SITES)
        np.testing.assert_array_equal(a, b)
        inputs.check_recipe(ai, bi)
        np.testing.assert_array_equal(
            pipeline.Developer(a, ai).linear, pipeline.Developer(b, bi).linear
        )
        self.assertEqual(ai["coding"], "hde12")

    def test_reject_bad_envelopes_before_expansion(self):
        for offset, value in (
            (0, b"CDXA"),
            (4, 0),
            (8, 512),
            (12, 4),
            (20, 16384),
            (24, 3),
            (28, 66),
            (32, 2),
            (36, 7),
            (68, 300),
            (68, 0xFFFFFFFF),
            (72, 20),
            (84, 24),
            (100, b"\xff" * 4),
            (112, 1),
            (120, 0),
            (316, b"RGBW"),
            (356, 12345),
        ):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.ari.write_bytes(replace(self.data, offset, value))
                inputs.read(self.ari)
        path = self.root / "x.arx"
        for data in (
            arx()[:50],
            arx()[:4120],
            replace(arx(), 4096, b"ABCD"),
            replace(arx(), 72, 50000000),
            replace(arx(), 4120 + 22, b"\x0d"),
            replace(arx(), 4120, b"HDE1"),
        ):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                inputs.read(path)

    def test_numbered_ari_arx_and_mixed_folders(self):
        second = self.root / "trial.12.ari"
        second.write_bytes(image_header() + word_packed(SITES[::-1]))
        pixels, info = inputs.read(self.root, 1)
        np.testing.assert_array_equal(pixels, SITES[::-1])
        self.assertEqual((info["frames"], info["sequence_number"]), (2, 12))
        self.assertEqual((info["sequence_missing"], info["sequence_offset"]), (2, 3))
        with self.assertRaises(ValueError):
            inputs.read(second, 1)
        hde = self.root / "trial.11.ARX"
        hde.write_bytes(arx())
        with self.assertRaises(ValueError):
            inputs.read(self.root)
        self.ari.unlink()
        second.unlink()
        codes, info = inputs.read(self.root)
        np.testing.assert_array_equal(codes, SITES)
        self.assertEqual(info["sequence_number"], 11)
        with self.assertRaises(ValueError):
            inputs.check_recipe(dict(info, sequence_number=12), info)

    def test_35_transforms_unavailable_and_recipes_guarded(self):
        sites, info = inputs.read(self.ari)
        for mode in ("arri", "spektrafilm"):
            with self.assertRaises(ValueError):
                pipeline.defaults(info, mode)
        with self.assertRaises(ValueError):
            pipeline.validate_source(info, dict(pipeline.defaults(info), output="log"))
        with self.assertRaises(ValueError):
            pipeline.Developer(sites, info, reveal=object())
        for other in (
            {"coding": "packed13"},
            dict(info, cfa="GRBG"),
            dict(info, sensor="Other"),
        ):
            with self.assertRaises(ValueError):
                inputs.check_recipe(info, other)

    def test_export_replays_override_and_rejects_foreign_source(self):
        def run(path, dest, *args):
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "develop",
                        str(path),
                        "--stage",
                        "linear",
                        "--export",
                        str(dest),
                        *args,
                    ],
                ),
                patch("builtins.print"),
            ):
                develop.main()

        out = self.root / "one"
        run(self.ari, out, "--cfa", "RGGB")
        recipe = out / "recipe.json"
        replay = self.root / "two"
        run(self.ari, replay, "--recipe", str(recipe))
        self.assertEqual(
            json.loads((replay / "recipe.json").read_text())["metadata"]["cfa"], "RGGB"
        )
        with OpenEXR.File(str(replay / "linear.exr")) as image:
            values = next(iter(image.channels().values())).pixels
            self.assertEqual(values[1, 7], 65503)
        with (
            patch.object(inputs.stills, "read") as reader,
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            run("foreign.dng", self.root / "wrong", "--recipe", str(recipe))
        reader.assert_not_called()
