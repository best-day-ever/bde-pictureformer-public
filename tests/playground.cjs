// Optional browser integration test. Requires Playwright with Chromium.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

async function run() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    await page.goto(process.argv[2] || pathToFileURL(path.resolve(__dirname, '../docs/index.html')).href);
    await page.click('[data-scene=wedge]');
    await page.click('[data-view=compare]');
    const masks = await page.evaluate(() => {
      // Render a full-resolution frame and probe in the same turn.
      function sample(origin, basis, inspect, exposure) {
        for (const [id, value] of Object.entries({ origin, basis, inspect, exposure, mix: 0 })) {
          document.getElementById(id).value = value;
        }
        point = [200, 60];
        render();
        return renderPanels.map(({ context, output }) => {
          const row = context.getImageData(51, 60, 538, 1).data;
          const lit = row.some((value, i) => i % 4 !== 3 && value !== 0);
          const pixel = Array.from(context.getImageData(200, 60, 1, 1).data).slice(0, 3);
          return { lit, pixel, probe: output.textContent };
        });
      }
      return {
        matched: [0, 1, 2, 3, 4].flatMap(b => [...sample(b, b, 1, 6), ...sample(b, b, 2, 0), ...sample(b, 0, 1, 6)]),
        converted: sample(3, 4, 1, 6)
      };
    });
    for (const sample of masks.matched) {
      assert.deepEqual(sample, { lit: false, pixel: [0, 0, 0], probe: '0 / 0 / 0' });
    }
    for (const sample of masks.converted) {
      assert.deepEqual(sample, { lit: true, pixel: [0, 255, 0], probe: '0 / 255 / 0' });
    }
    await page.selectOption('#origin', '0');
    assert.equal(await page.inputValue('#basis'), '0');
    assert.equal(await page.isDisabled('#basis'), true);
    await page.selectOption('#origin', '2');
    assert.equal(await page.isDisabled('#basis'), false);
    assert.deepEqual(errors, []);
    console.log('Matching primaries, signed AWG4 conversion and probe passed');
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
