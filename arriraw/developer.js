'use strict';
const $ = (id) => document.getElementById(id);
let pickId = 0,
  center = null,
  cfg,
  opts,
  mode,
  page,
  last,
  timer,
  request = 0,
  pinned = false,
  pinWipe = 50,
  pinName,
  liveName,
  ready = false,
  exporting = false;
let comparison = 'fit',
  initialComparison = 'fit',
  pairView = 'wipe',
  pairSwapped = false,
  pairWipe = 50,
  inactiveCenter = null,
  filmPair;
const memory = {},
  titles = {
    manual: 'Manual',
    arri: 'ARRI style',
    direct: 'Pictureformer',
    dye: 'Dye print',
    spektrafilm: 'spektrafilm',
  };
const filmStages = ['spektrafilm', 'sf_input', 'sf_mask', 'sf_layers', 'sf_negative', 'sf_print'];
const comparisonNotes = {
  fit: 'One camera matrix measured against a Resolve frame fits the records to AWG4. The spektrafilm RGB-to-layer exposure model then computes the exposures.',
  matrix:
    'The same camera matrix fits the records to AWG4. The fitted channels drive the same direct layer mapping as Native, isolating the colour matrix.',
  round:
    'The camera fit is applied and inverted before the same direct layer mapping. This checks numerical agreement with Native.',
};
const lockedStages = ['black', 'balance', 'normalize'];
const outputNames = {
  ocio: 'OCIO output',
  picture: 'Pictureformer 01',
  dye: 'Dye print',
  ratio: 'Hold ratios',
  silver: 'Silver print',
  expose: 'Linear RGB',
  log: 'LogC4',
  reveal: 'REVEAL SDR',
};
const report = (s = '') => ($('message').textContent = s);
let ocioSelection;
function ocioControls() {
  const panel = $('ocioPanel'),
    target = $('ocioTarget');
  const { route: r, spaces, displays, default_view: monitor } = cfg.ocio;
  panel.hidden = false;
  $('ocioSource').textContent = 'OCIO · ' + r.working_space + ' →';
  const group = (title, items) => {
    const row = document.createElement('optgroup');
    row.label = title;
    for (const [label, value, selected] of items) {
      row.append(new Option(label, JSON.stringify(value), selected, selected));
    }
    target.append(row);
  };
  const targets = new Set(spaces);
  if (r.output_space) targets.add(r.output_space);
  group(
    'Colour spaces',
    Array.from(targets, (dest) => [dest, { dest }, dest === r.output_space]),
  );
  for (const [display, views] of Object.entries(displays)) {
    group(
      display,
      views.map((view) => [view, { display, view }, display === r.display && view === r.view]),
    );
  }
  function update() {
    ocioSelection = JSON.parse(target.value);
    $('ocioNote').textContent = ocioSelection.dest
      ? 'EXR keeps ' + ocioSelection.dest + '. Monitor only · ' + (monitor || 'no view')
      : 'Baked view · ' + ocioSelection.display;
  }
  update();
  target.onchange = () => {
    update();
    setStages('ocio');
    schedule();
  };
}
async function api(action, more = {}) {
  const res = await fetch(action, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      frame: frameIndex,
      metal: $('useMetal').checked,
      stream: $('stream').checked,
      options: opts,
      ocio: ocioSelection,
      stage: $('inspect').value,
      ...more,
    }),
  });
  if (!res.ok) throw Error((await res.json()).error || 'Request refused');
  return res;
}
function choose(el, entries, val) {
  el.replaceChildren(...entries.map(([key, name]) => new Option(name, key)));
  el.value = val;
}

