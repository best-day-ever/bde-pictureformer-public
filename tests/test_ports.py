"""Test exported arithmetic with a C++ harness. This does not emulate host parsers."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import numpy as np
from src.model import evaluate

EXPORTS = Path(__file__).resolve().parents[1] / "exports"
PRELUDE = """
#include <cmath>
#include <cstdio>
using std::pow;
using std::sqrt;
using std::fmax;
using std::fmin;
#define _fmaxf fmaxf
#define _fminf fminf
#define _powf powf
#define _sqrtf sqrtf
#define __DEVICE__
#define DEFINE_UI_PARAMS(name, label, type, value, ...) float name=value;
struct float3 { float x,y,z; };
float3 make_float3(float r,float g,float b) { return {r,g,b}; }
"""
DRIVER = """
int main() {
    float r,g,b;
    while (scanf("%f%f%f%f%f%f%f%f%f%f",&r,&g,&b,&pf_source,&pf_basis,&pf_ev,
                 &pf_slope,&pf_cross,&pf_bend,&pf_view) == 10) {
        float3 a = transform(1,1,0,0,r,g,b);
        float3 n = expressions(r,g,b);
        printf("%.9g %.9g %.9g %.9g %.9g %.9g\\n",a.x,a.y,a.z,n.x,n.y,n.z);
    }
}
"""


def nuke_arithmetic():
    # Reconstruct simultaneous channel assignments from each Expression.
    text = (EXPORTS/"Pictureformer_01.nk").read_text()
    result = ["float3 expressions(double r, double g, double b) {"]
    for node in re.findall(r" Expression \{(.*?)\n \}",text,re.S):
        node = node.replace("parent.","").replace("min(","fmin(").replace("max(","fmax(")
        result.append("{")
        for idx,name in re.findall(r"temp_name(\d+) (\w+)",node):
            expr = re.search(f'temp_expr{idx} "([^"]+)"',node)[1]
            result.append(f"double {name} = {expr};")
        for idx,channel in enumerate("rgb"):
            expr = re.search(f' expr{idx} "([^"]+)"',node)[1]
            result.append(f"double next_{channel} = {expr};")
        result.append("r=next_r;g=next_g;b=next_b;}")
    result.append("return make_float3(r,g,b);}")
    return "\n".join(result)


@unittest.skipUnless(shutil.which("c++"),"Requires a C++ compiler")
class Ports(unittest.TestCase):
    def test_shader_and_expression_math(self):
        rng = np.random.default_rng(744)
        inputs, expected = [], []
        for source in range(7):
            for basis in range(5):
                for ev, slope, mix, bend in [(0,1,.14,.35),(-3,.82,0,-1),(2,1.34,.4,.7)]:
                    rgb = rng.uniform(-.02,1,(64,3)).astype("f")
                    rgb[:2]=[[0]*3,[.18]*3]
                    rgb[2:5] = np.eye(3)
                    for view in range(3):
                        controls = [source,basis,ev,slope,mix,bend,view]
                        inputs.extend([*p,*controls] for p in rgb)
                        expected.extend(evaluate(rgb,*controls))
        shader = (EXPORTS/"Pictureformer_01.dctl").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"test.cpp"
            src.write_text(PRELUDE + shader + nuke_arithmetic() + DRIVER)
            exe = Path(tmp)/"test"
            subprocess.run(["c++","-std=c++17",str(src),"-o",str(exe)],check=True)
            data = "".join(" ".join(map(str,row))+"\n" for row in inputs)
            # A large input pipe and the driver's stdout can both block on macOS.
            with tempfile.TemporaryFile(mode="w+t", dir=tmp) as stream:
                stream.write(data)
                stream.seek(0)
                out = subprocess.check_output([str(exe)], stdin=stream, text=True)
        rgb = np.fromstring(out,sep=" ").reshape(-1,6)
        for label, actual in [("DCTL",rgb[:,:3]), ("Nuke",rgb[:,3:])]:
            print(label, len(inputs), "samples, maximum error", np.max(abs(actual-expected)))
            np.testing.assert_allclose(actual,expected,atol=.0002)
