"""Pictureformer 01. Scalar expressions shared by all targets, including the LUT baker."""
from dataclasses import dataclass
import ast
import numpy as np


@dataclass(frozen=True)
class Control:
    label: str
    default: float = 0
    low: float = 0
    high: float = 1
    choices: tuple = ()


PRESETS = {"Soft": 0.82, "Base": 1.0, "Firm": 1.16, "Hard": 1.34}
CONTROLS = {
    "source": Control("Input Space", choices=("Sensor Linear", "Linear Rec2020", "Linear Rec709",
        "Linear AWG3", "Linear AWG4", "LogC3 EI800", "LogC4")),
    "basis": Control("Formation Basis", choices=("Direct", "Rec709", "AWG3", "AWG4", "Rec2020")),
    "ev": Control("Exposure EV", 0, -6, 6),
    "slope": Control("Contrast", 1, 0.7, 1.5),
    "cross": Control("Record Mix", 0.14, 0, 0.5),
    "bend": Control("Flight", 0.35, -1, 1),
    "view": Control("View", choices=("Picture", "Negative Records", "Toe Mask")),
}
# Primaries in basis menu order. All four definitions use the same D65 white.
# See the two ARRI specifications and ITU recommendations in research/README.md.
PRIMARIES = {
    1: ((.64,.33), (.30,.60), (.15,.06)),
    2: ((.684,.313), (.221,.848), (.0861,-.102)),
    3: ((.7347,.2653), (.1424,.8576), (.0991,-.0308)),
    4: ((.708,.292), (.170,.797), (.131,.046)),
}
LINEAR_INPUT = {0:0, 1:2, 2:3, 3:4, 4:1}


def rgb_to_xyz(primaries):
    xy = np.asarray(primaries)
    rays = np.column_stack((xy, 1 - xy.sum(axis=1))).T
    white = np.array([.3127, .3290, .3583]) / .3290
    return rays * np.linalg.solve(rays, white)


# Precompose only named, optional conversions. Unknown sensor sensitivities
# have no generic colorimetric matrix and never enter this table.
XYZ = {key:rgb_to_xyz(p) for key,p in PRIMARIES.items()}
CONVERSION = {(src,dst):np.linalg.solve(XYZ[dst], XYZ[src])
              for src in XYZ for dst in XYZ if src != dst}


@dataclass
class Stage:
    name: str
    temps: dict
    rgb: tuple


def decode(x):
    # Limit the *unused* exponential branch too. Some hosts evaluate both branches.
    c3 = (f"pick({x}<=0.149658137916,({x}-0.092809356996)/5.367654795273,"
          f"(pow(10,min(8,({x}-0.385536998692)/0.247189638319))-0.052272275025)/5.555555555556)")
    c4 = (f"pick({x}<=0,({x}-0.158956336522)/8.803033210332,"
          f"(pow(2,min(34,({x}+0.295908392683)/0.064795419634))-64)/2231.82630906769)")
    return f"pick(source==5,{c3},pick(source==6,{c4},{x}))"


def transform(row):
    # Express differences from green so the neutral axis stays exact.
    a, _, b = row
    return f"(g+({a:.10f})*(r-g)+({b:.10f})*(b-g))"


def project(index):
    # Direct, sensor and matching bases all return the decoded channel exactly.
    channel = "rgb"[index]
    out = channel
    for dst in PRIMARIES:
        select = channel
        for src in PRIMARIES:
            if src != dst:
                value = transform(CONVERSION[src, dst][index])
                select = f"pick(origin=={src},{value},{select})"
        out = f"pick(basis=={dst},{select},{out})"
    return out


