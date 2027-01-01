"""Run a real stdio client against the hub, without a network or camera media."""

import asyncio
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

import numpy as np

from . import inputs, pipeline


@unittest.skipUnless(
    find_spec("mcp"), "Install the hub's MCP dependency for protocol checks"
)
class Stdio(unittest.IsolatedAsyncioTestCase):
    async def test_real_client_and_directory_limits(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        media = root / "media"
        media.mkdir()
        out = root / "out"
        out.mkdir()
        frames = media / "frames"
        frames.mkdir()
        rgb = np.full((32, 64, 3), 0.25, dtype="f")
        for i in range(2):
            pipeline.float_exr(frames / f"test.{i}.exr", rgb + i, "fixture")
        outside = root / "elsewhere.exr"
        pipeline.float_exr(outside, rgb, "fixture")
        (media / "alias.exr").symlink_to(outside)
        (out / "existing").symlink_to(media, target_is_directory=True)
        args = [
            "-B",
            "-m",
            "arriraw.hub",
            "mcp",
            "--input-root",
            str(media),
            "--output-root",
            str(out),
        ]
        params = StdioServerParameters(
            command=sys.executable,
            args=args,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()

            async def call(name, fail=False, **args):
                result = await client.call_tool(name, args)
                self.assertEqual(result.isError, fail, result.content[0].text[:200])
                return result.structuredContent

            controls = await call(
                "development_controls", source="frames", options={"settings": {"ev": 1}}
            )
            self.assertEqual(controls["initial"]["options"]["ev"], 1)
            spaces = await call("ocio_catalog", config="studio")
            self.assertIn("ACEScg", spaces["spaces"])
            for key in ("../other.ocio", "/etc/config.ocio"):
                await call(
                    "convert_media",
                    True,
                    inputs=["frames"],
                    output="bad",
                    options={
                        "ocio_config": key,
                        "input_space": "ACEScg",
                        "output_space": "ACEScg",
                    },
                )
            converted = await call(
                "convert_media",
                inputs=["frames"],
                output="cg",
                options={
                    "ocio_config": "studio",
                    "input_space": "ACES2065-1",
                    "output_space": "ACEScg",
                },
            )
            self.assertEqual(converted["clips"][0]["stages"], {"ocio": [32, 64, 3]})
            np.testing.assert_allclose(
                inputs.read_rgb(out / "cg/ocio.0000000.exr"), rgb, atol=1e-6
            )
            info = await call("inspect_media", inputs=["frames"], frames="all")
            self.assertEqual(info["clips"][0]["frames"], 2)
            for path in ("alias.exr", "../elsewhere.exr", str(outside)):
                await call("inspect_media", True, inputs=[path])
            for dest in ("../escape", "existing", str(root / "outside")):
                await call("convert_media", True, inputs=["frames"], output=dest)
            await call(
                "convert_media",
                True,
                inputs=["frames"],
                output="bad",
                options={"resolve": "../elsewhere.exr"},
            )
            await call(
                "convert_media",
                True,
                inputs=["frames"],
                output="bad",
                options={"unsupported": True},
            )
            await call(
                "encode_raw",
                True,
                source="frames",
                format="dng",
                output="bad",
                camera={"keyframes": "../elsewhere.exr"},
            )
            self.assertFalse((out / "bad").exists())
            submitted = await call(
                "convert_media",
                inputs=["frames"],
                frames="all",
                output="linear",
                jobs_per_clip=2,
                background=True,
                options={"stage": "expose", "settings": {"ev": 1}},
            )
            async with asyncio.timeout(15):
                while True:
                    status = await call("job_status", job_id=submitted["job_id"])
                    if status["status"] not in ("queued", "running"):
                        break
                    await asyncio.sleep(0.05)
            self.assertEqual(status["status"], "complete")
            self.assertEqual(status["result"]["frames"], 2)
            np.testing.assert_array_equal(
                inputs.read_rgb(out / "linear/expose.0000001.exr"), 2 * (rgb + 1)
            )
            result = await call(
                "encode_raw",
                source="frames",
                format="dng",
                output="camera",
                camera={"wb": [1.25, 1, 1.5]},
            )
            self.assertEqual(result["frames"], 2)
            self.assertEqual(len(list((out / "camera").glob("*.dng"))), 2)
            (frames / "test.2.exr").symlink_to(outside)
            await call("encode_raw", True, source="frames", format="dng", output="bad")
            await call(
                "convert_media", True, inputs=["frames"], output="bad", batch=True
            )
            self.assertFalse((out / "bad").exists())
