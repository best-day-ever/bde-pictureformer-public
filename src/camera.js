// The immutable input is a little-endian uint16 mosaic, with black and
// white levels in the same raster order as the four letters of the CFA.
function cameraTile(data, width, x, y) {
  const offset = (2 * y * width + 2 * x) * 2;
  const lower = offset + 2 * width;
  return [data.getUint16(offset, true), data.getUint16(offset + 2, true),
          data.getUint16(lower, true), data.getUint16(lower + 2, true)];
}

// One signed preview pixel per 2×2 tile. Average only the two green sites.
// Keep a common scale and unity gains. No demosaicer, matrix or clipping.
function cameraRGB(data, w, h, {cfa, black, scale}) {
  if (data.byteLength !== w*h*8 || !(scale > 0) || !['RGGB','GBRG'].includes(cfa)) {
    throw new Error('Invalid Bayer data');
  }
  const r = cfa.indexOf('R'), b = cfa.indexOf('B');
  const g1 = cfa.indexOf('G'), g2 = cfa.lastIndexOf('G');
  const out = new Float32Array(w*h*3);
  for (let y=0, i=0; y<h; y++) {
    for (let x=0; x<w; x++) {
      const tile = cameraTile(data, 2*w, x, y);
      out[i++] = (tile[r] - black[r]) / scale;
      out[i++] = (tile[g1] - black[g1] + tile[g2] - black[g2]) / (2*scale);
      out[i++] = (tile[b] - black[b]) / scale;
    }
  }
  return out;
}