const current = () => $('inspect').value;
const paired = () => mode === 'spektrafilm';
const active = (k) => !opts.bypass.includes(k);
const enable = (key, on) => {
  opts.bypass = opts.bypass.filter((x) => x !== key);
  if (!on) opts.bypass.push(key);
  if (key === 'matrix' && !on) opts.undo = 0;
};
const creative = () => ['picture', 'ratio', 'silver', 'dye'].includes(opts.output);
function route() {
  if (active('response')) return 'custom';
  if (!active('matrix')) return 'native';
  if (!cfg.isARRI || opts.matrix.some((v, i) => v !== cfg.fit[i])) return 'custom';
  return opts.undo ? 'round' : 'fit';
}
const routes = { native: 'Native', fit: 'Fit', round: 'Fit + inverse', custom: 'Custom' };
function name() {
  if (current() === 'ocio') return 'OCIO · ' + (ocioSelection.dest || ocioSelection.view);
  if (current() === 'reference_film') return 'Resolve · 500T → 2383';
  if (current() === 'reference_sdr') return 'Resolve · REVEAL SDR';
  if (current() === 'reference') return 'Resolve · LogC4';
  const stage = current();
  const keys = Object.keys(cfg.labels);
  const title = titles[mode] + ' · ' + cfg.labels[stage];
  if (keys.indexOf(stage) < keys.indexOf('matrix')) return title;
  const source = routes[route()];
  if (stage === 'matrix' || stage === 'inverse') return title + ' · ' + source;
  const stops = active('expose') ? (opts.ev > 0 ? '+' : '') + opts.ev + ' EV' : 'EV off';
  let label = title;
  if (stage === opts.output && creative()) {
    const key = matchedLook();
    if (key) label = cfg.looks[key].label;
    else if (stage === 'dye') label = opts.stock ? cfg.stocks[opts.stock] + ' · Custom' : 'Custom print';
    else if (!active('picture')) label = 'Linear · Finish off';
    else label = outputNames[stage] + ' · Custom';
  }
  return label + ' · ' + source + ' · ' + stops;
}
function canUseOcio() {
  return cfg.ocio && !paired() && (cfg.ocio.route.origin !== 'ALEXA 35 fit' || route() === 'fit');
}
function setStages(stage) {
  if (paired()) {
    choose(
      $('inspect'),
      filmStages.map((key) => [key, cfg.labels[key]]),
      filmStages.includes(stage) ? stage : 'spektrafilm',
    );
    return;
  }
  let keys = Object.keys(cfg.labels);
  keys = keys.slice(0, keys.indexOf('expose') + 1).filter((k) => k !== 'inverse' || opts.undo);
  if (canUseOcio()) keys.push('ocio');
  if (creative()) {
    if (opts.output === 'dye') keys.push('below_zero');
    if (active('scatter')) keys.push('scatter');
    keys.push('local', 'integrate', 'foot');
    if (opts.grain && active('grain')) keys.push('grain');
    if (opts.output === 'silver' && active('silver')) keys.push('filtered');
    if (opts.output === 'dye') {
      keys.push('negative', 'transmission', 'print_light', 'print_density');
      if (opts.retention && active('retention')) keys.push('retention');
      keys.push('paper');
    }
    keys.push(opts.output);
  }
  if (['log', 'reveal'].includes(opts.output)) {
    keys.push('log');
    if (cfg.hasLut) keys.push('reveal');
    if (cfg.hasFilm && active('matrix') && !opts.undo) keys.push('film');
    if (cfg.hasFilm && cfg.hasResolve) keys.push('reference_film');
    if (cfg.hasResolve) keys.push('reference', 'error');
    if (cfg.hasResolve && cfg.hasLut) keys.push('reference_sdr');
  }
  choose(
    $('inspect'),
    keys.map((k) => [k, cfg.labels[k]]),
    keys.includes(stage) ? stage : opts.output,
  );
}
const groups = [
  ['expose', 'Exposure', ['ei', 'ev'], 'Gain is EI / 800 times the stop adjustment.'],
  ['black', 'Black subtraction', ['black'], 'Offsets in linear counts. Both green rows remain independent.'],
  [
    'calibration',
    'Photosite calibration',
    ['gain'],
    'Per-filter gains follow the optional residual dark and flat-field maps.',
  ],
  [
    'reconstruct',
    'Demosaic',
    ['method'],
    'Bypass groups each Bayer tile into one RGB sample. Inspect the calibrated mosaic for individual sites.',
  ],
  [
    'balance',
    'White balance',
    ['kelvin', 'tint', 'wb'],
    'Temperature and tint are approximate trims around the 4920 K, −1 reference. Pick a known neutral patch to set gains and exposure scale together.',
  ],
  [
    'normalize',
    'Exposure scale',
    ['scale'],
    'Green counts for relative 1.0. The sample preset uses the public grey card.',
  ],
  [
    'response',
    'Spectral approximation',
    ['centers', 'sigma'],
    'Approximate receptors in nm. Gaussian filters act on three surrogate bands. No measured ALEV spectral curves.',
  ],
  [
    'matrix',
    'Colour matrix',
    ['matrix'],
    'Rows are output channels. The ARRI style preset uses a fit to one public Resolve frame.',
  ],
  [
    'negative',
    'Film negative',
    ['stock', 'neg_slope', 'neg_max', 'coupling'],
    'Stock changes only the curve. Approximate Kodak data, grey aligned at 0.18. Keep slope at 0.60 for the sampled stop spacing.',
  ],
  [
    'dyes',
    'Dye absorption',
    ['dye_gain', 'dye_peak', 'dye_width'],
    'Drag vertically or type a value. Hold Shift to fine tune. Bypass for independent layers at unit strength.',
  ],
  [
    'printer',
    'Printer lights',
    ['printer', 'print_ev', 'flash'],
    'More printer light darkens the positive. Flash adds a uniform exposure to the print.',
  ],
  [
    'retention',
    'Silver retention',
    ['retention'],
    'Add neutral density to the print. Lower Print EV to compensate.',
  ],
  [
    'paper',
    'Print & paper',
    ['print_slope', 'print_max', 'paper_black', 'paper_white'],
    'Black and white set linear display limits after the print.',
  ],
  [
    'silver',
    'Monochrome filter',
    ['filter', 'shadows', 'lights'],
    'Relative weights before the shoulder. Set all three to zero for black. Negative toning cools shadows or lights. Positive values warm them.',
  ],
  [
    'grain',
    'Exposure grain',
    ['grain', 'size'],
    'Neutral variations in stops before formation. Size is in sensor pixels. Check Detail for the full grain pattern.',
  ],
  [
    'scatter',
    'Bloom & halation',
    ['bloom', 'halation', 'spread', 'knee'],
    'Redistribute bright detail before record interaction. Halation spreads more red than blue.',
  ],
  [
    'local',
    'Spatial highlights',
    ['local', 'radius', 'threshold'],
    'Local contrast modifies record mix near bright detail. Radius is in sensor pixels. Threshold is in stops above grey.',
  ],
  [
    'integrate',
    'Record interaction',
    ['mix', 'flight'],
    'The shared Pictureformer integration stage. Flight varies the green interaction.',
  ],
  ['foot', 'Toe protection', [], 'Softens the transition through zero before the final curve.'],
  [
    'picture',
    'Picture response',
    ['contrast'],
    'Display response with a fixed 18% grey pivot. Bypass retains the preceding linear values.',
  ],
];

