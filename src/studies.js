// Each crop is a little-endian uint16 mosaic copied from the original RAW.
// Keep the two canvases registered. Moving the wipe never rerenders the scene.
document.addEventListener('DOMContentLoaded', () => {
  async function samples(key, file) {
    const {w,h,border,inline,digest} = studies[key];
    const width = border ? w + 2 * border : 2*w, height = border ? h + 2 * border : 2*h;
    const expectedSize = width * height * 2;
    let bytes;
    if (inline) {
      bytes = Uint8Array.from(atob(inline), ch => ch.charCodeAt(0)).buffer;
    } else if (file) {
      if (file.size !== expectedSize) throw new Error('Unexpected crop size');
      bytes = await file.arrayBuffer();
    } else {
      const response = await fetch('studies/' + key + '.bin', {credentials:'omit'});
      if (!response.ok) throw new Error('Missing crop');
      bytes = await response.arrayBuffer();
    }
    if (bytes.byteLength !== expectedSize) throw new Error('Incomplete crop');
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    if (Array.from(hash, byte => byte.toString(16).padStart(2,'0')).join('') !== digest) {
      throw new Error('Unexpected image data');
    }
    const data = new DataView(bytes);
    const source = studies[key];
    if (!border) return {original:cameraRGB(data, w, h, source)};
    // Real RGGB sites with a two-photosite border for the 5×5 filters.
    const raw = new Float32Array(width * height);
    const original = new Float32Array(w*h*3);
    for (let y=0; y<height; y++) {
      for (let x=0; x<width; x++) {
        const i = y*width+x;
        const black = source.black[(y%2)*2 + x%2];
        raw[i] = (data.getUint16(i*2,true) - black) / source.scale;
        if (x>=border && x<w+border && y>=border && y<h+border) {
          const j = ((y-border)*w+x-border)*3;
          original[j] = original[j+1] = original[j+2] = raw[i];
        }
      }
    }
    return {original, bilinear:studyDemosaic(raw,width,height,'bilinear'),
            mhc:studyDemosaic(raw,width,height,'mhc')};
  }

  function mount(figure, images) {
    const key = figure.dataset.study;
    const {plate,w,h} = studies[key];
    const ui = figure.querySelector('.study-ui');
    const frame = ui.querySelector('.study-frame');
    const range = ui.querySelector('.wipe');
    const choices = ui.querySelector('.study-choices');
    const buttons = Array.from(choices.querySelectorAll('button'));
    const exposure = ui.querySelector('.ev-line input');
    const reading = ui.querySelector('output');
    const option = ui.querySelector('.alternate input');
    const full = figure.querySelector('[data-pair]');
    const canvases = Array.from(frame.querySelectorAll('canvas'));
    const contexts = canvases.map(c => {
      c.width=w; c.height=h;
      return c.getContext('2d',{alpha:false,colorSpace:'srgb'});
    });
    const label = figure.querySelector('strong').textContent;
    choices.setAttribute('aria-label', label + ' views');
    range.setAttribute('aria-label', label + ' wipe');
    exposure.setAttribute('aria-label', label + ' exposure');
    exposure.value = figure.dataset.ev;
    exposure.id = key + '-ev';
    reading.setAttribute('for',exposure.id);
    buttons[2].textContent = figure.dataset.right;
    if (figure.dataset.option) {
      option.nextElementSibling.textContent = figure.dataset.option;
      option.parentElement.hidden = false;
    }

    function reveal() {
      const cut = range.valueAsNumber;
      frame.style.setProperty('--cut',cut+'%');
      frame.querySelector('.seam').hidden = cut === 0 || cut === 100;
      range.setAttribute('aria-valuetext',cut+'% '+buttons[0].textContent+', '+(100-cut)+'% '+buttons[2].textContent);
      const selection = cut === 100 ? 0 : cut === 0 ? 2 : 1;
      buttons.forEach((b,n) => b.setAttribute('aria-pressed',String(n===selection)));
    }
    for (const button of buttons) button.addEventListener('click', () => {
      range.value = button.dataset.at;
      reveal();
    });
    range.addEventListener('input',reveal);

    // Time-slice full-resolution rendering. Only the most recent pair can
    // replace the previous one, even if the exposure slider is still moving.
    let revision = 0;
    async function render() {
      const current = ++revision;
      const ev = exposure.valueAsNumber, gain = 2 ** ev;
      const alternate = option.checked;
      const clip = key === 'tube';
      const left = key === 'detail' && !alternate ? images.bilinear : images.original;
      const right = images.mhc || images.original;
      reading.value = (ev>0?'+':'')+ev+' EV';
      frame.setAttribute('aria-busy','true');
      full.href = 'index.html?wipe='+full.dataset.pair+'&ev='+ev+'#'+plate;
      const result = contexts.map(ctx => ctx.createImageData(w,h));
      let deadline = performance.now() + 10;
      for (let y=0; y<h; y++) {
        if (performance.now() > deadline) {
          await new Promise(resolve => setTimeout(resolve,0));
          if (current !== revision) return;
          deadline = performance.now() + 10;
        }
        for (let x=0; x<w; x++) {
          const pixel = y*w+x, i = pixel*3, j = pixel*4;
          const r=left[i], g=left[i+1], b=left[i+2];
          const picture = pf(right[i],right[i+1],right[i+2], ev,1,.14,.35,0,0,0);
          let comparison;
          if (key === 'backlight') comparison = acesSDR(r*gain,g*gain,b*gain);
          else if (clip && alternate) comparison = Math.min(r,g,b)<0 ? [1,.15,.65] : picture;
          else if (clip) comparison = pf(Math.max(r,0),Math.max(g,0),Math.max(b,0),ev,1,.14,.35,0,0,0);
          else if (key === 'detail') comparison = pf(r,g,b,ev,1,.14,.35,0,0,0);
          else comparison = pf(r,g,b,ev,1,0,0,0,0,0);
          for (let c=0; c<3; c++) {
            result[0].data[j+c] = displayByte(comparison[c]);
            result[1].data[j+c] = displayByte(picture[c]);
          }
          result[0].data[j+3] = result[1].data[j+3] = 255;
        }
      }
      contexts.forEach((ctx,n) => ctx.putImageData(result[n],0,0));
      buttons[0].textContent = alternate ? figure.dataset.other : figure.dataset.left;
      const spot = figure.querySelector('.spot');
      if (spot) {
        const [x,y] = figure.dataset.sample.split(' ').map(Number);
        const j = ((y-studies[key].y)*w + x-studies[key].x)*4;
        spot.hidden = alternate;
        Array.from(spot.children).forEach((patch,n) => {
          const pixel = result[n].data.subarray(j,j+3);
          patch.style.setProperty('--sample','rgb('+pixel.join(',')+')');
          patch.textContent = buttons[n*2].textContent+' ('+pixel.join(', ')+')';
        });
      }
      reveal();
      frame.setAttribute('aria-busy','false');
      figure.querySelector('.study-loader').hidden = true;
      ui.hidden = false;
    }
    exposure.addEventListener('input',render);
    option.addEventListener('change', () => {
      if (range.valueAsNumber === 0) range.value = '50';
      render();
    });
    return render();
  }

  async function load(figure, file) {
    const key = figure.dataset.study;
    const status = figure.querySelector('.study-loader');
    const message = status.querySelector('span');
    const retry = status.querySelector('button');
    const picker = status.querySelector('input');
    const local = location.protocol === 'file:' && !studies[key].inline;
    retry.hidden = picker.hidden = true;
    message.textContent = 'Loading the image…';
    if (local) {
      picker.onchange = () => {
        if (picker.files[0]) load(figure, picker.files[0]);
        picker.value = '';
      };
      if (!file) {
        message.textContent = 'Open studies/' + key + '.bin from the download.';
        picker.hidden = false;
        return;
      }
    }
    try {
      await mount(figure, await samples(key,file));
    } catch {
      message.textContent = local ? 'Choose the matching studies/' + key + '.bin.' : 'The image could not be loaded.';
      if (local) picker.hidden = false;
      else {
        retry.hidden = false;
        retry.onclick = () => load(figure);
      }
    }
  }

  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) if (isIntersecting) {
      observer.unobserve(target);
      load(target);
    }
  },{rootMargin:'480px 0px'});
  for (const figure of document.querySelectorAll('[data-study]')) {
    figure.prepend(document.getElementById('study-template').content.cloneNode(true));
    observer.observe(figure);
  }
});
