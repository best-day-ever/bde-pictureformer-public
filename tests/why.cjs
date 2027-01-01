// Round-trip the interactive article through the actual viewer. With a private
// --reference-dir build these colour checks also run without network access.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '../docs');

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:800}});
    const url = process.argv[2] || 'https://test.invalid/index.html';
    const errors = [], downloads = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => {
      if (r.url().includes('raw.githubusercontent.com') || r.url().endsWith('.exr')) downloads.push(r.url());
    });
    if (!process.argv[2]) {
      await page.route('https://test.invalid/**', r => {
        const name = new URL(r.request().url()).pathname;
        if (!['/index.html','/why.html','/spektrafilm/500T-2383_LogC4_Rec709.cube'].includes(name) && !/^\/studies\/[a-z]+\.bin$/.test(name)) return r.abort();
        return r.fulfill({path:path.join(root, name)});
      });
    }
    await page.goto(url);
    await page.getByRole('link',{name:'Why',exact:true}).click();
    await page.waitForSelector('#experiment');
    const spectrum = page.locator('#spectral-example');
    const blend = spectrum.getByRole('slider',{name:'Blend A to B'});
    const checkSpectrum = async (percent, powers, y) => {
      assert.equal(await blend.inputValue(),String(percent));
      assert.equal(await spectrum.locator('#spectrum-fraction').textContent(),`${percent}% B`);
      assert.deepEqual((await spectrum.locator('[data-line-power]').allTextContents()).map(Number),powers);
      assert.equal(await spectrum.locator('#spectrum-rgb').textContent(),'(1, 1, 1)');
      assert.equal(Number(await spectrum.locator('#spectrum-y').textContent()),y);
    };
    await checkSpectrum(0,[1,0,2,0],2.028);
    await blend.press('ArrowRight');
    await checkSpectrum(1,[.99,.02,1.98,.01],2.015);
    await blend.fill('50');
    await checkSpectrum(50,[.5,1,1,.5],1.390);
    await blend.press('End');
    await checkSpectrum(100,[0,2,0,1],.753);
    await blend.press('Home');
    await checkSpectrum(0,[1,0,2,0],2.028);
    const red = page.locator('#centre');
    const checkGreen = async (centre, expected) => {
      assert.equal(Number(await red.inputValue()), centre);
      assert.equal(Number(await page.textContent('#red-site')), centre);
      assert.equal(Number(await page.textContent('#estimate')), expected);
    };
    await checkGreen(.6,.5);
    await red.press('Home');
    await checkGreen(0,.2);
    await red.fill('0.2');
    await checkGreen(.2,.3);
    await red.press('End');
    await checkGreen(1,.7);
    await red.press('ArrowLeft');
    await checkGreen(.98,.69);
    // Every chapter link resolves locally, including offline copies.
    const missing = await page.evaluate(() => Array.from(document.links)
      .map(a => a.getAttribute('href')).filter(href => href.startsWith('#') && !document.getElementById(href.slice(1))));
    assert.deepEqual(missing,[]);
    const measurements = await page.evaluate(() => Array.from(document.querySelectorAll('tr[data-view]'), row => ({
      id:row.dataset.view,
      cells:Array.from(row.querySelectorAll('td'), cell => ({
        level:parseFloat(cell.innerText),
        pixel:Array.from(cell.querySelector('canvas').getContext('2d').getImageData(0,0,1,1).data).slice(0,3)
      }))
    })));
    assert.equal(measurements.length,8);
    const checkWidths = async () => {
      for (const width of [320,375,540,768,960,1024,1280,1440,1920]) {
        await page.setViewportSize({width,height:820});
        const overflow = await page.evaluate(()=>Array.from(document.querySelectorAll('nav,header,article,article *,table,figure,.pair,.links,.group,button,.workspace,main'))
          .filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1).map(e=>[e.localName,e.id,e.scrollWidth,e.clientWidth]));
        assert.deepEqual(overflow,[],String(width));
      }
    };
    await page.evaluate(() => document.querySelectorAll('details').forEach(section => { section.open = true; }));
    await checkWidths();
    const settle = () => page.waitForFunction(()=>renderPanels.every(p=>p.drawn===frameKey(p.id,settings())));
    const digest = inViewer => page.evaluate(async viewer => {
      const canvases = viewer ? renderPanels.map(p=>p.canvas) : document.querySelectorAll('#pair canvas');
      return Promise.all(Array.from(canvases, async c => {
        const pixels = c.getContext('2d').getImageData(viewer?151:0,viewer?25:0,330,330).data;
        return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',pixels)));
      }));
    }, inViewer);
    const seen = new Set();
    for (const ev of [2,-.375,5]) {
      await page.fill('#gain',String(ev));
      await page.waitForFunction(v => parseFloat(document.getElementById('reading').value)===v,ev);
      const samples = await digest(false);
      assert.notDeepEqual(samples[0],samples[1]);
      seen.add(samples[0].join());
      await page.click('#open-wipe');
      await page.waitForSelector('#wiper');
      await settle();
      assert.equal(await page.inputValue('#exposure'),String(ev));
      assert.deepEqual(await digest(true),samples);
      if (ev === 2) await checkWidths();
      if (ev !== 5) await page.click('a[href="why.html"]');
    }
    assert.equal(seen.size,3);
    assert.deepEqual(downloads,[]);
    await page.click('#swap');
    await settle();
    await checkWidths();
    await page.click('#reset');
    assert.equal(await page.inputValue('#exposure'),'0');
    // Validate every included implementation against the measured patches.
    const available = await page.evaluate(() => Object.keys(views));
    const included = measurements.filter(row => available.includes(row.id));
    assert.deepEqual(included.map(row => row.id).sort(), available.sort());
    const expected = await page.evaluate(async ids => {
      const results = [];
      for (const id of ids) {
        if (views[id].edge) loadedTables.set(id,await loadTable(id));
        const sample = isReference(id) ? referencePixel(id,1,0) :
          (r,g,b) => pf(r,g,b,0,1,id==='pf'?.14:0,id==='pf'?.35:0,2,0,0);
        const cells = [[.18,.18,.18],[4,0,0],[16,0,0]].map(rgb=>{
          const out = sample(...rgb);
          const y = out.reduce((sum,c,i)=>sum+c**2.4*[.2126,.7152,.0722][i],0);
          return {level:Number((y*100).toFixed(1)),pixel:out.map(displayByte)};
        });
        results.push({id,cells});
      }
      return results;
    }, included.map(r=>r.id));
    assert.deepEqual(included,expected);
    if (url.startsWith('file:')) assert.deepEqual(downloads,[]);
    assert.deepEqual(errors,[]);
    console.log('Spectral blend, Bayer reconstruction, keyboard controls, both viewer crops at three exposures, reference swatches, navigation, reset and nine widths passed.');
  } finally { await browser.close(); }
}
run().catch(e=>{ console.error(e);process.exitCode=1; });