const tags = {
  black: ['R', 'Gr', 'Gb', 'B'],
  gain: ['R', 'Gr', 'Gb', 'B'],
  wb: ['Red', 'Green', 'Blue'],
  centers: ['R peak', 'G peak', 'B peak'],
  sigma: ['R σ', 'G σ', 'B σ'],
  matrix: ['R ← R', 'R ← G', 'R ← B', 'G ← R', 'G ← G', 'G ← B', 'B ← R', 'B ← G', 'B ← B'],
  dye_peak: ['C nm', 'M nm', 'Y nm'],
  dye_width: ['C σ', 'M σ', 'Y σ'],
  dye_gain: ['Cyan', 'Magenta', 'Yellow'],
  printer: ['Red', 'Green', 'Blue'],
  filter: ['Red', 'Green', 'Blue'],
};
const names = {
  ei: 'EI',
  kelvin: 'Kelvin',
  tint: 'Tint',
  scale: 'Scale',
  ev: 'Stops',
  local: 'Amount',
  radius: 'Radius',
  threshold: 'Threshold',
  mix: 'Mix',
  flight: 'Flight',
  contrast: 'Contrast',
  neg_slope: 'Slope',
  neg_max: 'D max',
  coupling: 'Coupling',
  print_ev: 'Print EV',
  flash: 'Flash',
  print_slope: 'Slope',
  print_max: 'D max',
  paper_black: 'Black',
  paper_white: 'White',
  bloom: 'Bloom',
  halation: 'Halation',
  spread: 'Radius',
  knee: 'Knee EV',
  retention: 'Silver',
  grain: 'Amount',
  size: 'Size',
  shadows: 'Shadows',
  lights: 'Lights',
};
const inks = {
  filter: ['#ee8272', '#8cca96', '#84b4ff'],
  dye_gain: ['var(--c)', 'var(--m)', 'var(--y)'],
  dye_peak: ['var(--c)', 'var(--m)', 'var(--y)'],
  dye_width: ['var(--c)', 'var(--m)', 'var(--y)'],
  printer: ['#ee8272', '#8cca96', '#84b4ff'],
  wb: ['#ee8272', '#8cca96', '#84b4ff'],
};
function field(key) {
  if (key === 'stock') return '<select id="stock" aria-label="Negative stock"></select>';
  if (key === 'method') return '<select id="method" aria-label="Reconstruction"></select>';
  const [lo, hi, step] = cfg.ranges[key],
    values = tags[key] || [names[key]];
  function input(i, type) {
    const n = tags[key] ? opts[key][i] : opts[key];
    return (
      '<input type="' +
      type +
      '" aria-label="' +
      key +
      ' ' +
      values[i] +
      (type === 'number' ? ' value' : '') +
      '" data-key="' +
      key +
      '" data-idx="' +
      i +
      '" min="' +
      lo +
      '" max="' +
      hi +
      '" step="' +
      (type === 'number' ? 'any' : step) +
      '" value="' +
      Number(n.toFixed(6)) +
      '">'
    );
  }
  if (inks[key])
    return (
      '<div class="dials">' +
      values
        .map(
          (l, i) =>
            '<div style="--ink:' +
            inks[key][i] +
            '"><label>' +
            l +
            '</label><div class="knob" title="Drag up or down. Hold Shift for fine adjustment.">' +
            input(i, 'range') +
            '</div>' +
            input(i, 'number') +
            '</div>',
        )
        .join('') +
      '</div>'
    );
  if (tags[key])
    return (
      '<div class="nums" style="--cols:' +
      Math.min(4, values.length === 9 ? 3 : values.length) +
      '">' +
      values.map((l, i) => '<label>' + l + input(i, 'number') + '</label>').join('') +
      '</div>'
    );
  if (key === 'scale') return '<label>' + names[key] + input(0, 'number') + '</label>';
  return (
    '<div class="slide"><span>' + names[key] + '</span>' + input(0, 'range') + input(0, 'number') + '</div>'
  );
}
const lookKeys = () => Object.keys(cfg.looks);
const sameValue = (x, y) => JSON.stringify(x) === JSON.stringify(y);
function matchedLook() {
  return lookKeys().find((key) => {
    const s = cfg.looks[key].settings;
    return Object.entries(s).every(([k, v]) =>
      k === 'bypass'
        ? cfg.creativeBypass.every((id) => active(id) === !v.includes(id))
        : sameValue(opts[k], v),
    );
  });
}
let contactImage, thumbKey, thumbTimer;
function drawThumbnails() {
  if (!contactImage) return;
  const w = contactImage.naturalWidth,
    h = contactImage.naturalHeight / lookKeys().length;
  for (const canvas of $('contact').querySelectorAll('canvas')) {
    canvas.width = w;
    canvas.height = h;
    canvas.getContext('2d').drawImage(contactImage, 0, h * Number(canvas.dataset.index), w, h, 0, 0, w, h);
  }
}
function queueThumbnails() {
  const keys = Object.keys(cfg.looks.original.settings);
  const raw = Object.fromEntries(Object.entries(opts).filter(([k]) => !keys.includes(k)));
  raw.bypass = opts.bypass.filter((k) => !cfg.creativeBypass.includes(k)).sort();
  if (playing) return;
  const key = JSON.stringify([frameIndex, raw]);
  if (key === thumbKey) return;
  thumbKey = key;
  const snapshot = structuredClone(opts),
    frame = frameIndex;
  clearTimeout(thumbTimer);
  $('contact').setAttribute('aria-busy', 'true');
  thumbTimer = setTimeout(async () => {
    let url;
    try {
      const response = await api('looks', { options: snapshot, frame });
      url = URL.createObjectURL(await response.blob());
      const img = new Image();
      img.src = url;
      await img.decode();
      if (key !== thumbKey) return;
      contactImage = img;
      drawThumbnails();
    } catch (e) {
      if (key === thumbKey) {
        thumbKey = null;
        $('lookNote').textContent = 'Look previews unavailable. ' + e.message;
        $('contact').setAttribute('aria-busy', 'false');
      }
    } finally {
      if (url) URL.revokeObjectURL(url);
      if (key === thumbKey) $('contact').setAttribute('aria-busy', 'false');
    }
  }, 320);
}
function markLook() {
  const key = matchedLook();
  for (const b of $('contact').children) b.setAttribute('aria-pressed', String(b.dataset.preset === key));
  $('lookNote').textContent =
    key && $('contact').querySelector('[aria-pressed=true]')
      ? cfg.looks[key].note
      : 'Apply a look to these RAW settings. Undo restores your previous adjustments.';
}
function showFamily(family) {
  for (const b of $('families').children) b.setAttribute('aria-pressed', String(b.textContent === family));
  $('contact').replaceChildren();
  lookKeys().forEach((key, i) => {
    const look = cfg.looks[key];
    if (look.family !== family) return;
    const b = document.createElement('button'),
      c = document.createElement('canvas'),
      s = document.createElement('span');
    b.dataset.preset = key;
    b.title = look.note;
    c.dataset.index = i;
    c.setAttribute('aria-hidden', 'true');
    s.textContent = look.label;
    b.append(c, s);
    b.onclick = () => {
      const bypass = opts.bypass.filter((k) => !cfg.creativeBypass.includes(k));
      Object.assign(opts, structuredClone(look.settings));
      opts.bypass = [...bypass, ...opts.bypass];
      refresh(opts.output);
    };
    $('contact').append(b);
  });
  drawThumbnails();
  markLook();
}
function library() {
  for (const family of new Set(Object.values(cfg.looks).map((l) => l.family))) {
    const b = document.createElement('button');
    b.textContent = family;
    b.dataset.family = family;
    b.onclick = () => showFamily(family);
    $('families').append(b);
  }
}
const histories = {};
let lastChange = '',
  at = 0;
