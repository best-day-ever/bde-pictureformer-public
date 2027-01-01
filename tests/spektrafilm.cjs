// Exercise the same-origin film reference without contacting other LUT hosts.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../docs');
const cube = 'spektrafilm/500T-2383_LogC4_Rec709.cube';

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  const server = require('node:http').createServer((req,res) => {
    const name = new URL(req.url,'http://localhost').pathname.slice('/pictureformer/'.length);
    if (!['index.html','why.html',cube,'plates/light.exr'].includes(name) &&
        !/^studies\/[a-z]+\.bin$/.test(name)) return res.writeHead(404).end();
    res.setHeader('Content-Type',name.endsWith('.html')?'text/html; charset=utf-8':'application/octet-stream');
    fs.createReadStream(path.join(root,name)).pipe(res);
  });
  try {
    if (!process.argv[2]) await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const page = await browser.newPage({viewport:{width:1440,height:960}});
    const url = process.argv[2] || 'http://127.0.0.1:'+server.address().port+'/pictureformer/index.html';
    const requests = [], errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', req => { if (/^https?:/.test(req.url())) requests.push(req.url()); });
    await page.goto(new URL('why.html#spektrafilm',url).href);
    assert.ok(!requests.some(r=>r.endsWith('.cube')));
    if (!process.argv[2]) {
      await page.route('**/'+cube, r=>r.fulfill({body:'broken table'}), {times:1});
    }
    await page.click('a[href*="wipe=pf-spektrafilm"]');
    if (!process.argv[2]) {
      await page.waitForSelector('#retry');
      assert.equal(await page.evaluate(()=>ready('spektrafilm')),false);
      assert.equal(await page.isVisible('#download-spektrafilm'),false);
      assert.equal(await page.getAttribute('#download-spektrafilm','href'),null);
      await page.click('#retry');
    }
    await page.waitForSelector('#wiper');
    const settle = () => page.waitForFunction(()=>currentPlate==='light' && ready('spektrafilm') &&
      renderPanels.every(p=>p.drawn===frameKey(p.id, settings())));
    await settle();
    assert.deepEqual(await page.evaluate(()=>[view,...pair]),['wipe','pf','spektrafilm']);
    const centre = () => page.evaluate(()=>renderPanels.map(p=>
      Array.from(p.context.getImageData(W/2,H/2,1,1).data).slice(0,3)));
    const before = await centre();
    assert.notDeepEqual(before[0],before[1]);
    for (const width of [1440,1024,812,768,600,390,375,320]) {
      await page.setViewportSize({width,height:width>900?960:840});
      const clipped = await page.evaluate(()=>Array.from(document.querySelectorAll(
        '.pair, .pair button, .panel-label, .panel-detail, .workspace, body'
      )).filter(e=>e.clientWidth && e.scrollWidth > e.clientWidth+1).map(e=>[e.id || e.className,e.scrollWidth,e.clientWidth]));
      assert.deepEqual(clipped,[],String(width));
      if (process.env.PREVIEW_DIR && [1440,375].includes(width)) {
        await page.evaluate(()=>scrollTo(0,0));
        await page.screenshot({path:path.join(process.env.PREVIEW_DIR,'print-'+width+'.png')});
      }
    }
    await page.click('#swap');
    await settle();
    assert.deepEqual(await centre(),before.slice().reverse());
    const cubeRequests = () => requests.filter(r=>r.endsWith(cube)).length;
    const fetched = cubeRequests();
    if (!process.argv[2]) assert.equal(fetched,2);
    const [download] = await Promise.all([page.waitForEvent('download'),page.click('#download-spektrafilm')]);
    assert.equal(download.suggestedFilename(),path.basename(cube));
    assert.ok(fs.readFileSync(await download.path()).equals(fs.readFileSync(path.join(root,cube))));
    assert.equal(cubeRequests(),fetched);
    if (url.startsWith('file:')) assert.deepEqual(requests,[]);
    else assert.ok(requests.every(r=>new URL(r).origin===new URL(url).origin));
    if (!process.argv[2]) {
      const file = require('node:url').pathToFileURL(path.join(root,'index.html'));
      const priorRequests = requests.length;
      await page.goto(file.href + '?wipe=pf-spektrafilm#light');
      await page.waitForSelector('#film-file');
      await page.setInputFiles('#film-file',{name:'wrong.cube',mimeType:'text/plain',buffer:Buffer.from('bad')});
      await page.waitForFunction(()=>failedTables.has('spektrafilm'));
      assert.equal(await page.isVisible('#download-spektrafilm'),false);
      await page.setInputFiles('#film-file',path.join(root,cube));
      await page.setInputFiles('#plate-file',path.join(root,'plates/light.exr'));
      await settle();
      assert.deepEqual(await centre(),before);
      assert.equal(await page.isVisible('#film-file'),false);
      assert.equal(requests.length,priorRequests);
    }
    assert.deepEqual(errors,[]);
    console.log('500T / 2383 article link, Lamplight wipe, swap, eight widths and byte-exact download passed.',before);
  } finally {
    if (server.listening) server.close();
    await browser.close();
  }
}
run().catch(e=>{ console.error(e);process.exitCode=1; });