def build_stages():
    # Keep stages to four temporaries for native Nuke Expressions.
    yield Stage("Decode", {}, tuple(map(decode, "rgb")))
    origin = "pick(source==5,2,pick(source==6,3,pick(source==1,4,max(0,source-1))))"
    yield Stage("Camera", {"origin":origin}, tuple(map(project, range(3))))
    yield Stage("Expose", {"gain": "pow(2.0,ev)"}, tuple(f"{c}*gain" for c in "rgb"))
    # Smooth joint drive, then asymmetric record borrowing. Compute positive
    # support from all channels while retaining signed records in the mix.
    energy = "sqrt((pow(max(0,r),2)+pow(max(0,g),2)+pow(max(0,b),2))/3)"
    temps = {"drive": energy, "hot": "drive/(drive+4)",
             "amount": "cross*(0.25+2.25*hot)/(1+1.6*cross*hot)",
             "flight": "0.68*bend"}
    mixed = ("r+amount*((g-r)+(b-r)*(1-flight))/3",
             "g+amount*((r-g)+(b-g))*(1+flight)/3",
             "b+amount*((g-b)+(r-b)*(1-flight))/3")
    yield Stage("Integrate", temps, tuple(
        f"pick(view==1,pick({c} < -0.000001,1,0),{e})" for c, e in zip("rgb", mixed)))
    # Rational continuation below a relative floor. The value and slope join
    # at x=toe. With zero mix the experiment reduces to a hard zero floor.
    def protect(c):
        soft = f"pick({c}>=toe,{c},toe*toe/max(0.00000000000000000001,2*toe-{c}))"
        return f"pick(view==1,{c},pick(view==2,pick({c}<toe,1,0),{soft}))"
    yield Stage("Foot", {"drive": energy, "toe": "drive*cross*0.32"}, tuple(map(protect, "rgb")))
    # Contrast rotates around a fixed neutral 0.18 -> 0.41 gamma 2.4 code.
    odds = (0.41 ** -2.4) - 1
    # Anchor the toe to reduce interpolation lift at LogC3 black, which falls
    # inside a 65-cube cell. Normalize it away at the middle-grey pivot.
    def density(c):
        return (f"pow(max({c},0)/0.18,1.42*slope)*"
                f"pow(({c}/({c}+0.0011))*(1+0.0011/0.18),3.6)")
    yield Stage("Finish", {f"p{c}": density(c) for c in "rgb"},
                tuple(f"pick(view==0,pow(p{c}/(p{c}+{odds:.12f}),1/2.4),{c})" for c in "rgb"))


STAGES = tuple(build_stages())


def render(expr, target, names):
    """Lower the small arithmetic subset into native host syntax."""
    def emit(n):
        if isinstance(n, ast.Name):
            return names[n.id]
        if isinstance(n, ast.Constant):
            x = str(n.value)
            if target == 'dctl':
                return (x if '.' in x or 'e' in x else x + '.0') + 'f'
            if target == 'wgsl':
                return x if '.' in x or 'e' in x else x + '.0'
            return x
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return f"(-{emit(n.operand)})"
        if isinstance(n, (ast.BinOp, ast.Compare)):
            if isinstance(n, ast.BinOp):
                op, right = n.op, n.right
            else:
                op, right = n.ops[0], n.comparators[0]
            symbol = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/',
                      ast.Eq: '==', ast.Lt: '<', ast.LtE: '<=', ast.GtE: '>='}[type(op)]
            return f"({emit(n.left)}{symbol}{emit(right)})"
        if isinstance(n, ast.Call):
            fn = n.func.id
            args = [emit(a) for a in n.args]
            if fn == 'pick':
                if target == 'wgsl':
                    return f"select({args[2]},{args[1]},{args[0]})"
                if target not in ('fusion', 'numpy'):
                    return f"({args[0]}?{args[1]}:{args[2]})"
            if target == 'fusion':
                if fn == 'pow':
                    return f"({args[0]}^{args[1]})"
                if fn == 'pick':
                    fn = 'if'
            elif target == 'dctl':
                fn = {'max': '_fmaxf', 'min': '_fminf', 'pow': '_powf', 'sqrt': '_sqrtf'}[fn]
            elif target == 'js':
                fn = 'Math.' + fn
            elif target == 'numpy':
                fn = 'np.' + {'max':'maximum', 'min':'minimum', 'pow':'power',
                              'sqrt':'sqrt', 'pick':'where'}[fn]
            return f"{fn}({','.join(args)})"
        raise ValueError(ast.dump(n))
    return emit(ast.parse(expr, mode="eval").body)


def program(target, stages=STAGES):
    """Generate a straight-line function from the same graph as the node exports."""
    names = {k: 'pf_' + k for k in CONTROLS}
    names.update(dict(zip("rgb", ("r", "g", "b"))))
    decl = {"dctl":"float ", "js":"const ", "numpy":"", "wgsl":"let "}[target]
    lines = []
    for idx, stage in enumerate(stages):
        for key, expr in stage.temps.items():
            name = f"v{idx}_{key}"
            lines.append(f"{decl}{name} = {render(expr, target, names)};")
            names[key] = name
        new = {}
        for c, expr in zip("rgb", stage.rgb):
            new[c] = f"v{idx}_{c}"
            lines.append(f"{decl}{new[c]} = {render(expr, target, names)};")
        names.update(new)
    return "\n    ".join(lines), ", ".join(names[c] for c in "rgb")


def reference(stages=STAGES):
    body, values = program("numpy", stages)
    args = ", ".join(f"pf_{k}={v.default}" for k,v in CONTROLS.items())
    code = (f"def evaluate(rgb, {args}):\n"
            "    r,g,b = np.moveaxis(np.asarray(rgb,dtype=float),-1,0)\n"
            f"    {body}\n    return np.stack(({values}),axis=-1)\n")
    env = {"np":np}
    exec(code, env)
    return env["evaluate"]


evaluate = reference()