function historyState() {
  const { past, future } = histories[mode];
  $('undo').disabled = !past.length;
  $('redo').disabled = !future.length;
}
function change(group = '') {
  const previous = memory[mode],
    state = { options: structuredClone(opts), comparison: paired() ? comparison : undefined },
    now = Date.now();
  if (previous && !sameValue(previous, state)) {
    const h = histories[mode];
    if (!group || group !== lastChange || now - at > 500) h.past.push(previous);
    if (h.past.length > 80) h.past.shift();
    h.future = [];
    lastChange = group;
    at = now;
  }
  memory[mode] = state;
  if (cfg.ocio && !paired()) {
    const enabled = canUseOcio();
    $('ocioPanel').hidden = !enabled;
    const target = $('output').querySelector('[value=ocio]');
    if (target) target.disabled = !enabled;
    if (enabled !== !!$('inspect').querySelector('[value=ocio]')) setStages(current());
  }
  historyState();
  for (const b of document.querySelectorAll('[data-ev]'))
    b.setAttribute('aria-pressed', String(active('expose') && opts.ev === Number(b.dataset.ev)));
  if (paired()) {
    $('comparison').value = comparison;
    $('comparisonNote').textContent = comparisonNotes[comparison];
    schedule();
    return;
  }
  for (const b of document.querySelectorAll('[data-route]'))
    b.setAttribute('aria-pressed', String(route() === b.dataset.route));
  for (const b of document.querySelectorAll('[data-look]')) {
    const look = cfg.prints[b.dataset.look];
    b.setAttribute(
      'aria-pressed',
      String(active('printer') && Object.keys(look).every((k) => sameValue(opts[k], look[k]))),
    );
  }
  markLook();
  queueThumbnails();
  $('description').textContent =
    opts.output === 'dye'
      ? 'Synthetic dyes · 16 bands from 400 to 700 nm. The same three dyes shape both the negative and the print.'
      : opts.output === 'ratio'
        ? 'The peak record drives one shoulder. With Mix at zero, positive record ratios stay fixed in display linear light.'
        : opts.output === 'silver'
          ? 'One normalized filter integrates the three records. Toning follows the response.'
          : mode === 'arri'
            ? 'One-frame fit at EI 800 and 4920 K. Check the grey card and inspect edge differences.'
            : 'Change the output to try a dye print on the same records. The record buttons keep all print settings fixed.';
  schedule();
}
function dial(el) {
  paintDial(el);
  el.addEventListener('input', () => paintDial(el));
  let start, y;
  el.onpointerdown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    el.focus({ preventScroll: true });
    el.setPointerCapture(e.pointerId);
    start = Number(el.value);
    y = e.clientY;
  };
  el.onpointermove = (e) => {
    if (!el.hasPointerCapture(e.pointerId)) return;
    const span = Number(el.max) - Number(el.min);
    el.value = start + ((y - e.clientY) * span) / (e.shiftKey ? 1350 : 180);
    el.dispatchEvent(new Event('input'));
  };
  el.onpointerup = (e) => {
    if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
  };
}

