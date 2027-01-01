// One source per session. Prefetch only one frame at a time so seeking wins over read-ahead.
let frameIndex = 0,
  total = 1,
  start = 0,
  end = 0,
  rate = 24,
  loop = true;
let playing = false,
  warming = null,
  deadline = 0,
  tick = 0,
  waiting = false,
  aheadError = null;
let generation = 0,
  wanted = null,
  fetching = false,
  ranges = [];
let rawRanges = [],
  rgbRanges = [],
  liveDirty = false,
  livePending = false,
  shownStage;
let measuredAt = 0,
  measuredFrames = 0;
let zoomFactor = 1,
  inactiveZoom = 1,
  shownCrop = null,
  heldCrop = null,
  drag,
  moved = false;
let memoryLimit,
  used = 0;
const decoded = new Map(),
  urls = new Set();
const frameTag = (index) => 'F' + String(index).padStart(5, '0');
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const cropKey = (index, crop) => index + (crop ? JSON.stringify(crop) : '');
const cropNow = () => (center && !playing ? { center, zoom: zoomFactor } : null);

// The monitor texture contains signed linear RGB before white balance.
// Keep source-changing controls and full-resolution requests on the server.
const streaming = () => $('stream').checked;
let shader,
  textureKey = null,
  dialTick = 0,
  dialStart = 0,
  dialCount = 0,
  lastDial = -Infinity,
  dialDue = 0,
  dialDirty = false,
  dialRevision = 0;

function dialKey(crop) {
  if (
    crop ||
    paired() ||
    pinned ||
    !$('highRate').checked ||
    !$('useMetal').checked ||
    !$('liveGrade').checked ||
    !shader?.supported(opts, current())
  )
    return null;
  return JSON.stringify([
    opts.method,
    opts.black,
    opts.gain,
    ...['reconstruct', 'black', 'calibration'].map((k) => opts.bypass.includes(k)),
  ]);
}
function leaveDials() {
  cancelAnimationFrame(dialTick);
  dialTick = 0;
  textureKey = null;
  dialDirty = false;
  $('dialFrame').hidden = true;
  $('scope').style.visibility = '';
  $('dialRate').textContent = '';
}
function disableDials() {
  leaveDials();
  shader = null;
  $('highRate').checked = false;
  $('highRate').disabled = true;
  refreshPlayback();
  $('dialRate').textContent = 'WebGL unavailable · server preview';
}
function paintDials(entry) {
  // A raw edit may arrive during the upload. Finish this submitted frame
  // with consistent controls and let the next decode pick up the edit.
  const same = entry.dialKey === dialKey(entry.crop);
  if (
    !shader ||
    !shader.upload(entry.rgb, ...entry.size) ||
    !shader.draw(same ? opts : entry.submitted, current())
  ) {
    disableDials();
    return false;
  }
  textureKey = entry.dialKey;
  if (same && dialDirty) recordDial(performance.now());
  $('frame').hidden = true;
  $('dialFrame').hidden = false;
  $('scope').style.visibility = 'hidden';
  $('pin').disabled = true;
  $('encoding').textContent = 'GPU · 2.4 monitor preview';
  $('range').textContent = 'Turn off ProMotion for scopes and wipe';
  $('rendererState').textContent = 'Metal + WebGL';
  return true;
}
function recordDial(now) {
  dialDirty = false;
  if (now - lastDial > 200) {
    dialStart = now;
    dialCount = 0;
  } else {
    dialCount++;
    if (now - dialStart >= 500) {
      $('dialRate').textContent = Math.round((1000 * dialCount) / (now - dialStart)) + ' Hz dials';
      dialStart = now;
      dialCount = 0;
    }
  }
  lastDial = now;
  const interval = 1000 / 120;
  dialDue = now - dialDue > interval ? now + interval : Math.max(dialDue + interval, now + interval / 2);
}
function redrawDials() {
  dialTick = 0;
  if (!ready || !textureKey || textureKey !== dialKey(cropNow())) return;
  const now = performance.now();
  if (dialDirty && now >= dialDue - 0.3) {
    if (!shader.draw(opts, current())) return disableDials();
    recordDial(now);
  }
  // Stay on the display clock through gaps between input callbacks.
  // Leave the GPU idle when no control has actually changed.
  if (dialDirty || now - lastDial < 100) dialTick = requestAnimationFrame(redrawDials);
}
function refreshPlayback() {
  pause(false);
  leaveDials();
  resetCache();
  configureStream();
  rawRanges = rgbRanges = [];
  requestFrame(frameIndex);
}
function configureStream() {
  $('warm').disabled = streaming();
  $('highRate').disabled = pinned || !shader || !$('useMetal').checked || !$('liveGrade').checked;
  if ($('highRate').disabled) $('highRate').checked = false;
  for (const id of ['cacheMB', 'rawShare', 'recommend', 'applyCache']) $(id).disabled = streaming();
}

function freeUrls() {
  const keep = new Set([page, last, filmPair?.a.src, filmPair?.b.src]);
  for (const entry of decoded.values()) for (const image of entry.images) keep.add(image.src);
  for (const url of urls) {
    if (!keep.has(url)) {
      URL.revokeObjectURL(url);
      urls.delete(url);
    }
  }
}

function resetCache() {
  generation++;
  decoded.clear();
  used = 0;
  ranges = [];
  wanted = null;
  livePending = liveDirty = false;
  freeUrls();
  drawBuffer();
}

function remember(entry) {
  const key = cropKey(entry.index, entry.crop);
  used -= decoded.get(key)?.bytes || 0;
  decoded.set(key, entry);
  used += entry.bytes;
  for (const image of entry.images) urls.add(image.src);
  while (used > memoryLimit && decoded.size > 1) {
    const oldest = decoded.keys().next().value;
    used -= decoded.get(oldest).bytes;
    decoded.delete(oldest);
  }
  freeUrls();
}

function drawBuffer() {
  if (total <= 1) return;
  const canvas = $('buffered'),
    ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  function stripe(a, b, color, raw = false) {
    ctx.fillStyle = color;
    ctx.fillRect(
      (a * canvas.width) / total,
      raw ? 0 : 4,
      Math.max(1, ((b + 1 - a) * canvas.width) / total),
      3,
    );
  }
  stripe(start, end, '#574432');
  let resident = 0;
  for (const [a, b] of rawRanges) {
    stripe(a, b, '#f5ad69', true);
    resident += Math.max(0, Math.min(end, b) - Math.max(start, a) + 1);
  }
  let rgb = 0;
  for (const [a, b] of rgbRanges) {
    stripe(a, b, '#b1a3e2', true);
    rgb += Math.max(0, Math.min(end, b) - Math.max(start, a) + 1);
  }
  $('resident').textContent = 'RAW ' + resident + '/' + (end - start + 1) + (rgb ? ' · RGB ' + rgb : '');
  cacheHint();
  let count = 0;
  for (const [a, b] of ranges) {
    stripe(a, b, '#5e9792');
    count += Math.max(0, Math.min(end, b) - Math.max(start, a) + 1);
  }
  for (const item of decoded.values()) {
    if (!item.crop) stripe(item.index, item.index, '#82dfcf');
  }
  $('filled').textContent = count + '/' + (end - start + 1);
  $('bounds').textContent = start + '–' + end;
  $('play').disabled = start === end;
}

async function fetchPreview(index, crop, warm = false) {
  const pair = paired();
  const key = dialKey(crop);
  const submitted = key ? structuredClone(opts) : null;
  const res = await api(pair ? 'pair' : 'view', {
    ...(streaming() && playing ? { next: after(index) } : {}),
    ...(key ? { dials: true } : {}),
    frame: index,
    warm,
    ...crop,
    ...(pair ? { comparison } : {}),
  });
  if (res.headers.has('X-RGB')) {
    const rgb = new Float32Array(await res.arrayBuffer());
    return {
      images: [],
      bytes: rgb.byteLength,
      rgb,
      size: JSON.parse(res.headers.get('X-RGB')),
      dialKey: key,
      submitted,
      index,
      crop,
      headers: res.headers,
    };
  }
  const data = pair ? await res.json() : null;
  const blob = pair ? null : await res.blob();
  const links = pair ? [pngUrl(data.native), pngUrl(data.other)] : [URL.createObjectURL(blob)];
  try {
    const images = await Promise.all(links.map(decodeImage));
    const bytes =
      images.reduce((sum, image) => sum + 4 * image.naturalWidth * image.naturalHeight, 0) +
      (pair ? data.native.length + data.other.length : blob.size);
    return { images, bytes, index, crop, headers: res.headers, mae: data?.mae, peak: data?.peak };
  } catch (error) {
    for (const url of links) URL.revokeObjectURL(url);
    throw error;
  }
}

function present(entry) {
  const key = cropKey(entry.index, entry.crop);
  decoded.delete(key);
  if (streaming()) used -= entry.bytes;
  else decoded.set(key, entry);
  frameIndex = entry.index;
  shownCrop = entry.crop;
  shownStage = current();
  $('rendererState').textContent = entry.headers.get('X-Renderer') || 'CPU';
  $('rendererState').title = cfg.playback.device + ' · ' + entry.headers.get('X-Render-Ms') + ' ms on server';
  if (playing) {
    const now = performance.now();
    if (++measuredFrames >= Math.min(24, Math.max(4, rate))) {
      $('playingRate').textContent = ((1000 * measuredFrames) / (now - measuredAt)).toFixed(1) + ' fps';
      measuredAt = now;
      measuredFrames = 0;
    }
  }
  const info = JSON.parse(entry.headers.get('X-Frame-Info'));
  if (cfg.info.frame !== info.frame) {
    Object.assign(cfg.info, info);
    describeFrame(cfg.info);
  }
  if (total > 1) {
    $('position').value = $('seek').value = frameIndex;
  }
  if (entry.rgb) {
    if (!paintDials(entry)) return;
  } else {
    leaveDials();
    if (paired()) paintPair(entry, current());
    else paintFrame(entry, current());
  }
  transformPlate();
  freeUrls();
  ready = true;
  exportState();
  if (!playing && !paired()) queueThumbnails();
  report(center && !playing ? 'Detail · ' + zoomLabel() + ' · EXR exports the full frame.' : '');
}

function after(index) {
  return index < end ? index + 1 : loop ? start : null;
}

function background() {
  if (warming !== null) {
    // Don't chase evictions through a long clip once the selected range stops fitting.
    const firstGap = (coverage) => {
      let next = start;
      for (const [a, b] of coverage) {
        if (a > next) break;
        next = Math.max(next, b + 1);
      }
      return next;
    };
    const missing =
      cfg.playback.rawPercent >= 70
        ? Math.min(firstGap([...rawRanges, ...rgbRanges].sort((a, b) => a[0] - b[0])), firstGap(ranges))
        : firstGap(ranges);
    if (missing < warming) {
      stopWarm();
      report('Cache full. Shorten the range or adjust Cache settings.');
    } else if (missing <= end) {
      warming = missing + 1;
      return { index: missing, crop: null, warm: true };
    } else stopWarm();
  }
  if (playing && ready) {
    let index = frameIndex;
    for (let i = 0; i < Math.min(streaming() ? 2 : 6, end - start); i++) {
      index = after(index);
      if (index === null) break;
      if (!decoded.has(cropKey(index, null))) {
        if (aheadError?.index === index) break;
        return { index, crop: null, ahead: true };
      }
      if (livePending || used + decoded.get(cropKey(index, null)).bytes > memoryLimit) break;
    }
  }
  return null;
}

async function pump() {
  if (fetching || timer) return;
  // Coalesce a stream of input events. Give a submitted edit one display frame
  // before requesting the next so a fast drag cannot starve the transport.
  if (playing && liveDirty && !livePending && !wanted) {
    resetCache();
    livePending = true;
    aheadError = null;
  }
  const task = wanted || background();
  if (!task) return;
  const { index, crop } = task;
  const key = cropKey(index, crop),
    epoch = generation,
    revision = dialRevision,
    ticket = request;
  fetching = true;
  try {
    const entry = await fetchPreview(index, crop, !!task.warm);
    if (
      epoch !== generation ||
      (streaming() && ticket !== request) ||
      (!entry.rgb && revision !== dialRevision)
    ) {
      for (const image of entry.images) URL.revokeObjectURL(image.src);
      return;
    }
    remember(entry);
    ranges = JSON.parse(entry.headers.get('X-Buffered'));
    rawRanges = JSON.parse(entry.headers.get('X-Resident'));
    rgbRanges = JSON.parse(entry.headers.get('X-Reconstructed'));
    const bytes = JSON.parse(entry.headers.get('X-Memory'));
    $('filled').title =
      'Previews · ' +
      bytes[0] +
      ' / ' +
      bytes[1] +
      ' MiB. RAW frames · ' +
      bytes[2] +
      ' / ' +
      bytes[3] +
      ' MiB.';
    $('cacheUse').textContent =
      $('filled').title +
      ' Browser · ' +
      Math.round(used / 1024 ** 2) +
      ' / ' +
      Math.round(memoryLimit / 1024 ** 2) +
      ' MiB.';
    if (streaming())
      $('cacheUse').textContent = 'No retained frames · one decode in flight, up to two views queued';
    drawBuffer();
    if (wanted && cropKey(wanted.index, wanted.crop) === key) {
      if (playing && entry.rgb && entry.dialKey === dialKey(entry.crop)) liveDirty = false;
      const repaint = wanted.edit && liveDirty;
      wanted = null;
      present(entry);
      if (repaint) updateStill();
    }
  } catch (error) {
    if (epoch !== generation) return;
    const matches = wanted && cropKey(wanted.index, wanted.crop) === key;
    if (matches && wanted.edit && liveDirty) return updateStill();
    if (matches || (task.warm && warming === index + 1 && !wanted && ticket === request)) {
      wanted = null;
      pause(false);
      if (!ready && paired()) {
        $('pairStatus').textContent = 'Paired preview unavailable';
        $('pairStatus').hidden = false;
      }
      report(frameTag(index) + ' · ' + error.message);
    } else if (task.ahead && playing && ticket === request) {
      // Let the viewer finish the good frames before stopping at a damaged frame.
      aheadError = { index, message: error.message };
    }
  } finally {
    fetching = false;
    pump();
  }
}

function requestFrame(index, delay = 0) {
  // A new crop, fit or seek can replace an in-flight paused edit. Never let
  // an old response with the same frame and crop stand in for the new grade.
  if (!playing && liveDirty) resetCache();
  request++;
  clearTimeout(timer);
  timer = null;
  frameIndex = index;
  const crop = cropNow();
  const hit = !streaming() && decoded.get(cropKey(index, crop));
  if (hit) {
    wanted = null;
    present(hit);
    pump();
    return;
  }
  ready = false;
  exportState();
  $('pin').disabled = !pinned;
  wanted = { index, crop };
  if (paired() && !playing) {
    $('pairStatus').textContent = 'Rendering both sides…';
    $('pairStatus').hidden = false;
  }
  report('Rendering ' + frameTag(index) + '…');
  if (delay)
    timer = setTimeout(() => {
      timer = null;
      pump();
    }, delay);
  else pump();
}

function stopWarm() {
  warming = null;
  $('warm').textContent = 'Cache';
  $('warm').setAttribute('aria-pressed', 'false');
}

function pause(refine = true) {
  stopWarm();
  cancelAnimationFrame(tick);
  const wasPlaying = playing;
  const refresh = livePending || liveDirty || (wasPlaying && streaming() && !ready);
  if (wasPlaying && streaming()) {
    resetCache();
    api('stop').catch((e) => report(e.message));
  }
  if (refresh) resetCache();
  playing = false;
  $('playingRate').textContent = '';
  aheadError = null;
  zoomControls();
  waiting = false;
  $('play').setAttribute('aria-pressed', 'false');
  $('play').textContent = 'Play';
  exportState();
  if ((wasPlaying || refresh) && refine) {
    report();
    if (center || refresh) requestFrame(frameIndex, 0);
    else if (!paired()) queueThumbnails();
  }
}

function advance(now) {
  if (!playing) return;
  if (ready && now >= deadline) {
    const next = after(frameIndex);
    if (next === null || next === frameIndex) return pause();
    const entry = decoded.get(cropKey(next, null));
    if (entry) {
      livePending = false;
      present(entry);
      const interval = 1000 / rate;
      deadline = now > deadline + interval ? now + interval : deadline + interval;
      waiting = false;
    } else if (aheadError?.index === next) {
      const message = aheadError.message;
      pause(false);
      report(frameTag(next) + ' · ' + message);
      return;
    } else if (!waiting) {
      report('Buffering ' + frameTag(next) + '…');
      waiting = true;
    }
  }
  pump();
  tick = requestAnimationFrame(advance);
}

function play() {
  if (playing) return pause();
  if (total <= 1 || exporting || start === end) return;
  stopWarm();
  cancelPick();
  clearTimeout(thumbTimer);
  thumbKey = null;
  playing = true;
  measuredAt = performance.now();
  measuredFrames = 0;
  if (wanted?.edit || streaming()) resetCache();
  zoomControls();
  $('play').setAttribute('aria-pressed', 'true');
  $('play').textContent = 'Pause';
  exportState();
  deadline = performance.now() + 1000 / rate;
  requestFrame(frameIndex < start || frameIndex >= end ? start : frameIndex);
  tick = requestAnimationFrame(advance);
}

function seek(index, scrub = false) {
  if (total <= 1 || !Number.isInteger(index)) return;
  pause(false);
  cancelPick();
  index = clamp(index, 0, total - 1);
  $('position').value = $('seek').value = index;
  requestFrame(index, scrub ? 45 : 0);
}

function zoomLabel() {
  return Number(zoomFactor.toFixed(2)) + '×';
}

// The displayed crop can lag a gesture. Transform the cached pixels immediately.
function transformPlate() {
  const target = center || [0.5, 0.5];
  function apply(el, crop) {
    const scale = zoomFactor / (crop?.zoom || 1);
    const from = crop?.center || [0.5, 0.5];
    const [dy, dx] = from.map((x, i) => (x - target[i]) * zoomFactor + (1 - scale) / 2);
    el.style.transform = 'translate(' + 100 * dx + '%, ' + 100 * dy + '%) scale(' + scale + ')';
    return clamp(($('wipe').valueAsNumber - dx * 100) / scale, 0, 100);
  }
  apply($('frame'), shownCrop);
  apply($('dialFrame'), shownCrop);
  // A held image can be a detailed crop while the playing image is an overview, or vice versa.
  const cut = apply($('hold'), paired() ? shownCrop : heldCrop);
  $('plate').style.setProperty('--cut', cut + '%');
}

function zoomControls() {
  $('pick').disabled = !!center || playing;
  $('zoom').setAttribute('aria-pressed', String(!!center));
  $('zoom').textContent = center ? zoomLabel() : 'Detail';
  $('zoomOut').disabled = !center;
  $('zoomIn').disabled = zoomFactor >= 64;
  $('plate').classList.toggle('detail', !!center);
  $('frame').style.imageRendering = $('hold').style.imageRendering = zoomFactor >= 4 ? 'pixelated' : 'auto';
}

function zoom(point, scale = point ? 16 : 1, delay = 60) {
  if (!paired() && pinned) $('pin').click();
  cancelPick();
  zoomFactor = clamp(scale, 1, 64);
  const edge = 0.5 / zoomFactor;
  center = zoomFactor === 1 ? null : point.map((x) => clamp(x, edge, 1 - edge));
  zoomControls();
  if (shownCrop && !playing) {
    const overview = decoded.get(cropKey(frameIndex, null));
    if (overview && !overview.rgb) {
      shownCrop = null;
      if (paired()) {
        filmPair = { a: overview.images[0], b: overview.images[1] };
        showPair();
      } else {
        page = overview.images[0].src;
        showPin();
      }
    }
  }
  transformPlate();
  if (!playing) requestFrame(frameIndex, delay);
}

function magnify(multiplier, cursor = [0.5, 0.5]) {
  const next = clamp(zoomFactor * multiplier, 1, 64);
  const origin = center || [0.5, 0.5];
  zoom(
    origin.map((x, i) => x + (cursor[i] - 0.5) * (1 / zoomFactor - 1 / next)),
    next,
    130,
  );
}

function localPoint(event) {
  const r = $('plate').getBoundingClientRect();
  return [(event.clientY - r.top) / r.height, (event.clientX - r.left) / r.width];
}
const plate = $('plate');
$('zoom').onclick = () => zoom(center ? null : [0.5, 0.5]);
$('zoomIn').onclick = () => magnify(2);
$('zoomOut').onclick = () => magnify(0.5);
plate.addEventListener(
  'wheel',
  (event) => {
    event.preventDefault();
    const amount = event.deltaY * (event.deltaMode ? 16 : 1);
    magnify(Math.exp(-clamp(amount, -160, 160) * 0.006), localPoint(event));
  },
  { passive: false },
);
plate.addEventListener(
  'pointerdown',
  (event) => {
    moved = false;
    if (!center || event.button > 1 || (event.target === $('wipe') && !event.shiftKey && event.button !== 1))
      return;
    event.preventDefault();
    drag = { id: event.pointerId, at: localPoint(event), center };
    plate.setPointerCapture(event.pointerId);
    plate.classList.add('dragging');
  },
  true,
);
plate.addEventListener('pointermove', (event) => {
  if (event.pointerId !== drag?.id) return;
  const point = localPoint(event);
  if (!moved && Math.hypot(...point.map((x, i) => x - drag.at[i])) < 0.004) return;
  moved = true;
  zoom(
    point.map((x, i) => drag.center[i] + (drag.at[i] - x) / zoomFactor),
    zoomFactor,
    140,
  );
});
plate.addEventListener('lostpointercapture', () => {
  drag = null;
  plate.classList.remove('dragging');
});
plate.addEventListener(
  'click',
  (event) => {
    if (moved) event.stopImmediatePropagation();
    moved = false;
  },
  true,
);

function initPlayer() {
  frameIndex = cfg.info.frame ?? 0;
  total = cfg.playback.count;
  rate = cfg.playback.fps;
  $('useMetal').checked = cfg.playback.metal;
  $('useMetal').disabled = !cfg.playback.metal;
  $('streamLabel').hidden = !cfg.playback.canStream;
  $('stream').checked = cfg.playback.stream;
  if (cfg.playback.metal) {
    shader = createDialShader($('dialFrame'));
    $('highRateLabel').hidden = !shader;
    $('dialFrame').addEventListener('webglcontextlost', disableDials);
  }
  configureStream();
  $('cacheMB').value = cfg.playback.cacheMB;
  $('rawShare').value = cfg.playback.rawPercent;
  memoryLimit = Math.min(192, cfg.playback.cacheMB / 4) * 1024 ** 2;
  end = total - 1;
  $('transport').hidden = total === 1;
  $('position').max = $('seek').max = end;
  $('position').value = $('seek').value = frameIndex;
  $('duration').textContent = '/ ' + end;
  $('speed').value = rate;
  $('filled').title = 'Rendered previews in memory · ' + cfg.playback.cacheMB + ' MiB server cache';
  zoomControls();
  drawBuffer();
}

$('speed').onchange = (e) => {
  if (e.target.validity.valid && e.target.value) rate = e.target.valueAsNumber;
  e.target.value = rate;
};
$('play').onclick = play;
$('seek').oninput = (e) => seek(e.target.valueAsNumber, true);
$('position').onchange = (e) => {
  seek(e.target.valueAsNumber);
  e.target.value = frameIndex;
};
$('prev').onclick = () => seek(frameIndex - 1);
$('next').onclick = () => seek(frameIndex + 1);
$('loop').onclick = () => {
  loop = !loop;
  $('loop').setAttribute('aria-pressed', String(loop));
};
for (const id of ['markIn', 'markOut', 'fullRange']) {
  $(id).onclick = () => {
    pause();
    if (id === 'fullRange') [start, end] = [0, total - 1];
    if (id === 'markIn') [start, end] = [frameIndex, Math.max(frameIndex, end)];
    if (id === 'markOut') [start, end] = [Math.min(frameIndex, start), frameIndex];
    drawBuffer();
  };
}
$('warm').onclick = () => {
  if (warming !== null) return stopWarm();
  report();
  pause();
  warming = start;
  $('warm').textContent = 'Stop';
  $('warm').setAttribute('aria-pressed', 'true');
  pump();
};
$('clearCache').onclick = async () => {
  pause(false);
  rawRanges = [];
  rgbRanges = [];
  resetCache();
  const epoch = generation;
  try {
    await (await api('clear')).json();
    if (epoch === generation) requestFrame(frameIndex);
  } catch (e) {
    report(e.message);
  }
};
document.addEventListener('visibilitychange', () => {
  if (document.hidden && playing) pause();
});
document.addEventListener('keydown', (event) => {
  if (
    event.defaultPrevented ||
    event.isComposing ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey ||
    event.target.isContentEditable ||
    event.target.closest?.('input:not(#seek), select, textarea')
  )
    return;
  const key = event.key.toLowerCase();
  const actions = { '+': 'zoomIn', '=': 'zoomIn', '-': 'zoomOut' };
  if (total > 1)
    Object.assign(actions, { arrowleft: 'prev', arrowright: 'next', i: 'markIn', o: 'markOut', ' ': 'play' });
  if (key === 'f') zoom(null);
  else if (Object.hasOwn(actions, key)) {
    if (event.repeat && key === ' ') return;
    $(actions[key]).click();
  } else return;
  event.preventDefault();
});

function updateStill() {
  pause(false);
  resetCache();
  requestFrame(frameIndex);
  wanted.edit = true;
}

function liveChange() {
  if (!$('liveGrade').checked || shownStage !== current()) return false;
  if (ready && textureKey && textureKey === dialKey(cropNow()) && !livePending && !liveDirty) {
    // Only signed reconstructions can be regraded. Crops and server
    // fallbacks already include the previous grade, even when still in flight.
    dialRevision++;
    const previousSize = decoded.size;
    for (const [key, entry] of decoded) {
      if (entry.rgb) continue;
      used -= entry.bytes;
      decoded.delete(key);
    }
    if (previousSize !== decoded.size) freeUrls();
    dialDirty = true;
    if (!dialTick) dialTick = requestAnimationFrame(redrawDials);
    return true;
  }
  if (!playing) {
    if (paired() || center) return false;
    if (wanted?.edit) liveDirty = true;
    else if (ready) updateStill();
    else return false;
    return true;
  }
  // Keep the transport running while the opening view is still arriving.
  if (!ready && !wanted) return false;
  liveDirty = true;
  pump();
  return true;
}

function cacheHint() {
  const mb = $('cacheMB').valueAsNumber,
    share = $('rawShare').valueAsNumber;
  $('shareValue').value = share + '%';
  const fit = Math.floor((mb * share) / 100 / (cfg.playback.rawMB + 12));
  $('cacheHint').textContent = streaming()
    ? 'Each pass decodes the clip again. Turn Stream off to cache frames.'
    : Number.isFinite(fit)
      ? 'About ' +
        fit +
        ' RAW frames with reconstruction. Orange shows RAW, lilac shows reconstructed RGB and teal shows rendered previews.' +
        (share >= 70 ? ' Cache fills both.' : ' Cache prioritizes previews.')
      : '';
}
$('cacheMB').oninput = $('rawShare').oninput = cacheHint;
$('recommend').onclick = () => {
  $('cacheMB').value = cfg.playback.recommended;
  $('rawShare').value = 85;
  cacheHint();
};
$('useMetal').onchange =
  $('stream').onchange =
  $('highRate').onchange =
  $('liveGrade').onchange =
    refreshPlayback;
$('cacheSettings').ontoggle = fitFrame;
$('cacheForm').onsubmit = async (e) => {
  e.preventDefault();
  const limits = { cacheMB: $('cacheMB').valueAsNumber, rawPercent: $('rawShare').valueAsNumber };
  $('applyCache').disabled = true;
  try {
    await (await api('resize', limits)).json();
    Object.assign(cfg.playback, limits);
    memoryLimit = Math.min(192, limits.cacheMB / 4) * 1024 ** 2;
    pause(false);
    rawRanges = [];
    rgbRanges = [];
    resetCache();
    requestFrame(frameIndex);
  } catch (error) {
    report(error.message);
  } finally {
    $('applyCache').disabled = false;
  }
};
