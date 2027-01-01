// Use the opt-in Python environment and local Chromium. Supply a public MXF to
// check the full-size UI manually, or omit it to test exports on synthetic data.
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
from arriraw import develop, pipeline, film_layers
assert film_layers.available(), film_layers.INSTALL
info=dict(cfa='RGGB', black_al=256, max_al=5119, frame=0, width=384, height=256, sensor='Synthetic', texture='')
codes = np.random.default_rng(42).integers(140,2401,(256,384),dtype='uint16')
dev = pipeline.Developer(codes,info)
develop.serve(dev,dict(mode='spektrafilm',options=pipeline.defaults(info,'spektrafilm')),Path(sys.argv[1]),False)
`;
async function run() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'film-pair-'));
  const mxf = process.argv[2];
  const args = mxf
    ? ['-B','arriraw/film_layers.py',mxf,'--folder',dir,'--no-browser']
    : ['-B','-c',fixture,dir];
  const child = spawn(process.env.DEVELOPER_PYTHON || 'python3', args, {stdio:['ignore','pipe','inherit']});
  let browser;
  try {
    const lines = readline.createInterface({input:child.stdout});
    const {value:url} = await lines[Symbol.asyncIterator]().next();
    assert.ok(url?.startsWith('http://127.0.0.1:'));
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    const page = await browser.newPage({viewport:{width:1600,height:1000}});
    const errors = [];
    let pairs = 0;
    page.setDefaultTimeout(75000);
    page.on('pageerror', e=>errors.push(String(e)));
    page.on('request', r=>{
      if (/^https?:/.test(r.url()) && !r.url().startsWith(url)) errors.push('Unexpected request');
      if (r.url().endsWith('/pair')) pairs++;
    });
    const ready = async () => {
      await page.waitForFunction(()=>!document.getElementById('save').disabled ||
        document.getElementById('message').textContent.toLowerCase().includes('error'));
      assert.ok(await page.isEnabled('#save'),await page.textContent('#message'));
      await page.evaluate(()=>Promise.all(Array.from(document.images).filter(i=>!i.hidden && i.src).map(i=>i.decode())));
    };
    const click = async id => {await page.click(id); await ready();};
    const select = async (id,val) => {await page.selectOption(id,val); await ready();};
    const pixels = () => page.evaluate(async () => Promise.all(['hold','frame'].map(async id=>{
      const img = document.getElementById(id);
      if (img.hidden) return null;
      await img.decode();
      const c = document.createElement('canvas');
      c.width=img.naturalWidth;
      c.height=img.naturalHeight;
      c.getContext('2d').drawImage(img,0,0);
      const data=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
      return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data))).join(',');
    })));
    await page.goto(url);
    await ready();
    assert.ok(await page.isVisible('#wipe'));
    assert.equal(await page.inputValue('#comparison'),'fit');
    const before = await pixels();
    assert.ok(before.every(Boolean));
    assert.notEqual(...before);
    console.log('Initial pair',await page.textContent('#pairStats'));
    if (process.env.PREVIEW_DIR) await page.screenshot({path:path.join(process.env.PREVIEW_DIR,'layers.png')});
    const start = pairs;
    await page.fill('#wipe','37');
    await page.locator('#wipe').press('x');
    assert.deepEqual(await pixels(),before.slice().reverse());
    await page.locator('#wipe').press('a');
    assert.deepEqual(await pixels(),[null,before[0]]);
    await click('[data-pair-view=b]');
    assert.deepEqual(await pixels(),[null,before[1]]);
    await click('#swap');
    assert.deepEqual(await pixels(),before);
    assert.equal(pairs,start);
    await click('[data-ev="2"]');
    const higher=await pixels();
    assert.ok(higher.every((digest,i)=>digest!==before[i]));
    assert.equal(await page.inputValue('#wipe'),'37');
    await select('#comparison','matrix');
    const matrix=await pixels();
    assert.equal(matrix[0],higher[0]);
    assert.notEqual(matrix[1],higher[1]);
    await select('#comparison','round');
    await click('#undo');
    assert.equal(await page.inputValue('#comparison'),'matrix');
    assert.deepEqual(await pixels(),matrix);
    await click('#redo');
    assert.equal(await page.inputValue('#comparison'),'round');
    await click('#zoom');
    await page.waitForFunction(()=>document.getElementById('frame').naturalWidth < 380);
    await select('#inspect','sf_layers');
    await select('#inspect','sf_negative');
    await select('#inspect','sf_print');
    await select('#inspect','sf_mask');
    await select('#inspect','sf_input');
    if (!mxf) {
      await click('#save');
      const recipe = JSON.parse(fs.readFileSync(path.join(dir,fs.readdirSync(dir)[0],'recipe.json')));
      assert.equal(recipe.comparison,'round');
      assert.deepEqual(recipe.files,{native_sf_input:[256,384,3],round_sf_input:[256,384,3]});
    }
    await click('[data-mode=direct]');
    await click('#pin');
    const pinned=(await pixels())[0];
    assert.ok(pinned);
    await click('[data-mode=spektrafilm]');
    assert.equal(await page.inputValue('#comparison'),'round');
    await select('#comparison','fit');
    await select('#inspect','spektrafilm');
    for (const width of [1920,1366,1200,1024,768,610,390,320]) {
      await page.setViewportSize({width,height:820});
      const overflow = await page.evaluate(()=>Array.from(document.querySelectorAll(
        'body,header,.workspace,aside,.railTitle,.bar,.actions,.bench,.segment,.inside,.tools,.pair,#filmLayers,#pairStats'
      )).filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+2).map(el=>[el.id||el.className,el.scrollWidth,el.clientWidth]));
      assert.deepEqual(overflow,[],String(width));
    }
    await click('[data-mode=direct]');
    assert.deepEqual((await pixels())[0],pinned);
    assert.deepEqual(errors,[]);
    console.log('Coupled RAW settings, wipe, swap, solo, controls, history, crop, stages, held image and eight widths passed');
  } finally {
    if (browser) await browser.close();
    if (child.exitCode===null && child.signalCode===null) {
      const exited = once(child,'exit');
      child.kill('SIGTERM');
      await exited;
    }
    fs.rmSync(dir,{recursive:true,force:true});
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