const rawGroups = [
  'expose',
  'black',
  'calibration',
  'reconstruct',
  'balance',
  'normalize',
  'response',
  'matrix',
];
const printGroups = ['negative', 'dyes', 'printer', 'paper', 'retention'];
function quickViews() {
  $('comparisons').hidden = paired() || creative();
  const log = ['log', 'reveal'].includes(opts.output);
  $('filmLutNote').hidden = !(cfg.hasFilm && log);
  $('filmSetup').hidden = !!cfg.hasSpektrafilm || !log;
  $('filmNote').hidden = $('filmLutNote').hidden && $('filmSetup').hidden;
  $('quickViews').replaceChildren();
  if (!$('comparisons').hidden) {
    const candidates =
      opts.output === 'expose'
        ? ['reconstruct', 'normalize', 'matrix', 'inverse', 'expose']
        : ['log', 'reference', 'error', 'reveal', 'reference_sdr', 'film', 'reference_film'];
    for (const option of $('inspect').options) {
      if (!candidates.includes(option.value)) continue;
      const button = document.createElement('button');
      button.className = 'line';
      button.dataset.view = option.value;
      button.textContent = option.textContent;
      button.onclick = () => {
        $('inspect').value = option.value;
        schedule();
      };
      $('quickViews').append(button);
    }
  }
}
function controls(reset = false) {
  const open = reset
    ? [
        'expose',
        mode === 'manual' && !cfg.isRGB ? 'black' : mode === 'arri' ? 'matrix' : 'balance',
        'reconstruct',
        'negative',
        'silver',
        'dyes',
        'printer',
        'integrate',
        'picture',
      ]
    : Array.from(document.querySelectorAll('details[open]'), (el) => el.id);
  const make = ([id, label, keys, note]) => {
    if (!cfg.isARRI) {
      if (id === 'expose' && !cfg.isLegacyARRI) {
        keys = ['ev'];
        note = 'One stop doubles the incoming values.';
      }
      if (id === 'normalize')
        note = cfg.isRGB
          ? 'Divide by this value. A scale of 1 preserves the incoming RGB level.'
          : cfg.isLegacyARRI
            ? 'Linear counts for relative 1.0 at EI 800. The default uses SMPTE RDD 31 exposure scaling.'
            : 'Green counts for relative 1.0. Default is white minus the mean of the green offsets.';
      if (id === 'balance' && cfg.isLegacyARRI)
        note =
          'Pictureformer and Dye use the recorded gains. Manual starts at unity. Temperature and tint are relative trims with a neutral point at 4920 K and −1.';
      if (id === 'response') note = 'Three synthetic bands in nm. These are approximate filters.';
      if (id === 'matrix') note = 'Rows are output channels. Starts at identity with the matrix bypassed.';
    }
    const on = active(id);
    const inactive = printGroups.includes(id)
      ? opts.output !== 'dye'
      : id === 'silver'
        ? opts.output !== 'silver'
        : id === 'picture'
          ? !['picture', 'ratio', 'silver'].includes(opts.output)
          : !rawGroups.includes(id) && !creative();
    const canBypass = cfg.bypass.includes(id) && !(paired() && lockedStages.includes(id));
    const toggle = canBypass
      ? '<label class="swt"><input type="checkbox" data-use="' +
        id +
        '" ' +
        (on ? 'checked' : '') +
        '> ' +
        (id === 'dyes' ? 'Use overlapping dyes' : 'Enable stage') +
        '</label>'
      : '';
    const tag = canBypass
      ? '<small class="tag ' + (on ? '' : 'off') + '">' + (on ? 'On' : 'Bypass') + '</small>'
      : '';
    const inverse =
      id === 'matrix'
        ? '<label class="swt"><input id="reverse" type="checkbox" ' +
          (opts.undo ? 'checked' : '') +
          '> Invert before formation</label>'
        : '';
    const chart =
      id === 'dyes'
        ? '<canvas id="curves" width="520" height="130" aria-label="CMY absorption by wavelength"></canvas><div class="axis"><small>400</small><small>550</small><small>700 nm</small></div>'
        : id === 'negative'
          ? '<canvas id="sensitometry" width="520" height="130" aria-label="CMY negative density on a neutral exposure ramp"></canvas><div class="axis"><small>−8 EV</small><small>18% grey</small><small>+8 EV</small></div>'
          : '';
    return (
      '<details id="' +
      id +
      '" ' +
      (open.includes(id) ? 'open ' : '') +
      (inactive ? 'hidden' : '') +
      '><summary>' +
      label +
      tag +
      '</summary><div class="inside">' +
      toggle +
      keys.map(field).join('') +
      chart +
      inverse +
      '<p>' +
      note +
      '</p></div></details>'
    );
  };
  $('rawControls').innerHTML = groups
    .filter(
      ([id]) =>
        rawGroups.includes(id) &&
        !(cfg.isRGB && ['black', 'calibration', 'reconstruct'].includes(id)) &&
        !(paired() && ['matrix', 'response'].includes(id)),
    )
    .map(make)
    .join('');
  $('printControls').innerHTML = paired()
    ? ''
    : groups
        .filter((g) => !rawGroups.includes(g[0]))
        .map(make)
        .join('');
  quickViews();
  $('timing').hidden = opts.output !== 'dye';
  if (!paired()) {
    choose(
      $('stock'),
      cfg.stocks.map((name, i) => [i, name]),
      opts.stock,
    );
    $('stock').onchange = (e) => {
      opts.stock = Number(e.target.value);
      change();
    };
    $('looks').innerHTML = Object.keys(cfg.prints)
      .map((n) => '<button data-look="' + n + '">' + n + '</button>')
      .join('');
    for (const b of $('looks').querySelectorAll('button'))
      b.onclick = () => {
        Object.assign(opts, structuredClone(cfg.prints[b.dataset.look]));
        enable('printer', true);
        setStages('dye');
        controls();
        change();
      };
    $('reverse').onchange = (e) => {
      enable('matrix', true);
      opts.undo = Number(e.target.checked);
      setStages(current());
      controls();
      change();
    };
  }
  if (!cfg.isRGB) {
    choose(
      $('method'),
      [
        ['tile', '2 × 2 tile'],
        ['bilinear', 'Bilinear'],
        ['edge', 'Edge-directed green'],
      ],
      opts.method,
    );
    $('method').onchange = (e) => {
      opts.method = e.target.value;
      enable('reconstruct', true);
      controls();
      change();
    };
  }
  for (const el of document.querySelectorAll('[data-use]'))
    el.onchange = () => {
      enable(el.dataset.use, el.checked);
      setStages(current());
      controls();
      change();
    };
  for (const el of document.querySelectorAll('[data-key]')) {
    const key = el.dataset.key,
      i = Number(el.dataset.idx);
    if (el.closest('.knob')) dial(el);
    el.oninput = () => {
      if (!el.value || !el.validity.valid) return;
      const value = Number(el.value);
      if (tags[key]) opts[key][i] = value;
      else opts[key] = value;
      for (const e of document.querySelectorAll('[data-key="' + key + '"][data-idx="' + i + '"]'))
        if (e !== el) {
          e.value = value;
          if (e.closest('.knob')) paintDial(e);
        }
      const group = el.closest('details');
      if (!active(group.id)) {
        enable(group.id, true);
        const tag = group.querySelector('.tag');
        tag.classList.remove('off');
        tag.textContent = 'On';
        group.querySelector('[data-use]').checked = true;
        setStages(current());
        quickViews();
      }
      if (key === 'grain' || key === 'retention') setStages(current());
      change(key + i);
    };
    el.onchange = () => {
      if (!el.value || !el.validity.valid) controls();
    };
  }
}
function refresh(stage, reset = false) {
  if (paired()) {
    opts.output = 'spektrafilm';
    opts.bypass = opts.bypass.filter((id) => !lockedStages.includes(id));
    for (const id of ['matrix', 'response']) if (active(id)) enable(id, false);
    opts.undo = 0;
    setStages(stage);
    controls(reset);
    change();
    return;
  }
  choose(
    $('output'),
    Object.entries(outputNames).filter(([id]) => id in cfg.labels && (id !== 'reveal' || cfg.hasLut)),
    opts.output,
  );
  setStages(stage);
  controls(reset);
  const key = matchedLook();
  if (key || reset)
    showFamily(
      key
        ? cfg.looks[key].family
        : opts.output === 'dye'
          ? 'Prints'
          : opts.output === 'silver'
            ? 'Silver'
            : 'Records',
    );
  change();
}
function move(back) {
  const h = histories[mode],
    stack = back ? h.past : h.future;
  if (!stack.length) return;
  cancelPick();
  (back ? h.future : h.past).push(memory[mode]);
  const state = stack.pop();
  opts = structuredClone(state.options);
  if (paired()) comparison = state.comparison;
  memory[mode] = state;
  lastChange = '';
  refresh(current());
}
$('undo').onclick = () => move(true);
$('redo').onclick = () => move(false);
for (const b of document.querySelectorAll('[data-route]')) {
  b.title = 'Compare camera records with spectral approximation off. Fit uses the public reference matrix.';
  b.onclick = () => {
    if (!cfg.isARRI) return;
    const r = b.dataset.route;
    enable('response', false);
    enable('matrix', r !== 'native');
    opts.undo = Number(r === 'round');
    if (r !== 'native') opts.matrix = [...cfg.fit];
    refresh(current());
  };
}
for (const b of document.querySelectorAll('[data-ev]'))
  b.onclick = () => {
    enable('expose', true);
    opts.ev = Number(b.dataset.ev);
    controls();
    change();
  };
