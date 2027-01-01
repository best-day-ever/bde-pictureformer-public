// Run from the repository root. The fixture creates a numbered signed EXR sequence.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { once } = require('node:events');
const { test } = require('node:test');

const fixture = `
import sys
import numpy as np
from pathlib import Path
from arriraw import hub, pipeline
root = Path(sys.argv[1])
folder = root / 'plates'
folder.mkdir()
y,x = np.mgrid[:256,:448].astype('f')
for i in range(12):
    rgb = np.stack((x/448,y/256,(x*0+i+1)/12),axis=-1)
    pipeline.float_exr(folder / f'plate.{i+101}.exr',rgb,'fixture')
sys.argv = ['pictureformer','ui',str(folder),'--frame','2','--stage','expose','--cache-mb','64',
            '--fps','12','--no-browser','--folder',str(root/'exports')]
sys.exit(hub.main())
`;

test('cache, range, loop, scrubbing, raw zoom and selected-frame export', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pf-player-'));
  const child = spawn(process.env.DEVELOPER_PYTHON || 'python3', ['-B', '-c', fixture, dir], {
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  let browser;
  try {
    const lines = readline.createInterface({ input: child.stdout });
    const { value: url } = await lines[Symbol.asyncIterator]().next();
    assert.ok(url?.startsWith('http://127.0.0.1:'));
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
    const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
    const errors = [],
      requests = [],
      hits = [];
    page.setDefaultTimeout(7500);
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('request', (r) => {
      if (r.url() === url + 'view') requests.push(r.postDataJSON());
    });
    page.on('response', (r) => {
      if (r.url() === url + 'view') hits.push(r.headers()['x-cache']);
    });
    await page.goto(url);
    const ready = () => page.locator('#save:enabled').waitFor();
    const pixel = () =>
      page.locator('#frame').evaluate(async (img) => {
        await img.decode();
        const c = document.createElement('canvas'),
          ctx = c.getContext('2d');
        ctx.drawImage(img, 0, 0, 1, 1);
        return Array.from(ctx.getImageData(0, 0, 1, 1).data);
      });
    const go = async (i) => {
      await page.fill('#position', String(i));
      await page.press('#position', 'Enter');
      await ready();
    };
    await ready();
    assert.equal(await page.inputValue('#position'), '2');
    const before = await pixel();
    await page.click('#markIn');
    await go(8);
    await page.click('#markOut');
    assert.match(await page.textContent('#meta'), /109/);
    assert.notDeepEqual(await pixel(), before);
    await page.click('#warm');
    await page.waitForFunction(() => document.querySelector('#filled').textContent === '7/7');
    assert.equal(requests.length, 7);
    await page.click('#play');
    await page.waitForFunction(() => document.getElementById('position').value === '5');
    await page.waitForFunction(() => document.getElementById('position').value === '3');
    await page.click('#play');
    await ready();
    assert.equal(requests.length, 7, 'hot loop issued another render request');
    await page.click('#loop');
    await page.click('#play');
    await page.waitForFunction(
      () => document.getElementById('play').getAttribute('aria-pressed') === 'false',
    );
    assert.equal(await page.inputValue('#position'), '8');
    await page.keyboard.press('ArrowLeft');
    await ready();
    assert.equal(await page.inputValue('#position'), '7');
    await page.fill('#seek', '2');
    await ready();
    assert.deepEqual(await pixel(), before);
    await page.click('[data-ev="1"]');
    await ready();
    assert.notDeepEqual(await pixel(), before);
    await page.click('#undo');
    await ready();
    assert.equal(hits.at(-1), 'hit');
    assert.deepEqual(await pixel(), before);
    const rect = await page.locator('#plate').boundingBox();
    const x = rect.x + rect.width * 0.6,
      y = rect.y + rect.height * 0.5;
    await page.mouse.move(x, y);
    await page.mouse.wheel(0, -150);
    await page.waitForFunction(() => document.querySelector('#zoom').getAttribute('aria-pressed') === 'true');
    await ready();
    assert.ok(requests.at(-1).zoom > 2);
    const start = requests.at(-1).center;
    await page.mouse.down();
    await page.mouse.move(x - 60, y + 15, { steps: 5 });
    await page.mouse.up();
    await ready();
    assert.ok(requests.at(-1).center[1] > start[1]);
    assert.ok(await page.locator('#frame').evaluate((i) => i.naturalWidth < 448));
    const exported = page.waitForResponse((r) => r.url() === url + 'export');
    await page.click('#save');
    const { folder } = await (await exported).json();
    const recipe = JSON.parse(fs.readFileSync(path.join(folder, 'recipe.json'), 'utf8'));
    assert.equal(recipe.metadata.frame, 2);
    assert.equal(recipe.metadata.sequence_number, 103);
    assert.deepEqual(recipe.files.expose, [256, 448, 3]);
    // A held crop must stay at its original scale while playback uses overviews.
    const magnification = (selector) =>
      page.locator(selector).evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a);
    await page.click('#pin');
    await page.click('#play');
    await page.waitForFunction(() => document.getElementById('position').value >= 3);
    assert.ok((await magnification('#frame')) > 2);
    assert.equal(await magnification('#hold'), 1);
    // Conversely, a held overview stays magnified while the live side refines.
    await page.click('#pin');
    await page.click('#pin');
    await page.click('#play');
    await ready();
    assert.equal(await magnification('#frame'), 1);
    assert.ok((await magnification('#hold')) > 2);
    await page.click('#pin');
    await page.click('#zoom');
    await ready();
    await go(2);
    assert.deepEqual(await pixel(), before);
    const clear = page.waitForResponse((r) => r.url() === url + 'clear');
    await page.click('#clearCache');
    assert.equal((await (await clear).json()).previews, 0);
    await page.waitForFunction(() => document.getElementById('filled').textContent === '1/7');
    assert.equal(hits.at(-1), 'miss');
    const invalid = await page.evaluate(async () =>
      Promise.all(
        [-1, 12, 1.5, true, '2'].map(
          async (frame) =>
            (
              await fetch('view', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ options: opts, stage: 'expose', frame }),
              })
            ).status,
        ),
      ),
    );
    assert.deepEqual(invalid, [400, 400, 400, 400, 400]);
    await page.click('#fullRange');
    let rejectOld;
    const delayed = new Promise((resolve) => (rejectOld = resolve));
    await page.route('**/view', async (route) => {
      const index = route.request().postDataJSON().frame;
      if (index === 9) await delayed;
      if (index === 5 || index === 9) {
        return route.fulfill({ status: 400, json: { error: 'damaged frame' } });
      }
      return route.continue();
    });
    await page.click('#play');
    await page.waitForFunction(() =>
      document.getElementById('message').textContent.includes('damaged frame'),
    );
    await ready();
    assert.equal(await page.inputValue('#position'), '4', 'stop after all good frames');
    const pending = page.waitForRequest((r) => r.url() === url + 'view' && r.postDataJSON().frame === 9);
    await page.fill('#position', '9');
    await page.press('#position', 'Enter');
    await pending;
    await page.fill('#position', '10');
    await page.press('#position', 'Enter');
    await page.click('#play');
    rejectOld();
    await ready();
    assert.equal(await page.inputValue('#position'), '11', 'a stale failure must not cancel the new seek');
    await page.unroute('**/view');
    await go(2);
    for (const action of ['fit', 'markIn', 'warm']) {
      let release;
      const gate = new Promise((resolve) => (release = resolve));
      await page.route(
        '**/view',
        async (route) => {
          await gate;
          return route.continue();
        },
        { times: 1 },
      );
      const sent = page.waitForRequest((r) => r.url() === url + 'view');
      await page.click('[data-ev="1"]');
      await sent;
      await page.click('[data-ev="0"]');
      if (action === 'fit') await page.keyboard.press('f');
      else await page.click('#' + action);
      release();
      await ready();
      assert.deepEqual(await pixel(), before, 'latest edit survives ' + action);
      if (action === 'warm')
        await page.waitForFunction(
          () => document.querySelector('#warm').getAttribute('aria-pressed') === 'false',
        );
      await page.click('#fullRange');
    }
    await page.click('#cacheSettings summary');
    await page.click('#recommend');
    assert.equal(await page.inputValue('#rawShare'), '85');
    await page.fill('#cacheMB', '80');
    const resized = page.waitForResponse((r) => r.url() === url + 'resize');
    await page.click('#applyCache');
    assert.equal((await (await resized).json()).frame_budget, 68 * 1024 ** 2);
    await ready();
    await page.click('#warm');
    await page.waitForFunction(() => document.querySelector('#resident').textContent === 'RAW 12/12');
    await page.waitForFunction(
      () => document.querySelector('#warm').getAttribute('aria-pressed') === 'false',
    );
    await page.click('#loop');
    await page.click('#play');
    const motion = await page.evaluate(async () => {
      const frames = [];
      const field = document.querySelector('#position'),
        slider = document.querySelector('[data-key="ev"][type=range]');
      const watcher = new MutationObserver(() => frames.push(Number(field.value)));
      watcher.observe(document.querySelector('#frame'), { attributes: true, attributeFilter: ['src'] });
      const start = performance.now();
      while (performance.now() - start < 850) {
        await new Promise((resolve) => requestAnimationFrame(resolve));
        slider.value = String(-2 + Math.floor((performance.now() - start) / 20) * 0.05);
        slider.dispatchEvent(new Event('input', { bubbles: true }));
      }
      watcher.disconnect();
      return frames;
    });
    assert.ok(motion.length >= 4);
    assert.ok(motion.slice(1).every((n, i) => n === (motion[i] + 1) % 12));
    assert.equal(await page.getAttribute('#play', 'aria-pressed'), 'true');
    await page.click('[data-ev="2"]');
    await page.click('#play');
    await ready();
    await go(2);
    assert.notDeepEqual(await pixel(), before);
    assert.equal(requests.at(-1).options.ev, 2);
    await page.uncheck('#liveGrade');
    await page.click('#play');
    await page.click('[data-ev="0"]');
    await ready();
    assert.equal(await page.getAttribute('#play', 'aria-pressed'), 'false');
    for (const width of [1440, 1200, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 820 });
      const overflow = await page.evaluate(() =>
        [...document.querySelectorAll('.workspace,.deck,.bar,.transport,.tools,.segment')]
          .filter((el) => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
          .map((el) => el.id || el.className),
      );
      assert.deepEqual(overflow, [], String(width));
    }
    assert.deepEqual(errors, []);
  } finally {
    if (browser) await browser.close();
    if (child.exitCode === null && child.signalCode === null) {
      const done = once(child, 'exit');
      child.kill();
      await done;
    }
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

const streamFixture = `
import sys
import numpy as np
from pathlib import Path
from arriraw import develop, pipeline, metal
def load(n):
    codes=np.random.default_rng(n).integers(120,3200,(120,192),dtype=np.uint16)
    info=dict(coding="packed13",cfa="RGGB",black_al=256,width=192,height=120,frame=n,frames=8)
    return pipeline.Developer(codes,info)
e=load(0)
if not metal.backend()[0]:
    print("NO_METAL")
    sys.exit(0)
develop.serve(e,dict(mode="direct",options=pipeline.defaults(e.info)),Path(sys.argv[1]),False,
              load=load,stream=True,fps=16)
`;

test(
  'stream reads every frame again and dials use the current reconstruction',
  { skip: process.platform !== 'darwin' },
  async (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pf-stream-test-'));
    const child = spawn(process.env.DEVELOPER_PYTHON || 'python3', ['-B', '-c', streamFixture, dir], {
      stdio: ['ignore', 'pipe', 'inherit'],
    });
    let browser;
    try {
      const { value: url } = await readline
        .createInterface({ input: child.stdout })
        [Symbol.asyncIterator]()
        .next();
      if (url === 'NO_METAL') return t.skip('requires Metal');
      assert.ok(url?.startsWith('http://127.0.0.1:'));
      browser = await chromium.launch({
        executablePath: process.env.CHROMIUM_PATH,
        args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
      });
      const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
      const errors = [],
        views = [];
      page.on('pageerror', (e) => errors.push(e.message));
      page.on('response', (r) => {
        if (r.url() === url + 'view') views.push({ body: r.request().postDataJSON(), h: r.headers() });
      });
      page.setDefaultTimeout(7500);
      await page.goto(url);
      const ready = async () => page.waitForSelector('#save:enabled');
      await ready();
      assert.equal(await page.isChecked('#stream'), true);
      await page.click('#cacheSettings summary');
      await page.check('#highRate');
      await page.waitForSelector('#dialFrame:visible');
      assert.equal(views.at(-1).h['x-rgb'], '[192, 120]');
      const before = views.length;
      const input = async (key, x) =>
        page.evaluate(
          ([key, x]) => {
            const dial = document.querySelector('[data-key="' + key + '"]');
            dial.value = x;
            dial.dispatchEvent(new Event('input'));
          },
          [key, x],
        );
      const preview = page.locator('#dialFrame');
      const original = await preview.screenshot();
      await input('ev', 2);
      await page.waitForTimeout(140);
      assert.ok(!original.equals(await preview.screenshot()));
      assert.equal(views.length, before);
      await input('black', 300);
      await ready();
      assert.equal(views.at(-1).body.options.black[0], 300);
      assert.equal(views.at(-1).body.options.ev, 2);
      await page.click('#loop');
      for (let i = 0; i < 2; i++) {
        views.length = 0;
        await page.click('#play');
        await page.waitForSelector('#play[aria-pressed=false]');
        assert.deepEqual(
          views.map((v) => v.body.frame),
          [0, 1, 2, 3, 4, 5, 6, 7],
        );
        for (const { h } of views) {
          assert.equal(h['x-cache'], 'miss');
          assert.equal(h['x-raw-hit'], 'miss');
          assert.equal(h['x-stream'], '1');
          assert.equal(h['x-resident'], '[]');
          assert.equal(h['x-buffered'], '[]');
        }
      }
      await page.click('#prev');
      await ready();
      assert.equal(views.at(-1).body.frame, 6);
      // Supersede a seek before its response reaches the player.
      let resume;
      const hold = new Promise((resolve) => {
        resume = resolve;
      });
      await page.route(url + 'view', async (route) => {
        if (route.request().postDataJSON().frame === 5) await hold;
        await route.continue();
      });
      const first = page.waitForRequest((r) => r.url() === url + 'view' && r.postDataJSON().frame === 5);
      await page.click('#prev');
      await first;
      await page.click('#prev');
      resume();
      await ready();
      assert.equal(views.at(-1).body.frame, 4);
      await page.unroute(url + 'view');
      await page.click('#next');
      await ready();
      assert.equal(views.at(-1).body.frame, 5);
      assert.equal(views.filter((v) => v.body.frame === 5).length, 3);
      let startPlaying;
      const opening = new Promise((resolve) => {
        startPlaying = resolve;
      });
      await page.route(
        url + 'view',
        async (route) => {
          await opening;
          await route.continue();
        },
        { times: 1 },
      );
      const requested = page.waitForRequest(url + 'view');
      await page.click('#play');
      await requested;
      await input('ev', 1);
      const running = await page.getAttribute('#play', 'aria-pressed');
      startPlaying();
      assert.equal(running, 'true');
      await page.waitForSelector('#play[aria-pressed=false]');
      assert.equal(views.at(-1).body.frame, 7);
      assert.equal(views.at(-1).body.options.ev, 1);
      await input('grain', 0.1);
      await page.waitForSelector('#frame:visible');
      assert.equal(views.at(-1).h['x-rgb'], undefined);
      await input('grain', 0);
      await page.waitForSelector('#dialFrame:visible');
      await page.uncheck('#stream');
      await ready();
      assert.equal(views.at(-1).h['x-stream'], undefined);
      assert.equal(await page.isDisabled('#warm'), false);
      await page.click('#warm');
      await page.waitForSelector('#warm[aria-pressed=false]');
      await page.click('#zoom');
      await page.waitForSelector('#frame:visible');
      const crop = views.at(-1).body.center;
      assert.deepEqual(crop, [0.5, 0.5]);
      await page.click('#zoom');
      await page.waitForSelector('#dialFrame:visible');
      await input('ev', -1);
      await page.click('#zoom');
      await page.waitForSelector('#frame:visible');
      assert.deepEqual(views.at(-1).body.center, crop);
      assert.equal(views.at(-1).body.options.ev, -1);
      assert.ok(await page.isDisabled('#pin'));
      await page.uncheck('#highRate');
      await ready();
      await page.click('#pin');
      assert.ok(await page.isDisabled('#highRate'));
      await page.click('#pin');
      await page.check('#highRate');
      await ready();
      await page.click('#zoom');
      await page.waitForSelector('#dialFrame:visible');
      await page.evaluate(() =>
        document
          .querySelector('#dialFrame')
          .getContext('webgl2')
          .getExtension('WEBGL_lose_context')
          .loseContext(),
      );
      await page.waitForSelector('#frame:visible');
      assert.ok(await page.isDisabled('#highRate'));
      assert.deepEqual(errors, []);
    } finally {
      if (browser) await browser.close();
      if (child.exitCode === null && child.signalCode === null) {
        const done = once(child, 'exit');
        child.kill();
        await done;
      }
      fs.rmSync(dir, { recursive: true, force: true });
    }
  },
);
