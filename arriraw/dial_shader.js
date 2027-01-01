// Signed RGB in, display pixels out. The caller owns reconstruction and must
// upload again when the frame or any upstream control changes.
function createDialShader(canvas) {
  const gl = canvas.getContext('webgl2', {
    alpha: false,
    antialias: false,
    depth: false,
    stencil: false,
  });
  if (!gl) return null;

  function compile(type, source) {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (gl.getShaderParameter(shader, gl.COMPILE_STATUS)) return shader;
    gl.deleteShader(shader);
    return null;
  }

  const vertex = compile(
    gl.VERTEX_SHADER,
    `#version 300 es
    void main() {
      vec2 corner = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
      gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
    }
  `,
  );
  // Integrate, Foot and Finish follow src/model.py. Keep signed values through
  // these operations and clamp only where the CPU formation and preview do.
  const fragment = compile(
    gl.FRAGMENT_SHADER,
    `#version 300 es
    precision highp float;
    uniform highp sampler2D camera;
    uniform vec3 gains;
    uniform float scale, exposure, units;
    uniform bool transform, integrate, foot, picture, ratio, silver;
    uniform mat3 matrixRows;
    uniform float share, flight, contrast;
    uniform vec3 monoWeights;
    uniform vec2 tones;
    out vec4 pixel;

    float drive(vec3 x) {
      x = max(x, 0.0);
      return sqrt(dot(x, x) / 3.0);
    }

    vec3 borrowRecords(vec3 x) {
      float energy = drive(x);
      float hot = energy / (energy + 4.0);
      float amount = share * (0.25 + 2.25 * hot) / (1.0 + 1.6 * share * hot);
      float bend = 0.68 * flight;
      return x + (amount / 3.0) * vec3(
        (x.g - x.r) + (x.b - x.r) * (1.0 - bend),
        ((x.r - x.g) + (x.b - x.g)) * (1.0 + bend),
        (x.g - x.b) + (x.r - x.b) * (1.0 - bend)
      );
    }

    vec3 protectToe(vec3 x) {
      float toe = drive(x) * share * 0.32;
      vec3 continuation = (toe * toe) / max(vec3(1e-20), 2.0 * toe - x);
      return mix(continuation, x, greaterThanEqual(x, vec3(toe)));
    }

    vec3 finish(vec3 x) {
      vec3 density = pow(x / 0.18, vec3(1.42 * contrast)) *
        pow((x / (x + 0.0011)) * (1.0 + 0.0011 / 0.18), vec3(3.6));
      float odds = pow(0.41, -2.4) - 1.0;
      return pow(density / (density + odds), vec3(1.0 / 2.4));
    }

    void main() {
      ivec2 pos = ivec2(gl_FragCoord.xy);
      pos.y = textureSize(camera, 0).y - 1 - pos.y;
      vec3 x = texelFetch(camera, pos, 0).rgb * gains;
      x /= scale;
      if (transform) x = x * matrixRows;
      x *= exposure;
      if (integrate) x = borrowRecords(x);
      if (foot) x = protectToe(x);
      if (silver) x = vec3(dot(x, monoWeights));

      if (picture) {
        x = max(x, 0.0);
        if (ratio) {
          float peak = max(x.r, max(x.g, x.b));
          x = peak > 0.0 ? finish(vec3(peak)) * pow(x / peak, vec3(1.0 / 2.4)) : vec3(0.0);
        } else {
          x = finish(x);
          if (silver) {
            float l = x.r;
            x += l * (1.0 - l) * mix(tones.x, tones.y, l) * vec3(0.56, 0.04, -0.64);
          }
        }
      } else {
        x = pow(max(x / units, 0.0), vec3(1.0 / 2.4));
      }
      pixel = vec4(roundEven(clamp(x, 0.0, 1.0) * 255.0) / 255.0, 1.0);
    }
  `,
  );

  const program = vertex && fragment && gl.createProgram();
  if (program) {
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
  }
  if (vertex) gl.deleteShader(vertex);
  if (fragment) gl.deleteShader(fragment);
  if (!program) return null;
  const texture = gl.getProgramParameter(program, gl.LINK_STATUS) && gl.createTexture();
  if (!texture) {
    gl.deleteProgram(program);
    return null;
  }
  const uniforms = Object.fromEntries(
    [
      'gains',
      'scale',
      'exposure',
      'units',
      'transform',
      'matrixRows',
      'integrate',
      'foot',
      'picture',
      'ratio',
      'silver',
      'share',
      'flight',
      'contrast',
      'monoWeights',
      'tones',
    ].map((name) => [name, gl.getUniformLocation(program, name)]),
  );
  const textureLimit = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const viewportLimit = gl.getParameter(gl.MAX_VIEWPORT_DIMS);
  gl.useProgram(program);
  gl.disable(gl.DITHER);
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

  const wavelengths = [610, 540, 460];
  const illuminant = (wavelength, kelvin) => Math.expm1(1.438776877e7 / (wavelength * kelvin));
  const reference = wavelengths.map((wavelength) => illuminant(wavelength, 4920));
  let uploaded = false;
  let textureWidth = 0;
  let textureHeight = 0;
  let lost = false;
  canvas.addEventListener('webglcontextlost', () => {
    lost = true;
  });

  function supported(o, stage) {
    if (lost || gl.isContextLost() || !Array.isArray(o?.bypass)) return false;
    if (!o.bypass.includes('response') || o.undo) return false;
    if (stage === 'expose') return true;
    if (!['picture', 'ratio', 'silver'].includes(stage) || o.output !== stage) return false;
    return (
      (o.bypass.includes('local') || o.local === 0) &&
      (o.bypass.includes('scatter') || (o.bloom === 0 && o.halation === 0)) &&
      (o.bypass.includes('grain') || o.grain === 0)
    );
  }

  function upload(rgb, width, height) {
    uploaded = false;
    if (
      lost ||
      gl.isContextLost() ||
      !(rgb instanceof Float32Array) ||
      !Number.isInteger(width) ||
      !Number.isInteger(height) ||
      width < 1 ||
      height < 1 ||
      width > Math.min(textureLimit, viewportLimit[0]) ||
      height > Math.min(textureLimit, viewportLimit[1]) ||
      rgb.length !== width * height * 3
    ) {
      return false;
    }
    if (textureWidth === width && textureHeight === height) {
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, width, height, gl.RGB, gl.FLOAT, rgb);
    } else {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB32F, width, height, 0, gl.RGB, gl.FLOAT, rgb);
    }
    if (gl.getError() !== gl.NO_ERROR) {
      textureWidth = textureHeight = 0;
      return false;
    }
    textureWidth = width;
    textureHeight = height;
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    gl.viewport(0, 0, width, height);
    uploaded = gl.drawingBufferWidth === width && gl.drawingBufferHeight === height;
    return uploaded;
  }

  function draw(o, stage) {
    if (!uploaded || !supported(o, stage)) return false;
    const skip = (name) => o.bypass.includes(name);
    if (skip('balance')) {
      gl.uniform3f(uniforms.gains, 1, 1, 1);
    } else {
      const ratios = wavelengths.map((wavelength, i) => illuminant(wavelength, o.kelvin) / reference[i]);
      gl.uniform3f(
        uniforms.gains,
        Math.fround(o.wb[0]) * Math.fround(ratios[0] / ratios[1]),
        Math.fround(o.wb[1]) * Math.fround(10 ** (-0.035 * (o.tint + 1))),
        Math.fround(o.wb[2]) * Math.fround(ratios[2] / ratios[1]),
      );
    }
    const normalize = !skip('normalize');
    const transform = !skip('matrix');
    const form = stage !== 'expose';
    const silver = stage === 'silver' && !skip('silver');
    gl.uniform1f(uniforms.scale, normalize ? o.scale : 1);
    gl.uniform1f(uniforms.units, normalize ? 1 : o.scale);
    gl.uniform1f(uniforms.exposure, skip('expose') ? 1 : (2 ** o.ev * o.ei) / 800);
    gl.uniform1i(uniforms.transform, transform);
    if (transform) gl.uniformMatrix3fv(uniforms.matrixRows, false, o.matrix);
    gl.uniform1i(uniforms.integrate, form && !skip('integrate'));
    gl.uniform1i(uniforms.foot, form && !skip('foot'));
    gl.uniform1i(uniforms.picture, form && !skip('picture'));
    gl.uniform1i(uniforms.ratio, stage === 'ratio');
    gl.uniform1i(uniforms.silver, silver);
    if (form) {
      gl.uniform1f(uniforms.share, o.mix);
      gl.uniform1f(uniforms.flight, o.flight);
      gl.uniform1f(uniforms.contrast, o.contrast);
    }
    if (silver) {
      const [r, g, b] = o.filter;
      const total = r + g + b || 1;
      gl.uniform3f(uniforms.monoWeights, r / total, g / total, b / total);
      gl.uniform2f(uniforms.tones, o.shadows, o.lights);
    }
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    return !gl.isContextLost();
  }

  return { supported, upload, draw };
}
