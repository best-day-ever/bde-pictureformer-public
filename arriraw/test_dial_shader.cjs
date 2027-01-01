const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { test } = require('node:test');
const { chromium } = require('playwright');

const fixture = `
from io import BytesIO
import json

import numpy as np
from PIL import Image

from arriraw import develop, pipeline

rgb = np.array([
    [[-400, -30, -2], [0, 0, 0], [1, .2, -.3], [300, 240, 450], [124, 95, 220]],
    [[-.04, -68, 244], [-350, 4250, -180], [6000, 134, -300], [-167, 200, 3200], [.8, 24, 91]],
    [[2.3, 10.1, 0], [4300, 5800, 6100], [38000, 83, -415], [-400, 92400, -27], [800, 880, 910]],
], dtype='f')
info = {'coding': 'rgb', 'black_counts': [0]*4, 'white_counts': 4200, 'wb_gains': [1.1, .83, 1.6]}
base = pipeline.defaults(info)
engine = pipeline.Developer(rgb, info)
mosaic = np.array([[190, 350, 380, 700], [120, 420, 290, 200],
                   [511, 350, 300, 240], [230, 160, 350, 621]], dtype='H')
arri = pipeline.Developer(mosaic, {'coding': 'packed13', 'cfa': 'RGGB', 'black_al': 256})
decoders = {'rgb': engine, 'arri': arri, 'flipped': pipeline.Developer(rgb[::-1].copy(), info)}
samples = {}
signed = dict(kelvin=7150, tint=2.3, ev=-.6, mix=.35, flight=-.78, contrast=1.28)
matrix = [1, .13, -.09, -.12, .89, .04, .03, -.09, 1.08]
skip = base['bypass']

def pixels(e, opts, stage):
    png, *_ = develop.preview(e, opts, stage)
    return list(Image.open(BytesIO(png)).convert('RGBA').tobytes())

cases = []
def case(name, stage, overrides=None, source='rgb'):
    decoder = decoders[source]
    opts = dict(pipeline.defaults(decoder.info), **(overrides or {}))
    if source not in samples:
        samples[source] = decoder.stage(opts, 'reconstruct', preview=True).tolist()
    cases.append(dict(name=name, stage=stage, options=opts, source=source,
                      pixels=pixels(decoder, opts, stage)))

case('defaults', 'picture')
case('signed records and edit controls', 'picture', signed)
assert cases[-1]['pixels'] != pixels(pipeline.Developer(rgb.clip(min=0), info), cases[-1]['options'], 'picture')
case('ratio with signed records', 'ratio', dict(signed, output='ratio', bypass=skip + ['foot']))
case('linearly previewed picture bypass', 'picture', dict(signed, bypass=skip + ['picture', 'normalize']))
case('independent records and toe bypass', 'picture', dict(signed, mix=0, bypass=skip + ['integrate', 'foot']))
# Expose is emitted even when grain and spatial stages would be needed later.
case('oriented matrix and EI', 'expose', dict(signed, matrix=matrix, bypass=['response'], ei=1250, grain=.1), 'arri')
case('linear scaling and balance/expose bypass', 'expose',
     dict(signed, bypass=skip + ['balance', 'expose', 'normalize']))
case('same-size next frame', 'picture', source='flipped')
case('inactive effects', 'picture', dict(bypass=['response', 'matrix'], local=0, bloom=0, halation=0))
case('bypassed grain', 'picture', dict(grain=.3, bypass=skip + ['grain']))
case('silver filter and tone', 'silver', dict(signed, output='silver', filter=[.37, .82, .11], shadows=-.8, lights=.9))
case('fully closed silver filter', 'silver', dict(output='silver', filter=[0, 0, 0], lights=.5))
case('silver bypass', 'silver', dict(output='silver', bypass=skip + ['silver']))
print(json.dumps(dict(samples=samples, cases=cases)))
`;

