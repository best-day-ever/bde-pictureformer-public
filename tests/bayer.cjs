const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const filename = path.resolve(__dirname, '../src/bayer.js');
const studyDemosaic = vm.runInNewContext(
  `${fs.readFileSync(filename, 'utf8')}\nstudyDemosaic`,
  { Float32Array },
  { filename },
);

const measuredChannel = (x, y) => (x % 2) + (y % 2);
const pixel = (output, width, x, y) => {
  const start = 3 * ((y - 2) * (width - 4) + x - 2);
  return Array.from(output.subarray(start, start + 3));
};

test('preserves every measured sample and ignores the two unmeasured channels', () => {
  const width = 8, height = 10;
  const rgb = new Float32Array(width * height * 3);
  const measuredOnly = new Float32Array(rgb.length).fill(NaN);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const start = (y * width + x) * 3;
      rgb.set([x / 8 - y / 2, y / 4 - x / 2, x / 4 + y / 8], start);
      const measured = start + measuredChannel(x, y);
      measuredOnly[measured] = rgb[measured];
    }
  }
  const inputBefore = rgb.slice();
  for (const method of ['bilinear', 'mhc']) {
    const output = studyDemosaic(rgb, width, height, method);
    assert.ok(output instanceof Float32Array);
    assert.equal(output.length, (width - 4) * (height - 4) * 3);
    assert.ok(output.every(Number.isFinite));
    assert.deepEqual(output, studyDemosaic(measuredOnly, width, height, method));
    for (let y = 2; y < height - 2; y++) {
      for (let x = 2; x < width - 2; x++) {
        const channel = measuredChannel(x, y);
        assert.equal(pixel(output, width, x, y)[channel], rgb[(y * width + x) * 3 + channel]);
      }
    }
  }
  assert.deepEqual(rgb, inputBefore);
});

test('reconstructs a uniform field with signed values and highlight headroom', () => {
  const width = 6, height = 8;
  const rgb = new Float32Array(width * height * 3);
  const expected = new Float32Array((width - 4) * (height - 4) * 3);
  const color = [-0.5, 0.125, 3];
  for (let index = 0; index < rgb.length; index += 3) rgb.set(color, index);
  for (let index = 0; index < expected.length; index += 3) expected.set(color, index);
  for (const method of ['bilinear', 'mhc']) {
    assert.deepEqual(studyDemosaic(rgb, width, height, method), expected);
  }
});

test('reconstructs every Bayer phase with the expected impulse response', () => {
  // Weights in units of 1/16, indexed by sample offset [dx, dy].
  const cross = [[0, -1], [-1, 0], [1, 0], [0, 1]];
  const diagonals = [[-1, -1], [1, -1], [-1, 1], [1, 1]];
  const farCross = [[0, -2], [-2, 0], [2, 0], [0, 2]];
  const neighbors = (offsets, weight) => offsets.map(([x, y]) => [x, y, weight]);
  const chromaAtGreen = (horizontal) => {
    const dx = horizontal ? 1 : 0;
    const dy = horizontal ? 0 : 1;
    return [
      [0, 0, 10], [-dx, -dy, 8], [dx, dy, 8],
      [-2 * dx, -2 * dy, -2], [2 * dx, 2 * dy, -2],
      [-2 * dy, -2 * dx, 1], [2 * dy, 2 * dx, 1],
      ...neighbors(diagonals, -2),
    ];
  };
  const response = {
    bilinear: {
      green: neighbors(cross, 4),
      opposite: neighbors(diagonals, 4),
      horizontal: [[-1, 0, 8], [1, 0, 8]],
      vertical: [[0, -1, 8], [0, 1, 8]],
    },
    mhc: {
      green: [[0, 0, 8], ...neighbors(cross, 4), ...neighbors(farCross, -2)],
      opposite: [[0, 0, 12], ...neighbors(diagonals, 4), ...neighbors(farCross, -3)],
      horizontal: chromaAtGreen(true),
      vertical: chromaAtGreen(false),
    },
  };
  const measured = [[0, 0, 16]];
  const width = 8, height = 8;
  for (const [method, { green, opposite, horizontal, vertical }] of Object.entries(response)) {
    const phases = [
      [2, 2, [measured, green, opposite]],
      [3, 2, [horizontal, measured, vertical]],
      [2, 3, [vertical, measured, horizontal]],
      [3, 3, [opposite, green, measured]],
    ];
    for (const [x, y, kernels] of phases) {
      for (let dy = -2; dy <= 2; dy++) {
        for (let dx = -2; dx <= 2; dx++) {
          const sampleX = x + dx, sampleY = y + dy;
          const rgb = new Float32Array(width * height * 3);
          rgb[(sampleY * width + sampleX) * 3 + measuredChannel(sampleX, sampleY)] = 16;
          const expected = kernels.map(kernel => kernel.find(([kx, ky]) => kx === dx && ky === dy)?.[2] ?? 0);
          assert.deepEqual(pixel(studyDemosaic(rgb, width, height, method), width, x, y), expected,
            `${method} at (${x}, ${y}) with sample offset (${dx}, ${dy})`);
        }
      }
    }
  }
});

test('reproduces the article example for green at a red site', () => {
  // src/why.html shows the centre and its eight relevant neighbours.
  const width = 6, height = 6;
  const rgb = new Float32Array(width * height * 3);
  const sample = (x, y, value) => {
    rgb[(y * width + x) * 3 + measuredChannel(x, y)] = value;
  };
  for (const [x, y] of [[2, 0], [0, 2], [4, 2], [2, 4]]) sample(x, y, 0.20);
  sample(2, 1, 0.20);
  sample(1, 2, 0.30);
  sample(3, 2, 0.30);
  sample(2, 3, 0.40);
  for (const [red, expected] of [[0, 0.20], [0.20, 0.30], [0.60, 0.50], [1, 0.70]]) {
    sample(2, 2, red);
    const bilinearGreen = studyDemosaic(rgb, width, height, 'bilinear')[1];
    const mhcGreen = studyDemosaic(rgb, width, height, 'mhc')[1];
    assert.ok(Math.abs(bilinearGreen - 0.30) < 1e-7);
    assert.ok(Math.abs(mhcGreen - expected) < 1e-7, `centre red ${red}`);
  }
});
