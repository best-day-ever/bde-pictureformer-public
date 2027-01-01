// Browser integration with all pixels checked against the OpenEXR 3.5.5 decoder.
// Pass a Pages URL or a file:// URL to a separate --inline build to verify either.
const { chromium } = require('playwright');
const path = require('node:path');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const root = path.resolve(__dirname, '../docs');
const hashes = {
  "light": [
    2048,
    1080,
    "bc22b56daaaf19e75c100ab54e144b46df23289df9cf4bcdc2fdf5555bb48f8e"
  ],
  "stage": [
    2048,
    1080,
    "3d1570633c530aac40f38219b5da8692485a9e656a88b7afdcf647cc90ce9349"
  ],
  "machine": [
    1920,
    800,
    "b6b28b6435925030fad60553209e12925b62e88f96ecdac3b4225a6ca5329808"
  ],
  "shop": [
    2160,
    1080,
    "21ff4d6e42e22163e65ea928e8815f50c79208f28290ba513d33c233c548fcb4"
  ],
  "shanghai": [
    2304,
    1296,
    "d060385a94c3fd87eca3fa3df01878a9288762057460ab5521f3cd03dcadc47e"
  ]
};

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:940}});
    const url = process.argv[2] || 'https://test.invalid/';
    const errors = [];
    const images = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (r.url().endsWith('.exr')) images.push(r.url()); });
    if (!process.argv[2]) {
      await page.route('https://test.invalid/**', r => {
        const name = new URL(r.request().url()).pathname;
        if (name === '/') return r.fulfill({path:path.join(root, 'index.html')});
        if (!Object.keys(hashes).some(key=>name === '/plates/'+key+'.exr')) return r.abort();
        return r.fulfill({path:path.join(root,name)});
      });
    }
    await page.goto(url);
    const settle = () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)))));
    await settle();
    assert.equal(images.length,0);
    const press = key => page.click('[data-plate="'+key+'"]');
    await page.selectOption('#basis','2');
    if (!process.argv[2]) {
      // Truncated bytes must not replace the previous scene.
      await page.route('**/light.exr',r=>r.fulfill({body:'broken'}),{times:1});
      await press('light');
      await page.waitForSelector('#error');
      assert.equal(await page.evaluate(()=>scene),'sphere');
      // Abandon an in-flight download and return to the original scene.
      let resume;
      const wait = new Promise(resolve=>{resume=resolve;});
      await page.route('**/light.exr',async r=>{await wait; await r.abort().catch(()=>{});},{times:1});
      await page.evaluate(()=>{location.hash='light';});
      await page.waitForSelector('[data-plate=light][aria-busy=true]');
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
      await page.waitForTimeout(200);
      await settle();
      const result = await page.evaluate(async () => {
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',nativeRGB));
        return [W,H,Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('')];
      });
      assert.deepEqual(result, expected, key);
      assert.equal(await page.isDisabled('#basis'),key==='shanghai');
      assert.equal(await page.inputValue('#basis'),'0');
      await page.locator('#formed').press('ArrowRight');
      await settle();
      const [shown,pixel] = await page.evaluate(() => [
        $('formed-value').textContent,
        Array.from(renderPanels[0].context.getImageData(point[0],point[1],1,1).data).slice(0,3).join(' / ')
      ]);
      assert.equal(shown,pixel,key);
      if (process.env.PREVIEW_DIR) await page.screenshot({path:path.join(process.env.PREVIEW_DIR,key+'.png')});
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
    await page.click('#reset');
    assert.equal(await page.evaluate(()=>scene),'sphere');
    if (!process.argv[2]) {
      await page.evaluate(()=>{location.hash='machine';});
      await page.waitForFunction(()=>currentPlate==='machine');
      await page.evaluate(()=>{location.hash='';});
      await page.waitForFunction(()=>scene==='sphere');
      await page.goto(pathToFileURL(path.join(root,'index.html')).href);
      await press('light');
      await page.setInputFiles('#plate-file',path.join(root,'plates/light.exr'));
      await page.waitForFunction(()=>currentPlate==='light');
      assert.equal(await page.evaluate(()=>W),2048);
    }
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
}

run().catch(e=>{ console.error(e);process.exitCode=1; });
