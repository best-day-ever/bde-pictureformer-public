// Run against generated, hosted or standalone articles. Verify the source
// samples separately from the browser, including the demosaic filter border.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const root = path.resolve(__dirname, '../docs');
const sizes = {light:[2048,1080], shop:[2160,1080], machine:[1920,800], shanghai:[2304,1296]};

function verifyCrop(key, {x,y,w,h,plate,border,digest}) {
  const [width,height] = sizes[plate];
  const exr = fs.readFileSync(path.join(root,'plates',plate+'.exr'));
  const stride = 8 + width*6, first = exr.length - stride*height;
  const bytes = fs.readFileSync(path.join(root,'studies',key+'.bin'));
  assert.equal(bytes.length, (w+2*border)*(h+2*border)*6);
  assert.equal(createHash('sha256').update(bytes).digest('hex'), digest);
  let cursor = 0;
  for (let row=y-border; row<y+h+border; row++) {
    const start = first+row*stride;
    assert.equal(exr.readInt32LE(start),row);
    for (let col=x-border; col<x+w+border; col++) {
      for (let c=2; c>=0; c--) {
        assert.equal(bytes.readUInt16LE(cursor),exr.readUInt16LE(start+8+2*(c*width+col)));
        cursor+=2;
      }
    }
  }
}

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport:{width:375,height:812}});
    const url = process.argv[2] || 'https://test.invalid/why.html';
    const requests = [], errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (/^https?:/.test(r.url())) requests.push(r.url()); });
    if (!process.argv[2]) {
      await page.route('https://test.invalid/**', r => {
        const name = new URL(r.request().url()).pathname;
        if (name!=='/why.html' && !/^\/studies\/[a-z]+\.bin$/.test(name)) return r.abort();
        return r.fulfill({path:path.join(root,name)});
      });
      // A damaged crop must never enter the viewer. Retrying gets clean data.
      await page.route('**/skyline.bin', r => {
        const data = fs.readFileSync(path.join(root,'studies/skyline.bin'));
        data[8] ^= 1;
        return r.fulfill({body:data});
      }, {times:1});
    }
    await page.goto(url);
    const metadata = await page.evaluate(() => Object.entries(studies).map(([key,{inline,...info}])=>[key,info]));
    assert.equal(metadata.length,5);
    assert.equal(requests.filter(u=>u.includes('/studies/')).length,0);
    for (const [key,info] of metadata) {
      verifyCrop(key, info);
      const group = page.locator('#'+key);
      await group.scrollIntoViewIfNeeded();
      if (key==='skyline' && !process.argv[2]) {
        await group.locator('.study-loader button').click();
      }
      const frame = group.locator('.study-frame');
      const settled = () => group.locator('.study-frame[aria-busy=false]').waitFor({state:'visible'});
      await settled();
      const cut = group.locator('.wipe');
      await cut.press('Home');
      assert.equal(await cut.inputValue(),'0');
      await cut.press('ArrowRight');
      assert.equal(await cut.inputValue(),'1');
      await group.locator('.view-left').click();
      assert.equal(await cut.inputValue(),'100');
      await group.locator('[data-at="50"]').click();
      assert.equal(await cut.inputValue(),'50');
      const box = await frame.boundingBox();
      await page.mouse.click(box.x+box.width*.72,box.y+box.height*.35);
      assert(Math.abs(Number(await cut.inputValue())-72)<3);
      const exposure = group.locator('.ev-line input');
      const imageDigest = () => frame.locator('canvas').evaluateAll(async canvases=>Promise.all(canvases.map(async c=>{
        const pixels = c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',pixels)));
      })));
      const original = await imageDigest();
      assert.notDeepEqual(original[0],original[1],key);
      if (key==='eyepiece') {
        const spot = await group.locator('.spot span').evaluateAll(nodes=>nodes.map(el=>el.textContent.match(/\d+/g).map(Number)));
        assert.deepEqual(spot,[[253,219,194],[253,218,145]]);
      }
      if (key==='leds'||key==='eyepiece') {
        await group.getByRole('checkbox').check();
        await settled();
        const alternate = await imageDigest();
        assert.notDeepEqual(alternate[0],original[0]);
        assert.deepEqual(alternate[1],original[1]);
        await group.getByRole('checkbox').uncheck();
      }
      const initial = await exposure.inputValue();
      await exposure.fill('4');
      await exposure.fill('-1.375');
      await settled();
      const next = await imageDigest();
      assert.notDeepEqual(next[0],original[0]);
      assert.notDeepEqual(next[1],original[1]);
      const link = new URL(await group.getByRole('link').getAttribute('href'),url);
      assert.equal(link.searchParams.get('ev'),'-1.375');
      assert.equal(link.searchParams.get('wipe'),key==='backlight'?'aces-pf':'base-pf');
      assert.equal(link.hash,'#'+info.plate);
      await exposure.fill(initial);
      await settled();
      assert.deepEqual(await imageDigest(),original);
      assert.equal(await group.evaluate(e => e.scrollWidth<=e.clientWidth),true);
    }
    if (url.startsWith('file:')) assert.deepEqual(requests,[]);
    assert(!requests.some(r=>/\.exr|raw\.githubusercontent/.test(r)));
    assert.deepEqual(errors,[]);
    console.log('Five exact EXR crops, split controls, signed samples, demosaic options, exposure and navigation passed.');
  } finally { await browser.close(); }
}
run().catch(e=>{ console.error(e); process.exitCode=1; });