test('local dial preview follows the CPU display mapping on signed RGB', async () => {
  const { samples, cases } = JSON.parse(
    execFileSync(process.env.DEVELOPER_PYTHON || 'python3', ['-B', '-c', fixture], {
      encoding: 'utf8',
      cwd: path.join(__dirname, '..'),
    }),
  );
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  });
  try {
    const page = await browser.newPage();
    await page.addScriptTag({ path: path.join(__dirname, 'dial_shader.js') });
    const results = await page.evaluate(
      ({ samples, cases }) => {
        const incompatible = document.createElement('canvas');
        incompatible.getContext('2d');
        if (createDialShader(incompatible) !== null) throw Error('unavailable context must decline');
        const canvas = document.createElement('canvas');
        const gl = canvas.getContext('webgl2', {
          alpha: false,
          antialias: false,
          depth: false,
          stencil: false,
        });
        const renderer = createDialShader(canvas);
        if (!renderer) throw Error('WebGL2 dial shader could not initialize');
        const o = cases[0].options;
        if (renderer.draw(o, 'picture')) throw Error('draw succeeded before upload');

        let uploadedSource;
        const pixels = cases.map(({ name, stage, options, source }) => {
          const height = samples[source].length;
          const width = samples[source][0].length;
          if (uploadedSource !== source) {
            const input = new Float32Array(samples[source].flat(2));
            if (!renderer.upload(input, width, height)) throw Error('upload rejected: ' + name);
            if (canvas.width !== width || canvas.height !== height)
              throw Error('incorrect canvas size: ' + name);
            uploadedSource = source;
          }
          if (!renderer.supported(options, stage) || !renderer.draw(options, stage))
            throw Error('draw rejected: ' + name);
          // Copy the same canvas the viewer will composite, in top-first order.
          const copy = document.createElement('canvas');
          copy.width = width;
          copy.height = height;
          const ctx = copy.getContext('2d', { willReadFrequently: true });
          ctx.drawImage(canvas, 0, 0);
          if (gl.getError()) throw Error('WebGL render error: ' + name);
          return Array.from(ctx.getImageData(0, 0, width, height).data);
        });

        for (const [options, stage] of [
          [o, 'ratio'],
          [o, 'reconstruct'],
          [{ ...o, output: 'dye' }, 'dye'],
          [{ ...o, undo: 1 }, 'expose'],
          [{ ...o, grain: 0.1 }, 'picture'],
          [{ ...o, bypass: o.bypass.filter((name) => name !== 'response') }, 'expose'],
          [{ ...o, bypass: o.bypass.filter((name) => name !== 'scatter') }, 'picture'],
          [{ ...o, bypass: o.bypass.filter((name) => name !== 'local') }, 'picture'],
        ]) {
          if (renderer.supported(options, stage) || renderer.draw(options, stage))
            throw Error('unsupported draw accepted');
        }
        if (renderer.upload(new Float32Array(2), 1, 1)) throw Error('short upload accepted');
        if (renderer.draw(o, 'picture')) throw Error('invalid upload reused old frame');
        if (!renderer.upload(new Float32Array(3), 1, 1)) throw Error('recovery upload rejected');
        const lose = gl.getExtension('WEBGL_lose_context');
        if (!lose) throw Error('test browser cannot simulate context loss');
        lose.loseContext();
        if (renderer.supported(o, 'picture') || renderer.draw(o, 'picture'))
          throw Error('lost context accepted');
        return pixels;
      },
      { samples, cases },
    );
    for (const [i, { name, pixels }] of cases.entries()) {
      assert.equal(results[i].length, pixels.length, name);
      for (const [j, expected] of pixels.entries()) {
        assert.ok(
          Math.abs(results[i][j] - expected) <= 1,
          `${name}, component ${j}: ${results[i][j]} vs ${expected}`,
        );
      }
    }
  } finally {
    await browser.close();
  }
});
