"""Compare the six browser transforms to independent OCIO CPU processors.

Run from the root with a local directory of the pinned LUTs, the additional
original ARRI cubes and AIO configuration, and Blender's config. See research/comparisons.md.
This check never connects to the network.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import PyOpenColorIO as ocio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.references import SPEKTRAFILM_CUBE, references
from src.extract_aces import processor


def processors(folder, blender):
    forward = ocio.TRANSFORM_DIR_FORWARD
    agx = ocio.Config.CreateFromFile(str(blender))
    aio = ocio.Config.CreateFromFile(str(folder / "all.ocio"))
    aio.setSearchPath(str(folder))

    def arri(log, cube):
        steps = aio.getProcessor("Linear Rec.709", log).createGroupTransform()
        steps.appendTransform(ocio.FileTransform(src=str(folder / cube), interpolation=ocio.INTERP_TETRAHEDRAL))
        return aio.getProcessor(steps)

    return {
        "aces": processor(),
        "agx": agx.getProcessor("Linear Rec.709", "Rec.1886", "AgX", forward),
        "reveal": arri("ARRI LogC4", "ARRI_LogC4-to-Gamma24_Rec709-D65_v1_65.cube"),
        "spektrafilm": arri("ARRI LogC4", Path(__file__).resolve().parents[1] / "docs" / SPEKTRAFILM_CUBE),
        "k1s1": arri("ARRI LogC3 (EI800)", "ARRI_LogC3-to-Gamma24_Rec709_D65-Classic_33.cube"),
        "tcam": aio.getProcessor("Linear Rec.709", "TCAMv3 Rec.1886"),
    }


def check(folder, blender):
    targets = processors(folder, blender)
    rng = np.random.default_rng(42)
    ramp = [-1, -.02, 0, .0001, .01, .18, 1, 4, 16, 100, 1024, 65504]
    samples = np.vstack([
        [[.18]*3, [1,0,0], [0,1,0], [0,0,1], [.25,.09,.04], [-.02,.08,.52], [8,2,.2]],
        np.array(np.meshgrid(ramp, ramp, ramp)).reshape(3, -1).T,
        rng.random((8192, 3)) * 2 ** rng.uniform(-12, 12, (8192, 1)),
        rng.uniform(-.1, 1, (8192, 3)) * 2 ** rng.uniform(-12, 12, (8192, 1)),
    ]).astype(np.float32)
    harness = """
const clamp = x => Math.min(1, Math.max(0, x));
(async function () {
  const pixels = JSON.parse(require('node:fs').readFileSync(0,'utf-8'));
  const output = {};
  for (const id of Object.keys(referenceMatrices)) {
    if (views[id].edge) loadedTables.set(id, await loadTable(id));
    const sample = referencePixel(id, 1, 0);
    output[id] = pixels.map(([r,g,b]) => sample(r,g,b));
  }
  process.stdout.write(JSON.stringify(output));
})();
"""
    with tempfile.TemporaryDirectory() as tmp:
        js = Path(tmp) / "check.cjs"
        js.write_text(references(folder) + harness)
        result = subprocess.run(["node", "--test-concurrency=2", str(js)], input=json.dumps(samples.tolist()),
                                text=True, stdout=subprocess.PIPE, check=True)
    actual = json.loads(result.stdout)
    print(f"{len(samples)} triplets per transform, Rec.709 gamma 2.4")
    for name, target in targets.items():
        expected = samples.copy()
        target.getDefaultCPUProcessor().applyRGB(expected)
        observed = np.asarray(actual[name], dtype=float)
        diff = abs(np.clip(expected, 0, 1) - observed)
        print(name, "max", float(diff.max()), "mean", float(diff.mean()))
        if not np.all(np.isfinite(observed)) or diff.max() > 0.0002:
            index = np.unravel_index(diff.argmax(), diff.shape)[0]
            raise AssertionError((name, samples[index], expected[index], observed[index]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("blender", type=Path)
    args = parser.parse_args()
    check(args.folder.resolve(), args.blender.resolve())