function fitFrame() {
  const ratio = cfg.info.width / cfg.info.height;
  $('plate').style.setProperty('--ratio', ratio);
  $('plate').style.maxWidth =
    'calc(max(190px, 100dvh - ' +
    ((document.body.classList.contains('focus') || window.innerHeight <= 830 ? 295 : 370) +
      (total > 1 ? $('transport').offsetHeight + 8 : 0)) +
    'px) * var(--ratio))';
}
$('focus').onclick = () => {
  const focus = document.body.classList.toggle('focus');
  $('focus').setAttribute('aria-pressed', String(focus));
  $('focus').textContent = focus ? 'Show panels' : 'Focus';
  fitFrame();
};
function paintDial(el) {
  const value = (Number(el.value) - Number(el.min)) / (Number(el.max) - Number(el.min));
  el.closest('.knob').style.setProperty('--arc', 280 * value + 'deg');
}
function graph(canvas, series, colors) {
  const ctx = canvas.getContext('2d'),
    w = canvas.width,
    h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  ctx.lineWidth = 1;
  ctx.strokeStyle = '#373431';
  for (let i = 0; i <= 4; i++) {
    ctx.beginPath();
    ctx.moveTo((i * w) / 4, 0);
    ctx.lineTo((i * w) / 4, h);
    ctx.stroke();
  }
  ctx.lineWidth = 2.5;
  for (let i = 0; i < series.length; i++) {
    const line = series[i];
    ctx.strokeStyle = colors[i];
    ctx.beginPath();
    line.forEach((v, j) => ctx.lineTo((j * w) / (line.length - 1), h - 2 - (h - 4) * v));
    ctx.stroke();
  }
}
function histogramBins(frame) {
  const canvas = document.createElement('canvas');
  const ratio = playing ? Math.min(1, 384 / frame.naturalWidth) : 1;
  canvas.width = Math.max(1, Math.round(frame.naturalWidth * ratio));
  canvas.height = Math.max(1, Math.round(frame.naturalHeight * ratio));
  const ctx = canvas.getContext('2d');
  ctx.drawImage(frame, 0, 0, canvas.width, canvas.height);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const hist = Array.from({ length: 3 }, () => new Float32Array(256));
  for (let j = 0; j < data.length; j += 4) for (let k = 0; k < 3; k++) hist[k][data[j + k]]++;
  return hist;
}
const bins = new WeakMap();
function histogram(frame = $('frame')) {
  if ($('scope').offsetWidth === 0) return;
  if (!playing && !bins.has(frame)) bins.set(frame, histogramBins(frame));
  const hist = bins.get(frame) || histogramBins(frame);
  const peak = Math.sqrt(Math.max(1, ...hist.flatMap((line) => Array.from(line))));
  graph(
    $('scope'),
    hist.map((line) => line.map((v) => Math.sqrt(v) / peak)),
    ['#e57c6b', '#8fc386', '#83adef'],
  );
}
function cancelPick() {
  pickId++;
  $('plate').classList.remove('pick');
  $('pick').setAttribute('aria-pressed', 'false');
}
function selectMode(key, reset = false, stage) {
  if (key === 'spektrafilm' && !cfg.hasSpektrafilm) return;
  cancelPick();
  const wasPaired = paired();
  mode = key;
  lastChange = '';
  histories[mode] ??= { past: [], future: [] };
  const saved = reset ? undefined : memory[key];
  opts = structuredClone(saved?.options || cfg.presets[key]);
  if (paired()) comparison = saved?.comparison ?? initialComparison;
  for (const b of document.querySelectorAll('[data-mode]'))
    b.setAttribute('aria-pressed', String(b.dataset.mode === key));
  if (wasPaired !== paired()) {
    [center, inactiveCenter] = [inactiveCenter, center];
    [zoomFactor, inactiveZoom] = [inactiveZoom, zoomFactor];
    zoomControls();
    document.body.classList.toggle('spektrafilm', paired());
    for (const id of ['pin', 'recordRoutes', 'output', 'library', 'description']) $(id).hidden = paired();
    for (const id of ['pairTools', 'filmLayers']) $(id).hidden = !paired();
    $('ocioPanel').hidden = !cfg.ocio || paired();
    $('formationTitle').textContent = paired() ? 'spektrafilm' : 'Picture formation';
    $('all').textContent = paired() ? 'Export both · All' : 'Export all';
    $('save').textContent = paired() ? 'Export both · Stage' : 'Export stage EXR';
    if (paired()) {
      clearTimeout(thumbTimer);
      thumbKey = null;
    } else {
      discardPair();
      showPin();
      $('pairStatus').hidden = true;
    }
  }
  refresh(stage || opts.output, true);
  $('raw').scrollTop = $('formation').scrollTop = 0;
}
function schedule() {
  if (cfg.ocio && !paired()) $('output').value = current() === 'ocio' ? 'ocio' : opts.output;
  for (const b of document.querySelectorAll('[data-view]'))
    b.setAttribute('aria-pressed', String(b.dataset.view === current()));
  if (liveChange()) return;
  pause(false);
  resetCache();
  if (paired()) {
    discardPair();
    showPair();
  }
  requestFrame(frameIndex, paired() ? 175 : 45);
}
/*PLAYER*/
function format(x) {
  return Number(x).toLocaleString('en', { maximumFractionDigits: 6 });
}
function exportState() {
  window.webkit?.messageHandlers?.pictureformerExport?.postMessage(exporting);
  $('save').disabled = $('all').disabled = !ready || playing || exporting;
}
function showWipe(visible, position) {
  $('handle').hidden = $('wipe').hidden = !visible;
  $('wipe').value = position;
  $('plate').style.setProperty('--wipe', position + '%');
  transformPlate();
}
function installImage(id, url, label) {
  const image = $(id);
  image.alt = label;
  if (url) {
    if (image.src !== url) image.src = url;
  } else image.removeAttribute('src');
  image.hidden = !url;
}
function showPin() {
  installImage('frame', page, 'Developed frame');
  installImage('hold', last, 'Held view');
  $('pinned').textContent = pinName;
  $('live').textContent = liveName;
  $('pinned').hidden = $('live').hidden = !pinned;
  showWipe(pinned, pinWipe);
  $('plate').title = 'Click for 16× detail';
  $('pin').textContent = pinned ? 'Release wipe' : 'Hold for wipe';
}
function showPair() {
  const wipe = pairView === 'wipe';
  const left = pairSwapped ? 'b' : 'a';
  const right = wipe ? (pairSwapped ? 'a' : 'b') : pairView;
  const names = { a: 'A · Native', b: 'B · ' + $('comparison').selectedOptions[0].textContent };
  installImage('frame', filmPair?.[right].src, names[right]);
  installImage('hold', wipe ? filmPair?.[left].src : null, names[left]);
  $('live').textContent = names[right];
  $('pinned').textContent = names[left];
  $('live').hidden = !filmPair;
  $('pinned').hidden = !filmPair || !wipe;
  showWipe(!!filmPair && wipe, pairWipe);
  $('plate').title = wipe ? 'Drag to compare both sides' : 'Click for 16× detail';
  for (const b of document.querySelectorAll('[data-pair-view]'))
    b.setAttribute('aria-pressed', String(b.dataset.pairView === pairView));
  $('swap').setAttribute('aria-pressed', String(pairSwapped));
  if (filmPair) {
    histogram(filmPair[right]);
    $('scopeNote').textContent = 'Side ' + right.toUpperCase() + ' · 0 – 255';
  }
}
function discardPair() {
  filmPair = null;
  $('pairStats').hidden = true;
  $('range').textContent = $('encoding').textContent = '';
  const scope = $('scope');
  scope.getContext('2d').clearRect(0, 0, scope.width, scope.height);
  $('scopeNote').textContent = '0 – 255';
}
function decodeImage(url) {
  const image = new Image();
  image.src = url;
  return image.decode().then(() => image);
}
function pngUrl(base64) {
  const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
  return URL.createObjectURL(new Blob([bytes], { type: 'image/png' }));
}
function difference(value) {
  return value === 0 ? '0' : Number(value).toPrecision(4);
}
function paintPair(entry, key) {
  const { mae, peak } = entry;
  filmPair = { a: entry.images[0], b: entry.images[1] };
  showPair();
  $('pairStatus').hidden = true;
  $('pairStats').textContent =
    cfg.labels[key] +
    ' · ' +
    (shownCrop ? 'Detail crop' : 'Overview') +
    ' · Before PNG conversion · Mean |Δ| ' +
    difference(mae) +
    ' · Peak |Δ| ' +
    difference(peak);
  $('pairStats').hidden = false;
  $('encoding').textContent = {
    spektrafilm: 'SDR · Rec.709 / 2.4',
    sf_input: 'Signed linear RGB · 2.4 preview',
    sf_mask: 'RGB mask · 1 marks a negative input',
    sf_layers: 'Relative linear layer exposures · 2.4 preview',
    sf_negative: '500T · CMY density / 4',
    sf_print: '2383 · CMY density / 4',
  }[key];
}

