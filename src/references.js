// The references receive exposed scene records, never Pictureformer's output.
// Only byte-for-byte pinned data files are accepted. No remote scripts.
const views = {
  pf:     { label: 'Pictureformer', compact: 'PF', detail: 'Pointwise' },
  base:   { label: 'Pictureformer (Mix Off)', compact: 'PF Mix Off', detail: 'Separate RGB curves' },
  aces:   { label: 'ACES 2.0', detail: 'SDR · 100 nits' },
  reveal: { label: 'REVEAL', detail: 'ARRI · LogC4', edge: 65 },
  k1s1:   { label: 'K1S1', detail: 'ARRI · Classic 709', edge: 33 },
  agx:    { label: 'AgX', detail: 'Blender · Base', edge: 57 },
  tcam:   { label: 'T-CAM v3', detail: 'OCIO port · E-Gamut 2', edge: 64 },
  spektrafilm: { label: 'spektrafilm', detail: '500T / 2383 · 65³', edge: 65 }
};
// Local comparison tables are optional. Only offer views available in this build.
for (const [id, view] of Object.entries(views)) {
  if (view.edge && !Object.hasOwn(referenceFiles, id)) delete views[id];
}
const loadedTables = new Map();
const downloads = new Map();
const failedTables = new Set();

async function referenceText(id, localFile) {
  const {inline, url, digest} = referenceFiles[id];
  if (inline && id !== 'spektrafilm') return atob(inline); // Verified by the private build.
  let bytes;
  if (localFile) {
    bytes = await localFile.arrayBuffer();
  } else if (inline) {
    // The downloadable cube is ASCII. Check it on every path.
    bytes = new TextEncoder().encode(atob(inline));
  } else {
    const response = await fetch(url, {
      credentials: 'omit', referrerPolicy: 'no-referrer', signal: AbortSignal.timeout(30000)
    });
    if (!response.ok) throw new Error('Reference download failed');
    bytes = await response.arrayBuffer();
  }
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  if (Array.from(hash, b => b.toString(16).padStart(2, '0')).join('') !== digest) {
    throw new Error('Unexpected reference table');
  }
  return new TextDecoder().decode(bytes);
}

// Only for the pinned files. The 101 input knots before the T-CAM cube are
// the identity ramp 0..63. The separate 1024-entry T-Log curve is nonlinear.
function tableNumbers(text, count) {
  const numbers = new Float32Array(count);
  const number = /[-+]?(?:\d*\.)?\d+(?:[Ee][-+]?\d+)?/g;
  let match, index = 0;
  while ((match = number.exec(text))) numbers[index++] = Number(match[0]);
  if (index !== count) throw new Error('Incomplete reference table');
  return numbers;
}

async function loadTable(id, onVerified, localFile) {
  const [file, shaper] = await Promise.all([referenceText(id, localFile), id === 'tcam' ? referenceText('tlog') : null]);
  const start = file.match(/^(?:# Cube|LUT_3D_SIZE +\d+)\s*$/m);
  const edge = views[id].edge;
  const data = tableNumbers(file.slice(start.index + start[0].length), 3 * edge ** 3);
  const curve = shaper && tableNumbers(shaper.split('# InputLUT')[1], 1024 * 3).filter((_, i) => i % 3 === 0);
  onVerified?.(file);
  return {edge, data, curve};
}

function tLog(x, curve) {
  if (x <= curve[0]) return 0;
  if (x >= curve[1023]) return 1;
  let low = 0, high = 1023;
  while (low + 1 < high) {
    const mid = (low + high) >>> 1;
    if (curve[mid] <= x) low = mid;
    else high = mid;
  }
  return (low + (x - curve[low]) / (curve[high] - curve[low])) / 1023;
}

// R changes fastest. Order the fractional coordinates to find the containing
// tetrahedron and walk its three edges from the lowest to highest corner.
function tetra(table, r, g, b) {
  const {edge, data} = table;
  const last = edge - 1;
  r = clamp(r) * last; g = clamp(g) * last; b = clamp(b) * last;
  const ir = Math.min(r | 0, last - 1), ig = Math.min(g | 0, last - 1), ib = Math.min(b | 0, last - 1);
  const p = 3 * (ir + edge * (ig + edge * ib));
  let x = r - ir, y = g - ig, z = b - ib;
  let u = 3, v = 3 * edge, w = 3 * edge * edge;
  if (y > x) { [x,y] = [y,x]; [u,v] = [v,u]; }
  if (z > y) { [y,z] = [z,y]; [v,w] = [w,v]; }
  if (y > x) { [x,y] = [y,x]; [u,v] = [v,u]; }
  const q = p + u, s = q + v, t = s + w;
  const at = c => (1-x)*data[p+c] + (x-y)*data[q+c] + (y-z)*data[s+c] + z*data[t+c];
  return [at(0), at(1), at(2)];
}

const logC4 = x => x <= -.01805699612 ? 0 : .064795419634*Math.log2(2231.82630906769*x + 64) - .295908392683;
const encoders = {
  k1s1: x => x <= .010591 ? 5.367654795273*x + .092809356996
    : .247189638319*Math.log10(5.555555555556*x + .052272275025) + .385536998692,
  reveal: logC4,
  spektrafilm: logC4,
  agx: x => (Math.log2(Math.max(1e-12, x)) + 12.47393) / 24.9999988117,
  tcam: (x, curve) => tLog(x, curve)
};

function referencePixel(id, origin, exposure) {
  const matrix = referenceMatrices[id][origin];
  const m = matrix.map(v => v * 2 ** exposure);
  const table = loadedTables.get(id), encode = encoders[id];
  return (r, g, b) => {
    const x = m[0]*r + m[1]*g + m[2]*b;
    const y = m[3]*r + m[4]*g + m[5]*b;
    const z = m[6]*r + m[7]*g + m[8]*b;
    if (id === 'aces') return acesSDR(x, y, z);
    const rgb = tetra(table, encode(x, table.curve), encode(y, table.curve), encode(z, table.curve));
    // The port treats its display LUT as a pure 2.2 power before Rec.1886.
    return id === 'tcam' ? rgb.map(q => Math.max(0, q) ** (2.2 / 2.4)) : rgb;
  };
}
