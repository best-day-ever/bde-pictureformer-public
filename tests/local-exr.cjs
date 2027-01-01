// Run with Playwright, Chromium and Python with OpenEXR and NumPy.
// A file:// build exercises the GPU. An isolated HTTPS page forces CPU fallback.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {pathToFileURL} = require('node:url');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright');

const root = path.resolve(__dirname, '../docs');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pf-exr-'));
const fixture = file => path.join(dir, file);

async function check(browser, gpu) {
  const page = await browser.newPage();
  const errors = [], requests = [];
  page.on('pageerror', e => errors.push(e.message));
  let url = process.argv[2] || pathToFileURL(path.join(root, 'index.html')).href;
  if (!gpu) {
    await page.addInitScript(() => Object.defineProperty(navigator, 'gpu', {value:undefined}));
    url = 'https://test.invalid/';
    await page.route(url, route => route.fulfill({path:path.join(root, 'index.html')}));
  }
  await page.goto(url);
  page.on('request', r => { if (/^https?:/.test(r.url())) requests.push(r.url()); });
  const settle = () => page.waitForFunction(() => !pending &&
    renderPanels.every(p => p.figure.hidden || p.drawn === frameKey(p.id, settings())));
  const source = () => page.evaluate(() => [W,H,...nativeRGB.slice(0,3)]);
  const pixel = () => page.evaluate(() => renderPanels.map(p =>
    [...p.context.getImageData(0,0,1,1).data].slice(0,3)));
  const load = async name => {
    await page.setInputFiles('#local-file', fixture(name));
    await settle();
    assert.equal(await page.isVisible('#error'), false, name);
    assert.equal(await page.textContent('#scene-title'), name);
  };
  if (gpu) await page.evaluate(() => {
    // A slow adapter must still submit the first full frame to the GPU.
    const create = createPictureGPU;
    window.firstFrameSubmissions = 0;
    createPictureGPU = async () => {
      createPictureGPU = create;
      await new Promise(resolve => setTimeout(resolve,300));
      const renderer = await create();
      const render = renderer.render;
      renderer.render = (...args) => { window.firstFrameSubmissions++; return render(...args); };
      return renderer;
    };
  });
  const chooser = page.waitForEvent('filechooser');
  await page.click('#open-exr');
  await (await chooser).setFiles(fixture('layer.exr'));
  await settle();
  assert.deepEqual(await source(), [37,19,-.125,Math.fround(.18),8]);
  assert.equal(await page.evaluate(() => nativeRGB.at(-1)), .5);
  assert.equal(await page.inputValue('#inputSpace'), '2');
  assert.equal(await page.evaluate(() => !!localPlate.gpu), gpu);
  if (gpu) assert.equal(await page.evaluate(() => window.firstFrameSubmissions),1);
  assert.equal(await page.isVisible('#download-plate'), false);

  await page.selectOption('#look', '1.16');
  assert.equal(await page.inputValue('#contrast'), '1.16');
  await page.fill('#contrast','1.11');
  await page.fill('#flight','-0.42');
  await page.fill('#exposure','-1.25');
  await page.selectOption('#inputSpace','5');
  await page.selectOption('#basis','4');
  await page.click('[data-drt=aces]');
  await settle();
  const before = await pixel();
  const expected = await page.evaluate(() => {
    const rgb = [-.125,Math.fround(.18),8];
    const pfValue = pf(...rgb,-1.25,1.11,.14,-.42,5,4,0);
    const ref = referencePixel('aces',2,-1.25)(...decodeRGB(...rgb,5));
    return [pfValue.map(displayByte),ref.map(displayByte)];
  });
  assert.deepEqual(before, expected);
  await page.click('#swap');
  await settle();
  assert.deepEqual(await pixel(),before.reverse());
  assert.equal(page.url().includes('layer'),false);
  const download = page.waitForEvent('download');
  await page.click('#save-png');
  const png = await download;
  assert.equal(png.suggestedFilename(), 'layer-Pictureformer.png');
  const bytes = fs.readFileSync(await png.path());
  assert.deepEqual([bytes.readUInt32BE(16), bytes.readUInt32BE(20)], [37,19]);
  await page.selectOption('#layer','1');
  await settle();
  assert.deepEqual(await source(), [37,19,1,2,3]);
  assert.equal(await page.inputValue('#inputSpace'),'5');

  // A dropped image can replace a same-size source while a render is pending.
  await page.evaluate(encoded => {
    const dt = new DataTransfer();
    dt.items.add(new File([Uint8Array.from(atob(encoded), c=>c.charCodeAt(0))],'local.exr'));
    document.body.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:dt}));
  },fs.readFileSync(fixture('multi.exr'),'base64'));
  await settle();
  assert.deepEqual(await source(),[37,19,-.125,Math.fround(.18),8]);
  assert.equal(await page.isDisabled('#basis'),true);
  assert.equal(await page.isVisible('#assumption'),true);
  await page.selectOption('#layer','1');
  await settle();
  assert.deepEqual(await source(),[18,22,2,3,4]);

  await load('mixed.exr');
  assert.deepEqual(await source(),[37,19,.25,.5,1]);
  assert.equal(await page.isVisible('#layer'),true);
  assert.equal(await page.locator('#layer option').count(),1);
  await load('dwa.exr');
  assert.deepEqual((await source()).slice(0,2),[93,85]);
  await load('tile.exr');
  assert.deepEqual(await source(),[37,19,1,2,3]);
  const last = await pixel();
  for (const bad of ['gray.exr','nan.exr','large.exr','truncated.exr','invalid.exr']) {
    await page.setInputFiles('#local-file',fixture(bad));
    await settle();
    assert.equal(await page.isVisible('#error'),true,bad);
    assert.deepEqual(await pixel(),last);
    assert.equal(await page.textContent('#scene-title'),'tile.exr');
  }
  await page.click('[data-view=baseline]');
  await page.setViewportSize({width:375,height:860});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),375);
  if (gpu) {
    // Simulate device loss after successfully uploading a frame.
    await page.evaluate(()=>localPlate.gpu.destroy());
    await page.fill('#exposure','0.25');
    await settle();
    assert.equal(await page.evaluate(()=>localPlate.cpu),true);
    assert.deepEqual((await pixel())[1], await page.evaluate(()=>pf(1,2,3,.25,1.11,.14,-.42,0,0,0).map(displayByte)));
    if (process.env.WEBGPU_4K === '1') {
      await page.click('#reset');
      await load('4k.exr');
      assert.deepEqual((await source()).slice(0,3),[4097,2161,-.125]);
      assert.equal(await page.evaluate(() => !!localPlate.gpu),true);
    }
  }
  await page.evaluate(() => {
    openLocal(localPlate.file);
    $('reset').click();
  });
  await settle();
  assert.deepEqual(await page.evaluate(()=>[W,H,localPlate,scene]),[640,400,null,'sphere']);
  assert.deepEqual(errors,[]);
  assert.deepEqual(requests,[]);
  await page.close();
  console.log((gpu ? 'WebGPU' : 'CPU') + ' import, layers, signed data, wipe, PNG, invalid input and privacy passed');
}

(async () => {
  let browser;
  try {
    execFileSync(process.env.PYTHON || 'python3', [path.join(__dirname,'exr_fixtures.py'),dir]);
    fs.writeFileSync(fixture('invalid.exr'),'Not an image');
    fs.writeFileSync(fixture('truncated.exr'),fs.readFileSync(fixture('tile.exr')).subarray(0,-100));
    const args = ['--enable-unsafe-webgpu'];
    if (process.env.WEBGPU_ANGLE) args.push('--use-angle=' + process.env.WEBGPU_ANGLE);
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args});
    await check(browser,true);
    await check(browser,false);
  } finally {
    await browser?.close();
    fs.rmSync(dir,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