function paintFrame(res, key) {
  const image = res.images[0];
  page = image.src;
  liveName = (total > 1 ? frameTag(frameIndex) + ' · ' : '') + name();
  showPin();
  histogram(image);
  const densities = res.headers.get('X-Negative');
  if (densities) {
    const samples = JSON.parse(densities);
    const maximum = Math.max(opts.neg_max, ...samples.flat());
    graph(
      $('sensitometry'),
      [0, 1, 2].map((i) => samples.map((row) => row[i] / maximum)),
      ['#66d1de', '#f289bf', '#edd36d'],
    );
  }
  const curves = res.headers.get('X-Dyes');
  if (curves && active('dyes')) {
    const c = JSON.parse(curves);
    graph(
      $('curves'),
      [0, 1, 2].map((i) => c.map((row) => row[i])),
      ['#66d1de', '#f289bf', '#edd36d'],
    );
  }
  $('curves').hidden = !active('dyes');
  $('curves').nextElementSibling.hidden = !active('dyes');
  $('range').textContent =
    'Min ' + format(res.headers.get('X-Low')) + '    /    Max ' + format(res.headers.get('X-High'));
  const views = {
    ocio: ocioSelection?.dest ? 'OCIO · monitor preview' : 'OCIO · baked view',
    below_zero: 'RGB mask · before integration',
    negative: 'CMY density / D max',
    print_density: 'CMY density / D max',
    retention: 'CMY + silver / D max',
    error: 'Absolute error ×20',
    local: 'Mix map ×2',
    codes: cfg.isLegacyARRI
      ? '12-bit AL codes / 4095'
      : cfg.isARRI
        ? 'AL codes · scaled'
        : cfg.info.coding === 'cine_p10'
          ? 'P10 codes / 1023'
          : 'Counts / white',
    reference: 'Resolve · LogC4',
    log: 'LogC4 · estimate',
  };
  const displayed =
    ['dye', 'reveal', 'reference_sdr', 'film', 'reference_film'].includes(key) ||
    (['picture', 'ratio', 'silver'].includes(key) && active('picture'));
  $('encoding').textContent =
    views[key] ||
    (displayed
      ? 'SDR · Rec.709 / 2.4'
      : 'Linear · 2.4 monitor preview');
  // Cached RGB overviews can be regraded, a held bitmap cannot. Keep the
  // two modes exclusive even while a CPU detail crop is visible.
  $('pin').disabled = $('highRate').checked;
  $('pin').title = $('highRate').checked ? 'Turn off ProMotion to hold a wipe' : '';
}
$('pin').onclick = () => {
  pinned = !pinned;
  configureStream();
  if (pinned) {
    last = page;
    heldCrop = shownCrop;
    pinName = liveName;
    pinWipe = 50;
  } else {
    last = null;
    heldCrop = null;
    freeUrls();
  }
  showPin();
  if (!pinned && !ready) $('pin').disabled = true;
};
$('wipe').oninput = () => {
  const position = $('wipe').valueAsNumber;
  if (paired()) pairWipe = position;
  else pinWipe = position;
  $('plate').style.setProperty('--wipe', position + '%');
  transformPlate();
};
$('comparison').onchange = () => {
  comparison = $('comparison').value;
  change();
};
for (const b of document.querySelectorAll('[data-pair-view]'))
  b.onclick = () => {
    pairView = b.dataset.pairView;
    showPair();
  };
$('swap').onclick = () => {
  pairSwapped = !pairSwapped;
  pairView = 'wipe';
  showPair();
};
document.addEventListener('keydown', (event) => {
  if (
    !paired() ||
    event.defaultPrevented ||
    event.repeat ||
    event.isComposing ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey ||
    event.target.isContentEditable ||
    event.target.closest?.('input:not(#wipe), select, textarea')
  )
    return;
  const key = event.key.toLowerCase();
  const view = { a: 'a', b: 'b', w: 'wipe' }[key];
  const button = key === 'x' ? $('swap') : view && document.querySelector(`[data-pair-view="${view}"]`);
  if (button) {
    event.preventDefault();
    button.click();
  }
});
$('pick').onclick = () => {
  pickId++;
  $('pick').setAttribute('aria-pressed', String($('plate').classList.toggle('pick')));
};
$('plate').onclick = async (e) => {
  const r = $('plate').getBoundingClientRect();
  if (!$('plate').classList.contains('pick')) {
    if (paired() ? filmPair && pairView !== 'wipe' : !pinned)
      zoom(center ? null : [(e.clientY - r.top) / r.height, (e.clientX - r.left) / r.width]);
    return;
  }
  const target = opts,
    generation = request,
    pick = ++pickId;
  const stale = () => pick !== pickId || generation !== request || target !== opts;
  try {
    const patch = await (
      await api('neutral', { point: [(e.clientY - r.top) / r.height, (e.clientX - r.left) / r.width] })
    ).json();
    if (stale()) return;
    Object.assign(opts, patch);
    opts.bypass = opts.bypass.filter((k) => !['balance', 'normalize'].includes(k));
    cancelPick();
    controls();
    change();
  } catch (e) {
    if (!stale()) report(e.message);
  }
};
for (const b of document.querySelectorAll('[data-form]'))
  b.onclick = () => {
    opts.output = b.dataset.form;
    refresh(opts.output, true);
  };
