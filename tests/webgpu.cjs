// Real WebGPU compute and readback. Run with Playwright, NumPy and Chromium.
// Set WEBGPU_ANGLE=swiftshader to exercise the software backend.
// Set WEBGPU_4K=1 to include a native-resolution render.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const [model, shader] = JSON.parse(execFileSync(process.env.PYTHON || 'python3', [
  '-c',
  'import json; from src.hosts import javascript; from src.webgpu import shader; print(json.dumps([javascript(), shader()]))'
], { cwd: root, encoding: 'utf8' }));
const script = [
  model,
  fs.readFileSync(path.join(root, 'src/sphere.js'), 'utf8'),
  fs.readFileSync(path.join(root, 'src/webgpu.js'), 'utf8').replace('/*WGSL*/', () => shader)
].join('\n');

async function run() {
  const args = ['--enable-unsafe-webgpu'];
  if (process.env.WEBGPU_ANGLE) args.push('--use-angle=' + process.env.WEBGPU_ANGLE);
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH, args });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('http://localhost/**', route => route.fulfill({ contentType: 'text/html', body: '<!doctype html>' }));
    await page.goto('http://localhost/');
    await page.addScriptTag({ content: script });
    const results = await page.evaluate(async test4K => {
      function expect(value, message) {
        if (!value) throw new Error(message);
      }

      async function rejects(work, pattern) {
        try {
          await work();
        } catch (error) {
          expect(pattern.test(error.message), error.message);
          return;
        }
        throw new Error('Expected rejection');
      }

      let lastDevice;
      let tiny = false;
      const requestDevice = GPUAdapter.prototype.requestDevice;
      GPUAdapter.prototype.requestDevice = async function (...args) {
        lastDevice = await requestDevice.apply(this, args);
        if (tiny) {
          const limits = lastDevice.limits;
          // Force multiple chunks while running the same shader and buffer
          // operations on a real WebGPU device.
          Object.defineProperty(lastDevice, 'limits', { value: {
            maxStorageBufferBindingSize: 12 * 97,
            maxBufferSize: limits.maxBufferSize,
            maxComputeInvocationsPerWorkgroup: limits.maxComputeInvocationsPerWorkgroup,
            maxComputeWorkgroupSizeX: limits.maxComputeWorkgroupSizeX,
            maxComputeWorkgroupsPerDimension: limits.maxComputeWorkgroupsPerDimension
          } });
        }
        return lastDevice;
      };

      const width = 19, height = 17;
      const colors = [
        [-1, 0, 0.18], [0, 0, 0], [1, -2, 9.5],
        [0.18, 0.18, 0.18], [0.001, -0.003, 0.0001],
        [0.14966, 0.14965, -0.1], [1e-8, -1e-5, 0.02],
        [65504, -65504, 90], [0.25, 0.39, 0.65]
      ];
      const source = new Float32Array(width * height * 3);
      for (let i = 0; i < width * height; i++) {
        source.set(i < colors.length ? colors[i]
          : [Math.sin(i) * 0.8, Math.sin(i * 3) * 0.7, Math.sin(i * 2) * 0.9], i * 3);
      }
      const original = source.slice();
      const base = { exposure: 2.125, look: 1.16, mix: 0.23, flight: -0.7, input: 0, basis: 0, inspect: 0 };
      let checked = 0;
      let maxDelta = 0;
      async function compare(renderer, params, rgb = source, w = width, h = height, step = 1) {
        const out = await renderer.render(rgb, w, h, params);
        expect(out instanceof ImageData && out.width === w && out.height === h, 'Incorrect ImageData size');
        const { exposure, look, mix, flight, input, basis, inspect } = params;
        for (let i = 0; i < rgb.length / 3; i += step) {
          const j = i * 3;
          const expected = pf(rgb[j], rgb[j + 1], rgb[j + 2], exposure, look, mix, flight, input, basis, inspect);
          for (let c = 0; c < 3; c++) {
            const delta = Math.abs(out.data[i * 4 + c] - displayByte(expected[c]));
            if (delta > (inspect === 0 ? 1 : 0)) throw new Error(
              `Input ${input}, basis ${basis}, view ${inspect}, pixel ${i}, channel ${c}: byte delta ${delta}`
            );
            maxDelta = Math.max(maxDelta, delta);
          }
          expect(out.data[i * 4 + 3] === 255, 'Non-opaque output');
        }
        checked++;
      }

      const renderer = await createPictureGPU();
      const info = lastDevice.adapterInfo;
      for (let input = 0; input <= 6; input++) {
        for (let basis = 0; basis <= 4; basis++) {
          for (let inspect = 0; inspect <= 2; inspect++) {
            await compare(renderer, { ...base, input, basis, inspect });
          }
        }
        await compare(renderer, { ...base, input, exposure: -5.75, look: 0.82, mix: 0, flight: 0 });
      }
      expect(source.every((value, i) => value === original[i]), 'Source was modified');
      const changed = source.map(value => value * -0.5);
      await compare(renderer, base, changed);
      await compare(renderer, base, changed.subarray(0, 3), 1, 1);
      expect(await renderer.render(source, width, height, base, () => false) === null, 'Early cancellation failed');

      const map = GPUBuffer.prototype.mapAsync;
      let current = true;
      GPUBuffer.prototype.mapAsync = function (...args) {
        current = false;
        return map.apply(this, args);
      };
      try {
        expect(await renderer.render(source, width, height, base, () => current) === null, 'In-flight cancellation failed');
      } finally {
        GPUBuffer.prototype.mapAsync = map;
      }
      await compare(renderer, base);
      await rejects(() => renderer.render(new Float32Array([0.18, Infinity, 0.18]), 1, 1, base), /sample range/);
      await compare(renderer, base);
      if (test4K) {
        const w = 4097, h = 2161;
        const full = new Float32Array(w * h * 3);
        for (let i = 0; i < full.length; i += 3) full.set(colors[i % 7], i);
        await compare(renderer, { ...base, input: 4, basis: 1 }, full, w, h, 4099);
      }
      renderer.destroy();
      renderer.destroy();
      await rejects(() => renderer.render(source, width, height, base), /destroyed/);

      tiny = true;
      const chunked = await createPictureGPU();
      await compare(chunked, { ...base, input: 6, basis: 4 });
      await compare(chunked, { ...base, input: 3, basis: 4, inspect: 1 }, changed);
      lastDevice.destroy();
      await lastDevice.lost;
      await rejects(() => chunked.render(source, width, height, base), /destroy|lost/i);
      chunked.destroy();

      Object.defineProperty(navigator, 'gpu', { value: undefined });
      await rejects(() => createPictureGPU(), /adapter unavailable/);
      return { backend: info.architecture || info.description, fallback: info.isFallbackAdapter, checked, maxDelta };
    }, process.env.WEBGPU_4K === '1');
    assert.deepEqual(errors, []);
    console.log('WebGPU readback, cancellation, chunking and fallback passed', results);
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
