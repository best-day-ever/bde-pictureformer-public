"""Generate host-native tools. No external files are required at use time."""
import json
from .model import LINEAR_INPUT, CONTROLS, STAGES, program, render


def dctl():
    lines = ["// BDE Pictureformer 01 | Full-range Rec.709 D65 gamma 2.4 output",
             "// Match Input Space first. Direct keeps decoded records. Sensor Linear always uses Direct."]
    for name, spec in CONTROLS.items():
        if spec.choices:
            ids = ", ".join(f"PF_{name.upper()}_{i}" for i in range(len(spec.choices)))
            detail = f"COMBO_BOX, {spec.default}, {{ {ids} }}, {{ {', '.join(spec.choices)} }}"
        else:
            detail = f"SLIDER_FLOAT, {spec.default:.2f}, {spec.low:.2f}, {spec.high:.2f}, 0.01"
        lines.append(f"DEFINE_UI_PARAMS(pf_{name}, {spec.label}, DCTLUI_{detail})")
    body, result = program("dctl")
    lines += ["", "__DEVICE__ float3 transform(int p_Width, int p_Height, int p_X, int p_Y, float p_R, float p_G, float p_B)",
              "{", "    float r = p_R, g = p_G, b = p_B;", "    " + body,
              f"    return make_float3({result});", "}"]
    return "\n".join(lines) + "\n"


def nuke():
    lines = ["set cut_paste_input [stack 0]", "version 15.0 v1", "push $cut_paste_input",
             "Group {", " inputs 1", " name BDEPictureformer", " tile_color 0x375955ff",
             ' addUserKnob {20 Pictureformer l "Pictureformer 01"}']
    for name, spec in CONTROLS.items():
        if spec.choices:
            choices = " ".join(f'"{item}"' for item in spec.choices)
            detail = f'4 pf_{name} l "{spec.label}" M {{{choices}}}'
        else:
            detail = f'7 pf_{name} l "{spec.label}" R {spec.low} {spec.high}'
        lines.append(" addUserKnob {" + detail + "}")
        if spec.default:
            lines.append(f" pf_{name} {spec.default}")
    lines += [' addUserKnob {26 pf_info l "" T "Output   Rec.709 / D65 / gamma 2.4"}',
              "}", " Input {", "  inputs 0", "  name Source", "  xpos 0", "  ypos 0", " }"]
    for i, stage in enumerate(STAGES, 1):
        ids = {k: "parent.pf_" + k for k in CONTROLS}
        ids.update({c:c for c in "rgb"})
        lines += [" Expression {", f"  name PF{stage.name}", "  xpos 0", f"  ypos {i*72}"]
        for j, (key, expr) in enumerate(stage.temps.items()):
            lines += [f"  temp_name{j} pf{key}", f'  temp_expr{j} "{render(expr, "nuke", ids)}"']
            ids[key] = "pf" + key
        for j, expr in enumerate(stage.rgb):
            lines.append(f'  expr{j} "{render(expr, "nuke", ids)}"')
        lines += ["  channel3 none", " }"]
    lines += [" Output {", "  name Display", "  xpos 0", f"  ypos {(len(STAGES)+1)*72}", " }", "end_group"]
    return "\n".join(lines) + "\n"


def fusion():
    """Macro built only from CustomTool nodes, with shared user controls."""
    main = STAGES[0].name
    lines = ["{", " Tools = ordered() {", "  BDEPictureformer = MacroOperator {",
             "   Inputs = ordered() {",
             f'    MainInput1 = InstanceInput {{ SourceOp = "{main}", Source = "Image1" }},']
    controls = []
    for key, spec in CONTROLS.items():
        ident = "PF" + key.title()
        lines.append(f'    {ident} = InstanceInput {{ SourceOp = "{main}", Source = "{ident}", Name = "{spec.label}", Default = {spec.default} }},')
        props = [f'LINKS_Name = "{spec.label}"', 'LINKID_DataType = "Number"', f'INP_Default = {spec.default}']
        if spec.choices:
            props += ['INPID_InputControl = "ComboControl"', 'INP_Integer = true']
            props += ['{ CCS_AddString = "' + v + '" }' for v in spec.choices]
        else:
            props += ['INPID_InputControl = "SliderControl"', f'INP_MinScale = {spec.low}',
                      f'INP_MaxScale = {spec.high}', f'INP_MinAllowed = {spec.low}', f'INP_MaxAllowed = {spec.high}']
        controls.append("      " + ident + " = { " + ", ".join(props) + " },")
    lines += ["   },", '   Outputs = { MainOutput1 = InstanceOutput { SourceOp = "' +
              STAGES[-1].name + '", Source = "Output" } },',
              '   ViewInfo = GroupInfo { Pos = { 110, 30 } },', '   Tools = ordered() {']
    for i, stage in enumerate(STAGES):
        lines += [f"    {stage.name} = Custom {{", "     Inputs = {"]
        if i:
            lines.append('      Image1 = Input { SourceOp = "' + STAGES[i-1].name + '", Source = "Output" },')
        ids = {c:c+"1" for c in "rgb"}
        for n, key in enumerate(CONTROLS, 1):
            ids[key] = f"n{n}"
            lines.append(f'      NumberIn{n} = Input {{ Expression = "{main}.PF{key.title()}" }},')
        for n, (key, expr) in enumerate(stage.temps.items(), 1):
            lines.append(f'      Intermediate{n} = Input {{ Value = "{render(expr, "fusion", ids)}" }},')
            ids[key] = f"i{n}"
        for channel, expr in zip(("Red","Green","Blue"), stage.rgb):
            lines.append(f'      {channel}Expression = Input {{ Value = "{render(expr, "fusion", ids)}" }},')
        lines += ['      AlphaExpression = Input { Value = "a1" },', "     },",
                  f"     ViewInfo = OperatorInfo {{ Pos = {{ {i*130}, 0 }} }},"]
        if not i:
            lines += ["     UserControls = ordered() {", *controls, "     },"]
        lines.append("    },")
    return "\n".join(lines + ["   }", "  }", " }", "}"]) + "\n"


def javascript():
    body, result = program("js")
    return ("const linearSource = " + json.dumps(LINEAR_INPUT) + ";\n" + """function pf(r,g,b,pf_ev,pf_slope,pf_cross,pf_bend,pf_source=0,pf_basis=0,pf_view=0) {
    """ + body + "\n    return [" + result + "];\n}")