$('inspect').onchange = schedule;
$('output').onchange = (e) => {
  if (e.target.value === 'ocio') {
    setStages('ocio');
    schedule();
    return;
  }
  opts.output = e.target.value;
  refresh(opts.output, true);
};
$('reset').onclick = () => selectMode(mode, true);
for (const el of document.querySelectorAll('[data-mode]')) el.onclick = () => selectMode(el.dataset.mode);
for (const id of ['save', 'all'])
  $(id).onclick = async () => {
    const pair = paired();
    if (
      id === 'all' &&
      !window.confirm(
        pair
          ? 'Write both sides of all film stages as full-resolution float EXRs? This may take several gigabytes.'
          : 'Write all active stages as full-resolution float EXRs? Large frames can use several gigabytes. Check free disk space first.',
      )
    )
      return;
    exporting = true;
    exportState();
    report('Writing EXRs…');
    try {
      const body = { stage: id === 'all' ? 'all' : current() };
      if (pair) body.comparison = comparison;
      const reply = await (await api('export', body)).json();
      report('Saved ' + reply.count + ' EXR file(s)' + (pair ? ' for A and B' : '') + ' in ' + reply.folder);
    } catch (e) {
      report(e.message);
    } finally {
      exporting = false;
      exportState();
    }
  };
function describeFrame(m) {
  const coding = cfg.isARRI ? (m.coding === 'hde13' ? 'HDE' : 'Packed') : m.format;
  if (!cfg.isARRI) {
    document.title = m.format + ' · Pictureformer';
    document.querySelector('h1 em').textContent = '/ ' + m.format;
    document.querySelector('[data-mode=arri]').hidden = true;
    $('recordRoutes').hidden = true;
    $('formNote').textContent = 'Keep the current development settings and change the picture formation.';
    $('sourceInfo').hidden = false;
    $('sourceInfo').textContent = [
      m.decoder,
      cfg.isRGB
        ? 'Reconstructed RGB'
        : cfg.isLegacyARRI
          ? (m.coding === 'hde12' ? 'HDE' : 'Packed') +
            (m.stored_cfa ? ' · CFA override, stored ' + m.stored_cfa : ' · CFA from ' + m.cfa_source)
          : 'Bayer · White ' + m.white_counts,
      ...(m.sequence_missing
        ? [
            'Sequence gap · ' +
              m.sequence_missing +
              ' missing · Offset from first number ' +
              m.sequence_offset,
          ]
        : []),
      ...(m.notes || []),
    ].join(' · ');
    if (cfg.isRGB) {
      document.querySelector('#raw h2').textContent = 'Linear RGB';
      $('raw').setAttribute('aria-label', 'Linear RGB development');
      routes.native = 'Source RGB';
    }
  }
  $('camera').textContent =
    coding +
    '   /   ' +
    m.width +
    ' × ' +
    m.height +
    '   /   ' +
    (m.cfa || 'RGB') +
    '   /   F' +
    String(m.frame).padStart(4, '0');
  $('meta').textContent = cfg.isARRI
    ? [
        coding + ' 13-bit',
        m.sensor,
        m.texture,
        m.ei
          ? 'As shot EI ' + m.ei + ' / ' + m.kelvin + ' K / tint ' + m.tint
          : 'Capture settings unavailable',
        m.black_al === null
          ? 'Black assumed at 256 for the sample. Verify manually.'
          : 'Header black ' + m.black_al + ' AL',
        m.max_al ? 'Max ' + m.max_al + ' AL' : 'Max unknown',
        cfg.dark ? 'Dark map loaded' : 'No dark map',
        cfg.flat ? 'Flat map loaded' : 'No flat map',
        'Unit calibration payload unused',
      ].join(' · ')
    : [
        m.frames && 'Frame ' + (m.frame + 1) + ' of ' + m.frames,
        m.first_image_no != null && 'Camera frame ' + (m.first_image_no + m.frame),
        m.capture_fps && m.capture_fps + ' fps',
        m.shutter_ns && format(m.shutter_ns / 1000000) + ' ms exposure',
        m.sequence_number != null && (m.container || m.format || 'RAW') + ' number ' + m.sequence_number,
        m.orientation != null && 'Stored orientation · LibRaw flip ' + m.orientation,
        !cfg.isRGB && 'Black R / Gr / Gb / B ' + m.black_counts.join(' / '),
        cfg.dark && 'Dark map loaded',
        cfg.flat && 'Flat map loaded',
        'Initial RGB gains ' + cfg.initial.options.wb.map((x) => x.toFixed(3)).join(' / '),
      ]
        .filter(Boolean)
        .join(' · ');
}

(async () => {
  cfg = await (await api('config')).json();
  initPlayer();
  if (cfg.ocio) ocioControls();
  document.querySelector('[data-mode=spektrafilm]').hidden = !cfg.hasSpektrafilm;
  document.body.classList.toggle('hasSpektrafilm', !!cfg.hasSpektrafilm);
  if (Object.hasOwn(comparisonNotes, cfg.initial.comparison)) initialComparison = cfg.initial.comparison;
  const m = cfg.info;
  library();
  describeFrame(m);
  fitFrame();
  window.addEventListener('resize', fitFrame);
  memory[cfg.initial.mode] = {
    options: cfg.initial.options,
    comparison: cfg.initial.mode === 'spektrafilm' ? initialComparison : undefined,
  };
  selectMode(cfg.initial.mode, false, cfg.initial.stage);
  if (cfg.initial.stage && current() !== cfg.initial.stage) {
    const info = $('sourceInfo');
    info.hidden = false;
    info.textContent =
      'Requested stage ' +
      cfg.initial.stage +
      ' was unavailable with the initial settings. ' +
      info.textContent;
  }
})().catch((e) => report(e.message));
