// Run from the repository root with Playwright and Chromium available to Node.js.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');

const palette = {
  red: [222, 42, 48], blue: [22, 68, 208],
  orange: [255, 116, 22], cyan: [20, 214, 230],
  green: [36, 206, 74], purple: [152, 49, 201],
};

async function writeStudy(page, dir) {
  const images = await page.evaluate((colors) => {
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    return Object.fromEntries(Object.entries(colors).map(([key, color]) => {
      const portrait = key === 'green' || key === 'purple';
      canvas.width = portrait ? 20 : 48;
      canvas.height = portrait ? 30 : 24;
      context.fillStyle = 'rgb(' + color.join(',') + ')';
      context.fillRect(0, 0, canvas.width, canvas.height);
      return [key, canvas.toDataURL('image/png')];
    }));
  }, palette);
  const study = {
    scenes: [{
      name: 'Tube', source: 'Measured sensor', note: 'Captured pixels', question: 'Where does the blue boundary fall?',
      focus: [0.25, 0.7],
      boxes: [[0.24, 0.66, 0.07, 0.11], [0.48, 0.57, 0.07, 0.11]],
      links: [{ label: 'Measurement source', url: 'https://example.test/measurement' }],
      pairs: [{
        name: 'Boundary', a: 'Device route', b: 'Fitted route', explain: 'The result uses the same patch for both routes.',
        images: { '-1': ['red', 'blue'], 0: ['red', 'blue'], 2: ['orange', 'cyan'] },
        results: { '-1': '9% signal', 0: '18% signal', 2: '72% signal' },
      }, {
        name: 'Edge', a: 'Edge baseline', b: 'Edge variant', explain: 'The measurement samples the edge.',
        images: { 0: ['orange', 'red'] }, results: { 0: '32% signal' },
      }],
    }, {
      name: 'Control', source: 'Simulated sensor', note: 'Computed pixels', question: 'Does the control keep the boundary?',
      focus: [0.6, 0.3], links: [],
      pairs: [{
        name: 'Control pair', a: 'Control baseline', b: 'Control variant', explain: 'Predicted signal.',
        images: { 1: ['green', 'purple'] }, results: { 1: '12% signal' },
      }],
    }],
    images,
  };
  const [template, stylesheet] = await Promise.all([
    fs.readFile(path.join(__dirname, 'light_study.html'), 'utf8'),
    fs.readFile(path.join(__dirname, '../src/darkroom.css'), 'utf8'),
  ]);
  const [, fonts] = stylesheet.split(/(?=\/\* Sofia Sans Extra Condensed via Fontsource)/);
  assert.ok(fonts);
  const css = stylesheet.split('\n').slice(0, 48).join('\n') + '\n' + fonts;
  const file = path.join(dir, 'study.html');
  await fs.writeFile(file, template
    .replace('/*DARKROOM*/', () => css)
    .replace('/*STUDY*/', () => JSON.stringify(study).replace(/</g, '\\u003c')));
  return pathToFileURL(file).href;
}

async function displayedColors(page) {
  const plate = page.locator('#plate');
  await plate.scrollIntoViewIfNeeded();
  await page.waitForFunction(() => Array.from(document.querySelectorAll('#plate img'))
    .every((image) => image.complete && image.naturalWidth > 0));
  const box = await plate.boundingBox();
  const screenshot = await page.screenshot({ clip: box, scale: 'css' });
  return page.evaluate(async (base64) => {
    const image = new Image();
    image.src = 'data:image/png;base64,' + base64;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext('2d');
    context.drawImage(image, 0, 0);
    return [0.13, 0.77].map((x) => Array.from(context.getImageData(
      Math.floor(image.width * x), Math.floor(image.height * 0.72), 1, 1
    ).data).slice(0, 3));
  }, screenshot.toString('base64'));
}

