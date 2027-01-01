// Run from the repository root with the Python developer dependencies and Playwright installed.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { once } = require('node:events');

const fixture = `
import sys
import numpy as np
from pathlib import Path
from arriraw import develop, pipeline
info=dict(cfa="RGGB",black_al=256,max_al=5119,frame=0,width=384,height=256,sensor="Synthetic",texture="")
sites=np.random.default_rng(42).integers(200,1900,(256,384),dtype=np.uint16)
dev=pipeline.Developer(sites,info,film=pipeline.film_processor())
develop.serve(dev,dict(mode='dye',options=pipeline.defaults(info,'dye')),Path(sys.argv[1]),False)
`;
async function run() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pictureformer-test-'));
  const child = spawn(process.env.DEVELOPER_PYTHON || 'python3', ['-B', '-c', fixture, dir], {
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  let browser;
  try {
    const lines = readline.createInterface({ input: child.stdout });
    const first = await lines[Symbol.asyncIterator]().next();
    assert.ok(first.value?.startsWith('http://127.0.0.1:'));
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
    const page = await browser.newPage({ viewport: { width: 1440, height: 910 } });
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('request', (req) => {
      if (/^https?:/.test(req.url()) && !req.url().startsWith(first.value)) errors.push('Unexpected request');
    });
    await page.goto(first.value);
    const wait = async () => page.locator('#save:enabled').waitFor();
    const click = async (selector) => {
      await page.locator(selector).click();
      await wait();
    };
    const inspect = async (name) => {
      await page.selectOption('#inspect', name);
      await wait();
    };
    const digest = async () =>
      page.locator('#frame').evaluate(async (img) => {
        const c = document.createElement('canvas');
        c.width = img.naturalWidth;
        c.height = img.naturalHeight;
        const ctx = c.getContext('2d');
        ctx.drawImage(img, 0, 0);
        const pixels = ctx.getImageData(0, 0, c.width, c.height).data;
        return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', pixels)));
      });
    await wait();
    const raw = await page.locator('#raw').boundingBox(),
      view = await page.locator('#plate').boundingBox(),
      formation = await page.locator('#formation').boundingBox();
    assert.ok(raw.x + raw.width <= view.x && view.x + view.width <= formation.x);
    const base = await digest();
    const dial = page.locator('input[type=range][data-key=dye_gain]').first();
    await dial.scrollIntoViewIfNeeded();
    const r = await dial.boundingBox();
    await page.mouse.move(r.x + 24, r.y + 24);
    await page.mouse.down();
    await page.mouse.move(r.x + 24, r.y - 12, { steps: 5 });
    await page.mouse.up();
    await wait();
    const moved = await digest();
    assert.notDeepEqual(base, moved);
    await click('#undo');
    assert.deepEqual(await digest(), base);
    await click('#redo');
    assert.deepEqual(await digest(), moved);
    await click('[data-look=Warm]');
    const warm = await digest();
    await click('#pin');
    const held = await page.locator('#hold').getAttribute('src');
    await click('[data-route=fit]');
    assert.notDeepEqual(await digest(), warm);
    assert.equal(await page.locator('#hold').getAttribute('src'), held);
    await click('[data-route=round]');
    assert.equal(await page.locator('#reverse').isChecked(), true);
    await click('#pin');
    await inspect('below_zero');
    const bins = await page
      .locator('#frame')
      .evaluate((frame) =>
        histogramBins(frame).map((h) => [h[0], h[255], h.slice(1, 255).reduce((a, b) => a + b, 0)]),
      );
    for (const [zeros, ones, interior] of bins) {
      assert.equal(interior, 0);
      assert.equal(zeros + ones, 384 * 256);
      assert.ok(zeros && ones);
    }
    await click('#pin');
    await click('[data-route=native]');
    assert.notEqual(await page.textContent('#pinned'), await page.textContent('#live'));
    await click('#pin');
    assert.equal(await page.inputValue('#inspect'), 'below_zero');
    await inspect('dye');
    assert.deepEqual(await digest(), warm);
    await click('[data-use=dyes]');
    assert.notDeepEqual(await digest(), warm);
    await click('[data-mode=direct]');
    assert.equal(await page.inputValue('#output'), 'picture');
    await click('[data-mode=dye]');
    assert.equal(await page.locator('[data-use=dyes]').isChecked(), false);
    await click('#reset');
    assert.deepEqual(await digest(), base);
    await click('[data-ev="2"]');
    await click('[data-look=Soft]');
    await inspect('negative');
    await click('#save');
    const files = fs.readdirSync(dir);
    assert.equal(files.length, 1);
    const dest = path.join(dir, files[0]);
    assert.ok(fs.statSync(path.join(dest, 'negative.exr')).size > 100);
    const recipe = JSON.parse(fs.readFileSync(path.join(dest, 'recipe.json'))).settings;
    assert.equal(recipe.ev, 2);
    assert.equal(recipe.output, 'dye');
    assert.ok(recipe.paper_white < 1);
    await click('[data-mode=arri]');
    assert.equal(await page.inputValue('#output'), 'log');
    await click('[data-view=film]');
    const film = await digest();
    await click('[data-route=native]');
    assert.equal(await page.locator('[data-view=film]').count(), 0);
    assert.equal(await page.inputValue('#inspect'), 'log');
    assert.notDeepEqual(await digest(), film);
    await page.locator('input[data-key=matrix]').first().fill('0.981');
    await wait();
    await click('[data-view=film]');
    assert.equal(await page.inputValue('#inspect'), 'film');
    await click('[data-route=fit]');
    await click('[data-form=dye]');
    assert.equal(await page.inputValue('#output'), 'dye');
    assert.equal(await page.locator('[data-route=fit]').getAttribute('aria-pressed'), 'true');
    await click('#focus');
    assert.equal(await page.locator('#formation').isVisible(), false);
    await click('#focus');
    await click('[data-ev="-1"]');
    await page.locator('#contact[aria-busy=false]').waitFor();
    assert.ok(
      await page
        .locator('#contact canvas')
        .first()
        .evaluate((c) =>
          c
            .getContext('2d')
            .getImageData(0, 0, c.width, c.height)
            .data.some((v, i) => i % 4 !== 3 && v > 0),
        ),
    );
    await click('[data-family=Stocks]');
    await click('[data-preset="500t"]');
    assert.equal(await page.inputValue('#stock'), '4');
    assert.equal(await page.locator('[data-ev="-1"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('[data-route=fit]').getAttribute('aria-pressed'), 'true');
    const tungsten = await digest();
    const timing = await page.locator('[type=number][data-key=printer]').first().inputValue();
    await page.selectOption('#stock', '1');
    await wait();
    assert.notDeepEqual(await digest(), tungsten);
    assert.equal(await page.locator('[type=number][data-key=printer]').first().inputValue(), timing);
    await click('#undo');
    assert.deepEqual(await digest(), tungsten);
    await page.locator('input[type=number][data-key=neg_slope]').fill('0.83');
    await wait();
    await inspect('negative');
    const beforeTiming = await digest();
    await click('[data-look=Dense]');
    await inspect('negative');
    assert.deepEqual(await digest(), beforeTiming);
    await inspect('dye');
    await click('#pin');
    await click('[data-family=Silver]');
    await click('[data-preset=ortho]');
    assert.equal(await page.inputValue('#output'), 'silver');
    assert.notDeepEqual(await digest(), tungsten);
    await click('#pin');
    await inspect('filtered');
    await inspect('grain');
    await click('[data-family=Records]');
    await click('[data-preset=ratio]');
    assert.equal(await page.inputValue('#inspect'), 'ratio');
    await click('[data-family=Prints]');
    await click('[data-preset=bleach]');
    await inspect('retention');
    await click('[data-look=Warm]');
    assert.ok(await page.locator('option[value=retention]').count());
    for (const width of [1920, 1366, 1200, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 820 });
      const overflow = await page.evaluate(() =>
        Array.from(
          document.querySelectorAll(
            'header,.workspace,aside,.railTitle,.bar,.actions,.bench,.segment,.inside,.tools,.pair',
          ),
        )
          .filter((el) => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
          .map((el) => el.id || el.className),
      );
      assert.deepEqual(overflow, [], String(width));
    }
    assert.deepEqual(errors, []);
    console.log(
      'Developer layout, look previews, stock, silver, ratios, dials, undo, A/B paths, print bypass, stage EXR, controls and seven widths passed.',
    );
  } finally {
    if (browser) await browser.close();
    if (child.exitCode === null && child.signalCode === null) {
      const exited = once(child, 'exit');
      child.kill('SIGTERM');
      await exited;
    }
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
