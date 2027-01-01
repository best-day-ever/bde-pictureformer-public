// Uploaded files never enter the catalog, URL, storage or reference requests.
let localPlate = null;
const activePlate = () => localPlate || plates[currentPlate];
const sourceOrigin = () => localPlate ? [0,4,1,2,3,2,3][Number(controls.inputSpace.value)]
  : Number(currentPlate ? plates[currentPlate].origin : controls.origin.value);
const sourceInput = () => localPlate ? Number(controls.inputSpace.value) : linearSource[sourceOrigin()];

async function decodeEXR(file, index, signal) {
  if (!file.size || file.size > 512 * 1024 ** 2) throw new Error('Choose an EXR up to 512 MiB.');
  // WebKit can lose access to a file from a file:// blob worker. Transfer
  // its buffer instead. FileReader also supports cancelling a superseded read.
  const buffer = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('Could not read the file. Choose it again.'));
    reader.onabort = () => reject(signal.reason);
    signal.addEventListener('abort', () => reader.abort(), {once:true});
    reader.readAsArrayBuffer(file);
  });
  signal.throwIfAborted();
  const url = URL.createObjectURL(new Blob([exrWorkerSource], {type:'text/javascript'}));
  let worker;
  return new Promise((resolve, reject) => {
    worker = new Worker(url);
    signal.addEventListener('abort', () => reject(signal.reason), {once:true});
    worker.onerror = event => {
      event.preventDefault();
      reject(new Error('Could not start the EXR decoder. Enable WebAssembly and Web Workers.'));
    };
    worker.onmessage = ({ data }) => data.error ? reject(new Error(data.error)) : resolve(data);
    worker.postMessage({buffer, index}, [buffer]);
  }).finally(() => {
    worker?.terminate();
    URL.revokeObjectURL(url);
  });
}

function releaseLocal() {
  clearTimeout(localPlate?.startupTimer);
  localPlate?.gpu?.destroy();
  localPlate = null;
  $('layer').replaceChildren();
}

function startRenderer(entry) {
  function fallback() {
    clearTimeout(entry.startupTimer);
    if (localPlate !== entry || entry.cpu) return;
    entry.cpu = true;
    queueRender();
  }
  // An unresponsive adapter must not block a full frame or PNG export.
  entry.startupTimer = setTimeout(fallback, 5000);
  createPictureGPU().then(gpu => {
    clearTimeout(entry.startupTimer);
    if (localPlate !== entry || entry.cpu) { gpu.destroy(); return; }
    entry.gpu = gpu;
    queueRender();
  }, fallback);
}

async function openLocal(file, index = 0) {
  cancelLoad();
  const request = pending = new AbortController();
  $('open-exr').setAttribute('aria-busy', 'true');
  $('load-status').textContent = 'Reading EXR on this device…';
  try {
    const {width, height, rgb, layers, input, compression, tagged} = await decodeEXR(file, index, request.signal);
    if (pending !== request) return;
    if (!currentPlate) savedBasis = controls.basis.value;
    if (location.hash) history.replaceState(null, '', location.href.split('#')[0]);
    const preserve = localPlate?.file === file && localPlate?.detected === input;
    releaseLocal();
    currentPlate = scene = 'local';
    const entry = localPlate = {
      file, index, detected:input, title:file.name, kind:compression === 'NONE' ? 'EXR' : compression,
      note:'Stored RGB, alpha ignored. ' + (input !== '0' ? 'Primaries matched. Check the input encoding.'
        : tagged ? 'Unknown primaries. Check the input space.' : 'No primaries tag. Choose the input space.'),
      queue:Promise.resolve()
    };
    if (!preserve) {
      controls.inputSpace.value = input;
      controls.basis.value = '0';
    }
    $('layer').replaceChildren(...layers.map((label, i) => new Option(label, i)));
    $('layer').value = String(index);
    setDimensions(width, height, rgb);
    plateUI();
    refreshInterface();
    queueRender(true);
    startRenderer(entry);
  } catch (error) {
    if (request !== pending) return;
    $('error').textContent = error.message;
    $('error').hidden = false;
  } finally {
    if (pending === request) {
      pending = null;
      $('open-exr').removeAttribute('aria-busy');
      $('load-status').textContent = '';
    }
  }
}

$('open-exr').addEventListener('click', () => $('local-file').click());
$('local-file').addEventListener('change', event => {
  const file = event.target.files[0];
  event.target.value = '';
  if (file) openLocal(file);
});
$('layer').addEventListener('change', event => {
  const index = Number(event.target.value);
  event.target.value = String(localPlate.index);
  openLocal(localPlate.file, index);
});

for (const name of ['dragenter', 'dragover', 'drop']) {
  window.addEventListener(name, event => {
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault();
    document.body.classList.toggle('dropping', name !== 'drop');
    if (name === 'drop' && event.dataTransfer.files.length) openLocal(event.dataTransfer.files[0]);
    else event.dataTransfer.dropEffect = 'copy';
  });
}
window.addEventListener('dragleave', event => {
  if (!event.relatedTarget) document.body.classList.remove('dropping');
});

// The export is the complete Pictureformer frame, without the surround or wipe.
$('save-png').addEventListener('click', () => {
  const panel = renderPanels.find(p => p.id === 'pf' && !p.figure.hidden);
  if (!localPlate || !panel || panel.drawn !== frameKey('pf', settings())) return;
  const name = localPlate.file.name.replace(/\.exr$/i, '') + '-Pictureformer.png';
  panel.canvas.toBlob(blob => {
    if (!blob) return;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  });
});

// Serialize A and B on one device. The token invalidates stale slider positions,
// even if a different file has exactly the same dimensions and settings.
function renderGPU(id, key, state) {
  if (jobs.has(key)) return;
  const entry = localPlate;
  const token = {};
  const current = () => jobs.get(key) === token && localPlate === entry;
  jobs.set(key, token);
  const params = {...state, input:sourceInput()};
  if (id === 'base') params.mix = params.flight = 0;
  entry.queue = entry.queue.then(async () => {
    if (!current() || !entry.gpu) return;
    try {
      const image = await entry.gpu.render(nativeRGB, W, H, params, current);
      if (image && current()) finishFrame(key, image);
    } catch {
      if (localPlate !== entry) return;
      entry.gpu.destroy();
      entry.gpu = null;
      entry.cpu = true;
      jobs.clear();
      queueRender();
    }
  });
}
