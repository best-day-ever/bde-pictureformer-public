"""Bundle local-file tools in the existing single-file playground."""
import base64
import html
import json
from pathlib import Path

from .model import LINEAR_INPUT, PRIMARIES, STAGES, program
from .webgpu import shader

ROOT = Path(__file__).parent
VENDOR = ROOT / "vendor/openexr"


def file_tools():
    xy = {LINEAR_INPUT[key]: [v for point in points for v in point] + [.3127, .3290]
          for key, points in PRIMARIES.items()}
    wasm = base64.b64encode((VENDOR / "openexr.wasm").read_bytes()).decode("ascii")
    # Classic blob workers also run from a downloaded file:// playground.
    glue = (VENDOR / "openexr.mjs").read_text().replace("import.meta.url", "self.location.href")
    glue = glue.replace("export default createOpenEXRModule;", "")
    worker = "\n".join([glue,
                        "const inputPrimaries = " + json.dumps(xy) + ";",
                        (ROOT / "exr-worker.js").read_text().replace("/*WASM*/", wasm)])
    body, values = program("js", STAGES[:1])
    return "\n".join([
        f"function decodeRGB(r,g,b,pf_source) {{\n    {body}\n    return [{values}];\n}}",
        "const exrWorkerSource = " + json.dumps(worker).replace("<", "\\u003c") + ";",
        (ROOT / "webgpu.js").read_text().replace("/*WGSL*/", shader()),
        (ROOT / "local-exr.js").read_text()
    ])


def notices():
    files = [VENDOR / "LICENSE", *sorted((VENDOR / "licenses").glob("*"))]
    text = "\n\n".join(f"{p.name}\n{p.read_text().rstrip()}" for p in files)
    return html.escape("\n".join(line.rstrip() for line in text.splitlines()))
