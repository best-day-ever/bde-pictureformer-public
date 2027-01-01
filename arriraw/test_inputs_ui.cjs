// Local synthetic camera and RGB fixtures. Never reads a camera file.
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
import locale
import sys
import numpy as np
from pathlib import Path
from arriraw import develop, pipeline
kind = sys.argv[2]
rgb = kind == 'rgb'
info = dict(coding=kind, format='EXR' if rgb else 'DNG', decoder='Fixture', notes=[],
            cfa=None if rgb else 'GRBG', frame=0, width=384, height=256,
            black_counts=[0 if rgb else 1024]*4, white_counts=1 if rgb else 4096,
            wb_gains=[1,1,1] if rgb else [2,1,1.5])
rng = np.random.default_rng(42)
samples = rng.random((256,384,3),dtype=np.float32) if rgb else rng.integers(1014,2401,(256,384),dtype='uint16')
if kind == 'cine_p10':
    info.update(format="Phantom CINE",cfa="GBRG",code_max=1023,black_counts=[64]*4,white_counts=4064,
                frames=24,first_image_no=-12,capture_fps=800,shutter_ns=625000,wb_gains=[1]*3)
    samples=rng.integers(32,1016,(256,384),dtype="uint16")
if kind == 'hde12':
    info.update(format="ARRIRAW 12-bit",container="ARX",cfa_source="header",code_max=4095,
                ei=400,black_counts=[256]*4,white_counts=65503,sequence_number=103,frames=8,
                frame=1,sequence_missing=2,sequence_offset=3)
dev = pipeline.Developer(samples,info)
if kind == 'rgb':
    from arriraw import color, options
    plan = color.Plan(options.Options(ocio_config="studio",input_space="ACEScg",output_space="CIE XYZ-D65 - Scene-referred"),None)
    plan.attach(dev,None)
# Verify Unicode handling even in the C locale.
if rgb:
    locale.setlocale(locale.LC_CTYPE, "C")
develop.serve(dev,dict(mode='direct',options=pipeline.defaults(info),stage={'rgb':'expose','bayer':'negative'}.get(kind)),Path(sys.argv[1]),False)
`;

for (const kind of ['bayer', 'rgb', 'cine_p10', 'hde12'])
  test(kind + ' controls, looks and stage export', async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pictureformer-input-'));
    const child = spawn(process.env.DEVELOPER_PYTHON || 'python3', ['-B', '-c', fixture, dir, kind], {
      stdio: ['ignore', 'pipe', 'inherit'],
      env: { ...process.env, PYTHONUTF8: '0' },
    });
    let browser;
    try {
      const lines = readline.createInterface({ input: child.stdout });
      const { value: url } = await lines[Symbol.asyncIterator]().next();
      assert.ok(url?.startsWith('http://127.0.0.1:'));
      browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
      const page = await browser.newPage({ viewport: { width: 1440, height: 910 } });
      const errors = [];
      page.setDefaultTimeout(7500);
      page.on('pageerror', (e) => errors.push(e.message));
      page.on('request', (r) => {
        if (/^https?:/.test(r.url()) && !r.url().startsWith(url)) errors.push('Unexpected request');
      });
      await page.goto(url);
      const ready = () => page.locator('#save:enabled').waitFor();
      await ready();
      if (kind === 'rgb') {
        assert.equal(await page.inputValue('#inspect'), 'expose');
        assert.equal(JSON.parse(await page.inputValue('#ocioTarget')).dest, 'CIE XYZ-D65 - Scene-referred');
        await page.selectOption('#ocioTarget', { label: 'ACEScct' });
        await ready();
        assert.equal(await page.inputValue('#inspect'), 'ocio');
        assert.equal(await page.inputValue('#output'), 'ocio');
        const exported = page.waitForResponse((r) => r.url() === url + 'export');
        await page.click('#save');
        const { folder } = await (await exported).json();
        const recipe = JSON.parse(fs.readFileSync(path.join(folder, 'recipe.json'), 'utf8'));
        assert.equal(recipe.ocio.output_space, 'ACEScct');
        assert.deepEqual(recipe.files.ocio, [256, 384, 3]);
        await page.selectOption('#ocioTarget', { label: 'Un-tone-mapped' });
        await ready();
        assert.equal(await page.inputValue('#inspect'), 'ocio');
      }
      if (kind === 'bayer') {
        assert.equal(await page.inputValue('#inspect'), 'picture');
        assert.match(await page.textContent('#sourceInfo'), /negative/);
      }
      const cine = kind === 'cine_p10';
      const classic = kind === 'hde12';
      const mosaic = kind === 'bayer' || cine || classic;
      for (const selector of [
        '[data-mode=arri]',
        '[data-mode=spektrafilm]',
        '#recordRoutes',
      ])
        assert.equal(await page.locator(selector).first().isVisible(), false);
      assert.equal(await page.locator('[data-key=ei]').first().isVisible(), classic);
      assert.equal(await page.locator('#method').isVisible(), mosaic);
      assert.equal(await page.locator('#inspect option[value=black]').count(), Number(mosaic));
      assert.equal(await page.locator('#output option[value=log]').count(), 0);
      if (classic) {
        assert.equal(await page.inputValue('[data-key=ei]'), '400');
        assert(Math.abs(Number(await page.inputValue('[data-key=scale]')) - 65535 / 36) < 0.01);
        assert.match(await page.textContent('#meta'), /103/);
        assert.match(await page.textContent('#sourceInfo'), /2 .*3/);
        await page.selectOption('#inspect', 'codes');
        await ready();
        assert.match(await page.textContent('#encoding'), /4095/);
        await page.selectOption('#inspect', 'linear');
        await ready();
      } else assert.equal(await page.inputValue('[data-key=scale]'), cine ? '4000' : mosaic ? '3072' : '1');
      await page.click('[data-mode=manual]');
      await ready();
      if (classic) assert.equal(await page.inputValue('[data-key=ei]'), '800');
      if (mosaic) {
        await page.selectOption('#method', 'tile');
        await ready();
      }
      await page.click('[data-preset=ratio]');
      await ready();
      assert.equal(await page.inputValue('#output'), 'ratio');
      if (cine) {
        const meta = await page.textContent('#meta');
        for (const tag of ['-12', '800', '0.625']) assert(meta.includes(tag));
        await page.selectOption('#inspect', 'codes');
        await ready();
        assert.match(await page.textContent('#encoding'), /1023/);
        await page.selectOption('#inspect', 'linear');
        await ready();
      }
      await page.selectOption('#inspect', 'reconstruct');
      await ready();
      const exported = page.waitForResponse((r) => r.url() === url + 'export');
      await page.click('#save');
      const res = await exported;
      assert.ok(res.ok());
      const { folder } = await res.json();
      const recipe = JSON.parse(fs.readFileSync(path.join(folder, 'recipe.json'), 'utf8'));
      assert.equal(recipe.metadata.coding, kind);
      if (kind === 'rgb') assert.equal(recipe.ocio.view, 'Un-tone-mapped');
      assert.deepEqual(recipe.files.reconstruct, mosaic ? [128, 192, 3] : [256, 384, 3]);
      assert.deepEqual(recipe.settings.wb, [1, 1, 1]);
      assert.deepEqual(errors, []);
    } finally {
      if (browser) await browser.close();
      if (child.exitCode === null && child.signalCode === null) {
        const closed = once(child, 'exit');
        child.kill();
        await closed;
      }
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });
