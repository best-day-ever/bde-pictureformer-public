// Each load has its own worker, WASM heap and lifetime. Closing the worker also
// releases the file and any decoder allocations on an error or cancellation.
class FileProblem extends Error {}

function rgbLayers(parts) {
  const layers = [];
  for (const part of parts) {
    if (!['scanline', 'tiled'].includes(part.type)) continue;
    const groups = new Map();
    for (const channel of part.channels) {
      if (channel.xSampling !== 1 || channel.ySampling !== 1 || channel.type === 'uint') continue;
      const match = /^(?:(.*)\.)?(r|red|g|green|b|blue)$/i.exec(channel.name);
      if (!match) continue;
      const prefix = match[1] || '';
      if (!groups.has(prefix)) groups.set(prefix, {});
      groups.get(prefix)[match[2][0].toLowerCase()] = channel.name;
    }
    for (const [prefix, {r, g, b}] of groups) {
      if (!(r && g && b)) continue;
      const title = parts.length > 1 ? (part.name || 'Part ' + (part.index + 1)) + ' / ' : '';
      layers.push({part, label: title + (prefix || 'RGB'), channels: [r, g, b],
        rank: !prefix ? 0 : /(^|\.)(beauty|combined|rgba)$/i.test(prefix) ? 1 : 2});
    }
  }
  return layers.sort((a, b) => a.rank - b.rank);
}

async function decode(buffer, index) {
  const bytes = new Uint8Array(buffer);
  if (bytes.length < 8 || new DataView(bytes.buffer).getUint32(0, true) !== 20000630) {
    throw new FileProblem('Choose an OpenEXR image.');
  }
  const m = await createOpenEXRModule({
    wasmBinary: Uint8Array.from(atob('/*WASM*/'), c => c.charCodeAt(0)),
    locateFile: () => 'openexr.wasm', printErr: () => {}
  });
  const ptr = m._malloc(bytes.length);
  if (!ptr) throw new FileProblem('Insufficient memory to read this EXR.');
  m.HEAPU8.set(bytes, ptr);
  const handle = m._exrw_open(ptr, bytes.length);
  const header = handle && m._exrw_header_json(handle);
  if (!header) throw new FileProblem('Could not read the OpenEXR header.');
  const all = rgbLayers(JSON.parse(m.UTF8ToString(header)).parts);
  if (!all.length) throw new FileProblem('Choose a flat EXR with full-resolution half or float RGB channels.');
  // A large first part must not prevent opening a smaller, valid layer.
  const layers = all.filter(({part: {width, height}}) =>
    [width, height].every(n => Number.isInteger(n) && n > 0 && n <= 8192) && width * height <= 24000000);
  if (!layers.length) throw new FileProblem('Choose a data window up to 24 MP and 8192 pixels per side.');
  if (!layers[index]) throw new FileProblem('The selected layer is unavailable. Reopen the file.');
  const { part, channels } = layers[index];
  const { width, height, compression } = part;
  const strings = channels.map(name => {
    const size = m.lengthBytesUTF8(name) + 1;
    const address = m._malloc(size);
    if (!address) throw new FileProblem('Insufficient memory to read this layer.');
    m.stringToUTF8(name, address, size);
    return address;
  });
  const size = width * height;
  if (m._exrw_decode(handle, part.index, ...strings, 0, 1) !== 0 ||
      m._exrw_result_failed_chunks(handle) || m._exrw_result_size(handle) !== size * 16 ||
      !m._exrw_result_ptr(handle)) {
    throw new FileProblem('Could not decode this EXR completely. Check the file or try a ZIP scanline export.');
  }
  const rgba = new Float32Array(m.HEAPU8.buffer, m._exrw_result_ptr(handle), size * 4);
  const rgb = new Float32Array(size * 3);
  for (let i = 0, j = 0; i < rgba.length; i += 4) {
    for (let c = 0; c < 3; c++) {
      if (!Number.isFinite(rgba[i + c])) throw new FileProblem('The selected RGB layer contains NaN or infinity.');
      rgb[j++] = rgba[i + c];
    }
  }
  const xy = part.attributes?.chromaticities;
  const input = Object.entries(inputPrimaries).find(([, values]) =>
    Array.isArray(xy) && xy.length === 8 && values.every((v, i) => Math.abs(xy[i] - v) < 0.0002));
  self.postMessage({ width, height, rgb, compression, input: input?.[0] || '0',
    tagged: !!xy, layers: layers.map(layer => layer.label) }, [rgb.buffer]);
}

self.onmessage = async ({ data: { buffer, index } }) => {
  try {
    await decode(buffer, index);
  } catch (error) {
    self.postMessage({ error: error instanceof FileProblem ? error.message : 'Could not open this EXR. Try a smaller, flat RGB file.' });
  }
};
