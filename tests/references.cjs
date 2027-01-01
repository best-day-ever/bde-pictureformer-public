// Check included display transforms, plus any supplied in a local build.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '../docs');

// OCIO 2.5.2 CPU outputs for 18% grey, saturated red and a signed patch.
// Rec.709 gamma 2.4, before browser encoding. See check_references.py.
const patches = {
  aces: [[.383116,.383117,.383117],[.781861,.139333,.092512],[.068326,.27817,.534922]],
  reveal: [[.400043,.400043,.400043],[.713411,.130578,.095364],[.087916,.302444,.577834]],
  k1s1: [[.398471,.398471,.398471],[.761658,.075472,.101573],[0,.273363,.596878]],
  agx: [[.489408,.489406,.48944],[.865386,.264541,.174588],[0,.406811,.69855]],
  spektrafilm: [[.477465,.480308,.480870],[.621793,.213590,.099177],[.115564,.359324,.540734]],
  tcam: [[.416898,.416899,.416899],[.866441,.091531,.084245],[0,.30453,.660568]]
};

// Same signed triplet in AWG3, AWG4 and Rec.2020. AIO D65 -> linear Rec.709
// followed by each independent OCIO processor in check_references.py.
const wide = {
  aces: [[0,.180680,.476038],[0,.243657,.474218],[0,.304695,.485216]],
  reveal: [[.005720,.226554,.460682],[.005744,.262886,.469313],[.004325,.317745,.515584]],
  k1s1: [[0,0,.634780],[0,.173435,.622341],[0,.291196,.615943]],
  agx: [[0,.336439,.649483],[0,.417807,.652880],[0,.444626,.666882]],
  spektrafilm: [[.077295,.172438,.415629],[.075549,.301356,.460980],[.084243,.369794,.500603]],
  tcam: [[0,0,.716648],[0,.233410,.698777],[0,.319092,.689164]]
};

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1024}});
    const url = process.argv[2] || 'https://test.invalid/';
    const errors = [], external = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => {
      if (/^https?:/.test(r.url()) && new URL(r.url()).origin !== new URL(url).origin) external.push(r.url());
    });
    if (!process.argv[2]) {
      await page.route('https://test.invalid/**', r => {
        const name = new URL(r.request().url()).pathname;
        if (name === '/') return r.fulfill({path:path.join(root, 'index.html')});
        if (name === '/plates/light.exr' || name === '/spektrafilm/500T-2383_LogC4_Rec709.cube') return r.fulfill({path:path.join(root, name)});
        return r.abort();
      });
    }
    await page.goto(url);
    const settle = () => page.waitForFunction(() => renderPanels.every(p => p.figure.hidden ||
      p.drawn === frameKey(p.id, settings())));
    const choose = id => page.click('[data-drt=' + id + ']');
    const pixel = () => page.evaluate(() => renderPanels.map(p =>
      Array.from(p.context.getImageData(point[0],point[1],1,1).data).slice(0,3).join(' / ')));
    const sample = async () => {
      await page.evaluate(() => { setPoint(W/2, H/2); });
      await page.evaluate(() => new Promise(resolve=>requestAnimationFrame(()=>resolve(true))));
      const pixels = await pixel();
      assert.deepEqual(await page.evaluate(()=>renderPanels.map(p=>p.output.textContent)), pixels);
      return pixels;
    };
    await settle();
    assert.deepEqual(external, []);
    const available = await page.evaluate(() => Object.keys(views).filter(isReference));
    if (!process.argv[2]) assert.deepEqual(available, ['aces', 'spektrafilm']);
    for (const id of available) {
      const expected = patches[id];
      await choose(id);
      await page.waitForFunction(id => ready(id) || failedTables.has(id), id, {timeout:45000});
      assert.equal(await page.evaluate(id=>ready(id),id),true,id);
      await settle();
      const actual = await page.evaluate(id => {
        const ref = referencePixel(id, 1, 0);
        return [ref(.18,.18,.18),ref(1,0,0),ref(-.02,.08,.52)];
      },id);
      actual.flat().forEach((value,i)=>assert.ok(Math.abs(value-expected.flat()[i])<.0002, id));
      const signed = await page.evaluate(id => [2,3,4].map(origin =>
        referencePixel(id, origin, 1)(-.01,.04,.26)), id);
      signed.flat().forEach((value,i)=>assert.ok(Math.abs(value-wide[id].flat()[i])<.0002, id));
      console.log(id, await sample());
    }
    assert.equal(await page.evaluate(()=>view),'wipe');
    assert.deepEqual(external, []);
    await page.selectOption('#side-a','aces');
    await settle();
    const before = await sample();
    assert.notEqual(before[0],before[1]);
    await page.click('#swap');
    await settle();
    assert.deepEqual(await sample(), before.slice().reverse());
    // Swap with two external views. The model's controls must not affect them.
    await page.locator('#formed').focus();
    await page.keyboard.press('x');
    await settle();
    assert.deepEqual(await sample(),before);
    await page.selectOption('#look','1.34');
    await page.selectOption('#basis','4');
    await page.selectOption('#inspect','1');
    await settle();
    assert.deepEqual(await sample(),before);
    await page.fill('#exposure','2');
    await settle();
    (await sample()).forEach((value,i)=>assert.notEqual(value,before[i]));
    await page.selectOption('#origin','0');
    assert.ok(await page.isVisible('#assumption'));
    await page.click('#reset');
    await page.click('[data-plate=light]');
    await page.waitForFunction(()=>currentPlate==='light');
    await choose('spektrafilm');
    await settle();
    await sample();
    const box = await page.locator('#stage').boundingBox();
    const handle = await page.locator('#wiper').boundingBox();
    const y = handle.y+handle.height/2;
    await page.mouse.move(handle.x+handle.width/2,y);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.72,y,{steps:5});
    await page.mouse.up();
    assert.equal(await page.getAttribute('#wiper','aria-valuenow'),'72');
    const hit = () => page.evaluate(() => {
      const {x,y,width,height} = $('stage').getBoundingClientRect();
      return [.62,.81].map(u => document.elementFromPoint(x+u*width,y+height*.4).id);
    });
    assert.deepEqual(await hit(),['formed','reference']);
    await page.locator('#wiper').press('Shift+ArrowLeft');
    assert.equal(await page.getAttribute('#wiper','aria-valuenow'),'62');
    if (process.env.PREVIEW_DIR) await page.screenshot({path:path.join(process.env.PREVIEW_DIR,'wipe.png')});
    await page.click('#zoom');
    await page.evaluate(()=>$('reference').closest('.mat').scrollTo(168,196));
    await page.waitForFunction(()=> $('formed').closest('.mat').scrollLeft === 168);
    assert.deepEqual(await page.evaluate(()=>renderPanels.map(p=>{
      const {x,y} = p.canvas.getBoundingClientRect();return [x,y];
    }).reduce(([x,y],[a,b])=>[x-a,y-b])), [0,0]);
    await page.click('#zoom');
    for (const mode of ['single','compare','baseline','wipe']) {
      await page.click('[data-view='+mode+']');
      await settle();
      assert.deepEqual(await page.evaluate(()=>renderPanels.map(p=>!p.figure.hidden)),
        [mode!=='baseline',mode!=='single']);
    }
    await page.setViewportSize({width:375,height:860});
    await page.locator('#wiper').press('Home');
    assert.deepEqual(await hit(),['reference','reference']);
    await page.locator('#wiper').press('End');
    assert.deepEqual(await hit(),['formed','formed']);
    await page.locator('#wiper').dblclick();
    assert.equal(await page.getAttribute('#wiper','aria-valuenow'),'50');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),375);
    if (process.env.PREVIEW_DIR) await page.screenshot({path:path.join(process.env.PREVIEW_DIR,'mobile.png')});
    // Supersede an expensive render mid-flight, then wait for the newest pair.
    await choose('aces');
    await page.waitForFunction(()=>jobs.size > 0);
    await page.fill('#exposure','-1.5');
    await page.click('#swap');
    await settle();
    assert.deepEqual(await page.evaluate(()=>pair),['aces','pf']);
    await sample();
    assert.equal(await page.getAttribute('#stage','aria-busy'),'false');
    if (!url.startsWith('file:')) {
      const link = new URL(page.url());
      assert.equal(link.hash,'#light');
      assert.equal(link.searchParams.get('wipe'),'aces-pf');
      await page.reload();
      await page.waitForFunction(()=>currentPlate==='light');
      await settle();
      assert.deepEqual(await page.evaluate(()=>[view,...pair]), ['wipe','aces','pf']);
      await sample();
    }
    assert.deepEqual(external, []);
    assert.deepEqual(errors,[]);
    console.log('OCIO patches, exposure, probe, swaps, wipe, zoom, phone and layout passed');
  } finally { await browser.close(); }
}

run().catch(e=>{ console.error(e);process.exitCode=1; });
