"""Generate the compute shader for the browser preview."""
from .model import CONTROLS, program


def shader():
    body, values = program("wgsl")
    args = ", ".join(["r: f32", "g: f32", "b: f32", *(f"pf_{k}: f32" for k in CONTROLS)])
    return f"""fn pf({args}) -> vec3<f32> {{
    {body}
    return vec3<f32>({values});
}}

struct Settings {{
    input: f32,
    basis: f32,
    exposure: f32,
    look: f32,
    mix_amount: f32,
    flight: f32,
    inspect: f32,
    pixel_count: u32,
}}

struct Result {{
    invalid: atomic<u32>,
    pixels: array<u32>,
}}

@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read_write> result: Result;
@group(0) @binding(2) var<uniform> settings: Settings;

// Keep in step with displayByte in sphere.js.
fn display_byte(value: f32) -> u32 {{
    let q = clamp(value, 0.0, 1.0);
    let srgb = select(1.055 * q - 0.055, 12.92 * pow(q, 2.4), q <= 0.09047385);
    return u32(floor(255.0 * clamp(srgb, 0.0, 1.0) + 0.5));
}}

override workgroup_size: u32;

@compute @workgroup_size(workgroup_size)
fn render(@builtin(global_invocation_id) id: vec3<u32>) {{
    let i = id.x;
    if (i >= settings.pixel_count) {{
        return;
    }}
    let j = i * 3u;
    let bits = vec3<u32>(source[j], source[j + 1u], source[j + 2u]);
    // Let the CPU handle exceptional samples and values large enough to risk
    // f32 overflow inside the formation model. Check before interpreting floats.
    if (any((bits & vec3<u32>(0x7fffffffu)) > vec3<u32>(0x4e800000u))) {{
        atomicStore(&result.invalid, 1u);
        return;
    }}
    let rgb = bitcast<vec3<f32>>(bits);
    let formed = pf(rgb.r, rgb.g, rgb.b, settings.input, settings.basis,
                    settings.exposure, settings.look, settings.mix_amount,
                    settings.flight, settings.inspect);
    result.pixels[i] = display_byte(formed.r) | (display_byte(formed.g) << 8u)
                      | (display_byte(formed.b) << 16u) | 0xff000000u;
}}
"""
