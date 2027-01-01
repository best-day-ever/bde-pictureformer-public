// Browser integration with all RGB values independently computed from the original visible Bayer planes.
// Pass a Pages URL or a file:// URL to a separate --inline build to verify either.
const { chromium } = require('playwright');
const path = require('node:path');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const root = path.resolve(__dirname, '../docs');
const hashes = {
  neon: [1536,1280,'7df36b123f981dd80f6c5fb07e6cc6835afc492993470405f748b8ff67efeaf9'],
  leaves: [1728,1296,'5967c320dc02330125fcb590c03581c2dbf1ded3acaf33114d5486b0a2de9f2b'],
  seoul: [1728,1728,'491afb4132bf147ed332b0552c5e9bdd228c37621558d173378ef5b01ce9c1d0'],
  plumage: [2048,1536,'ca36e3c906e841918db491f9c709573e73c6fb7bfe0cd5ed6664bbd919d99852']
};

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:940}});
    const url = process.argv[2] || 'https://test.invalid/';
    const errors = [];
    const images = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (r.url().endsWith('.raw')) images.push(r.url()); });
    if (!process.argv[2]) {
      await page.route('https://test.invalid/**', r => {
        const name = new URL(r.request().url()).pathname;
        if (name === '/') return r.fulfill({path:path.join(root, 'index.html')});
        if (!Object.keys(hashes).some(key=>name === '/plates/'+key+'.raw')) return r.abort();
        return r.fulfill({path:path.join(root,name)});
      });
    }
    await page.goto(url);
    const settle = () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)))));
    await settle();
    assert.equal(images.length,0);
    const buttons = await page.locator('[data-plate]').evaluateAll(nodes=>nodes.map(n=>n.dataset.plate));
    assert.deepEqual(buttons.sort(),Object.keys(hashes).sort());
    const press = key => page.click('[data-plate="'+key+'"]');
    await page.selectOption('#basis','2');
    if (!process.argv[2]) {
      // Truncated bytes must not replace the previous scene.
      await page.route('**/neon.raw',r=>r.fulfill({body:'broken'}),{times:1});
      await press('neon');
      await page.waitForSelector('#error');
      assert.equal(await page.evaluate(()=>scene),'sphere');
      // Abandon an in-flight download and return to the original scene.
      let resume;
      const wait = new Promise(resolve=>{resume=resolve;});
      await page.route('**/neon.raw',async r=>{await wait; await r.abort().catch(()=>{});},{times:1});
      await page.evaluate(()=>{location.hash='neon';});
      await page.waitForSelector('[data-plate=neon][aria-busy=true]');
      await page.click('[data-scene=sphere]');
      assert.equal(await page.evaluate(()=>location.hash),'');
      resume();
      await settle();
      assert.equal(await page.evaluate(()=>scene),'sphere');
      assert.equal(await page.textContent('#load-status'),'');
    }
    for (const [key,expected] of Object.entries(hashes)) {
      await press(key);
      await page.waitForFunction(k=>currentPlate===k||!$('error').hidden,key,{timeout:60000});
      assert.equal(await page.isVisible('#error'),false,key);
      await page.waitForFunction(()=>renderPanels[0].drawn===frameKey('pf',settings()));
      await settle();
      const result = await page.evaluate(async () => {
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',nativeRGB));
        return [W,H,Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('')];
      });
      assert.deepEqual(result, expected, key);
      assert.equal(await page.isDisabled('#basis'),true);
      assert.equal(await page.inputValue('#basis'),'0');
      assert.equal(await page.evaluate(()=>sourceInput()),0);
      assert.equal(await page.isVisible('#site-probe'),true);
      if (key === 'neon') {
        await page.evaluate(()=>setPoint(673,417));
        await settle();
        const digits = async () => (await page.textContent('#site-values')).match(/\d+/g).map(Number);
        assert.deepEqual(await digits(),[1772,256,4848,4464]);
        assert.equal(await page.evaluate(()=>nativeRGB[(417*W+673)*3+2]),Math.fround(-256/15871));
        assert.ok(await page.textContent('#site-warning'));
        await page.fill('#exposure','2');
        await settle();
        assert.deepEqual(await digits(),[1772,256,4848,4464]);
        await page.fill('#exposure','0');
      }
      await page.locator('#formed').press('ArrowRight');
      await settle();
      await page.waitForFunction(()=>renderPanels[0].drawn===frameKey('pf',settings()));
      const [shown,pixel] = await page.evaluate(() => [
        $('formed-value').textContent,
        Array.from(renderPanels[0].context.getImageData(point[0],point[1],1,1).data).slice(0,3).join(' / ')
      ]);
      assert.equal(shown,pixel,key);
      if (process.env.PREVIEW_DIR) await page.screenshot({path:path.join(process.env.PREVIEW_DIR,key+'.png')});
      if (key === 'seoul') {
        await page.setViewportSize({width:1440,height:768});
        await page.click('[data-view=wipe]');
        await page.locator('#wiper').press('Home');
        await page.locator('#wiper').press('Shift+ArrowRight');
        await page.locator('#wiper').press('Shift+ArrowRight');
        const [canvas,handle] = await Promise.all(['#formed','#wiper'].map(id=>page.locator(id).boundingBox()));
        assert.ok(Math.abs((handle.x+handle.width/2-canvas.x)/canvas.width - 0.2) < 0.002);
        await page.click('[data-view=single]');
        await page.setViewportSize({width:1360,height:940});
      }
      console.log(key, result[0],result[1],'all source samples match, probe',shown);
    }
    await page.click('#zoom');
    await settle();
    await page.evaluate(()=>$('formed').closest('.mat').scrollTo(360,250));
    await settle();
    const before = await page.evaluate(()=>viewportCenter());
    await page.click('[data-view=compare]');
    await settle();
    const after = await page.evaluate(()=>viewportCenter());
    assert(before.every((v,i)=>Math.abs(v-after[i])<2));
    assert.equal(await page.locator('#formed').evaluate(c=>c.clientWidth===c.width),true);
    await page.evaluate(()=>$('formed').closest('.mat').scrollTo(222,133));
    await settle();
    const offsets = await page.evaluate(()=>renderPanels.map(p=>p.canvas.closest('.mat').scrollLeft));
    assert.deepEqual(offsets,[222,222]);
    await page.click('[data-scene=wedge]');
    await settle();
    assert.equal(await page.inputValue('#basis'),'2');
    assert.equal(await page.evaluate(()=>W),640);
    assert.ok(await page.isHidden('#site-probe'));
    assert.equal(await page.evaluate(()=>mosaic),null);
    await page.click('#reset');
    assert.equal(await page.evaluate(()=>scene),'sphere');
    if (!process.argv[2]) {
      await page.evaluate(()=>{location.hash='leaves';});
      await page.waitForFunction(()=>currentPlate==='leaves');
      await page.evaluate(()=>{location.hash='';});
      await page.waitForFunction(()=>scene==='sphere');
      await page.goto(pathToFileURL(path.join(root,'index.html')).href);
      await press('neon');
      await page.setInputFiles('#plate-file',path.join(root,'plates/neon.raw'));
      await page.waitForFunction(()=>currentPlate==='neon');
      assert.equal(await page.evaluate(()=>W),1536);
    }
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
}

run().catch(e=>{ console.error(e);process.exitCode=1; });