test('offline blind comparisons keep labels and displayed pixels aligned', async () => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'pictureformer-study-'));
  let browser;
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
    const page = await browser.newPage({ offline: true, viewport: { width: 1400, height: 900 } });
    page.setDefaultTimeout(7500);
    const errors = [];
    const remoteRequests = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => {
      if (/^https?:/.test(request.url())) remoteRequests.push(request.url());
    });
    const url = await writeStudy(page, directory);
    await page.addInitScript(() => {
      const trials = [0.1, 0.9, 0.1, 0.9, 0.1];
      Math.random = () => trials.shift();
    });
    await page.goto(url);

    const study = page.locator('#workspace');
    const plate = page.locator('#plate');
    const wipe = page.getByRole('slider', { name: 'Wipe position' });
    const expectColors = async (left, right) => assert.deepEqual(
      await displayedColors(page), [palette[left], palette[right]]
    );
    assert.equal(await study.isVisible(), true);
    assert.equal(await page.getByText('Device route').isVisible(), false);
    assert.equal(await page.getByRole('link').count(), 0);
    assert.equal(await page.getByRole('heading', { name: 'Where does the blue boundary fall?' }).isVisible(), true);
    await expectColors('red', 'blue');

    const bounds = await plate.boundingBox();
    assert.ok(bounds.width > 700 && Math.abs(bounds.width / bounds.height - 2) < 0.01);
    await page.mouse.move(bounds.x + bounds.width * 0.5, bounds.y + bounds.height * 0.5);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width * 0.86, bounds.y + bounds.height * 0.5, { steps: 4 });
    await page.mouse.up();
    assert.equal(await wipe.getAttribute('aria-valuenow'), '86');
    await expectColors('red', 'red');

    await page.keyboard.press('b');
    await expectColors('blue', 'blue');
    await page.keyboard.press('a');
    await expectColors('red', 'red');
    await page.keyboard.press('w');
    assert.equal(await wipe.getAttribute('aria-valuenow'), '86');
    await page.keyboard.press('x');
    assert.equal(await wipe.getAttribute('aria-valuetext'), 'B 86%, A 14%');
    await expectColors('blue', 'blue');

    await wipe.focus();
    await page.keyboard.press('ArrowLeft');
    assert.equal(await wipe.getAttribute('aria-valuenow'), '81');
    await page.keyboard.press('End');
    for (let index = 0; index < 10; index++) await page.keyboard.press('ArrowLeft');
    assert.equal(await wipe.getAttribute('aria-valuetext'), 'B 50%, A 50%');
    await expectColors('blue', 'red');

    await page.getByRole('button', { name: '+2 EV', exact: true }).click();
    await expectColors('cyan', 'orange');
    await page.keyboard.press('d');
    const zoomed = await page.locator('#image-b').evaluate((image) => ({
      scale: new DOMMatrixReadOnly(getComputedStyle(image).transform).a,
      origin: getComputedStyle(image).transformOrigin.split(' ').map(parseFloat),
      width: image.offsetWidth,
      height: image.offsetHeight,
    }));
    assert.equal(zoomed.scale, 2.5);
    assert.ok(Math.abs(zoomed.origin[0] / zoomed.width - 0.25) < 0.01);
    assert.ok(Math.abs(zoomed.origin[1] / zoomed.height - 0.7) < 0.01);
    await expectColors('cyan', 'orange');
    assert.equal(await page.getByText('72% signal', { exact: false }).isVisible(), false);
    await page.getByRole('button', { name: 'Probes', exact: true }).click();
    const probe = await page.locator('#probes .probe').first().boundingBox();
    const zoomPlate = await plate.boundingBox();
    assert.ok(Math.abs(probe.width / zoomPlate.width - 0.07 * 2.5) < 0.01);
    await page.getByRole('button', { name: 'Probes', exact: true }).click();

    await page.getByRole('group', { name: 'Your vote' }).getByRole('button', { name: 'A', exact: true }).click();
    assert.equal(await page.locator('#identity-a').textContent(), 'Device route');
    assert.equal(await page.locator('#identity-b').textContent(), 'Fitted route');
    assert.match(await page.locator('#vote').textContent(), /A$/);
    assert.match(await page.locator('#result').textContent(), /72% signal/);
    assert.equal(await page.getByRole('link', { name: 'Measurement source' }).getAttribute('href'), 'https://example.test/measurement');
    await page.getByRole('button', { name: '0 EV', exact: true }).click();
    assert.match(await page.locator('#result').textContent(), /18% signal/);
    await expectColors('blue', 'red');

    await page.getByLabel('Comparison', { exact: true }).selectOption({ label: 'Edge' });
    assert.equal(await page.getByRole('heading', { name: 'Results', exact: true }).isVisible(), false);
    await expectColors('red', 'orange');
    await page.getByRole('button', { name: 'Reveal without voting' }).click();
    assert.equal(await page.locator('#identity-a').textContent(), 'Edge variant');
    assert.equal(await page.locator('#identity-b').textContent(), 'Edge baseline');

    await page.setViewportSize({ width: 360, height: 780 });
    await page.getByLabel('Scene', { exact: true }).selectOption({ label: 'Control' });
    assert.equal(await page.getByRole('heading', { name: 'Does the control keep the boundary?' }).isVisible(), true);
    assert.equal(await page.getByRole('button', { name: 'Probes', exact: true }).isVisible(), false);
    assert.equal(await page.getByLabel('Comparison', { exact: true }).isDisabled(), true);
    assert.equal(await page.getByRole('button', { name: '+1 EV', exact: true }).getAttribute('aria-pressed'), 'true');
    await expectColors('green', 'purple');
    const portrait = await plate.boundingBox();
    assert.ok(Math.abs(portrait.width / portrait.height - 2 / 3) < 0.01);
    assert.ok(portrait.x >= 0 && portrait.x + portrait.width <= 360);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 360);

    await page.getByRole('button', { name: 'New trial' }).click();
    await expectColors('purple', 'green');
    await page.getByRole('button', { name: 'Reveal without voting' }).click();
    assert.equal(await page.locator('#identity-a').textContent(), 'Control variant');
    assert.match(await page.locator('#vote').textContent(), /without a vote/);
    assert.deepEqual(errors, []);
    assert.deepEqual(remoteRequests, []);
  } finally {
    await browser?.close();
    await fs.rm(directory, { recursive: true, force: true });
  }
});
