const clamp = (x, min = 0, max = 1) => Math.max(min, Math.min(max, x));
const smooth = (a, b, x) => {
  const t = clamp((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};
const gaussian = x => Math.exp(-x * x);
const palette = {
  red: [1, .011, .004], blue: [.003, .022, 1], green: [.007, 1, .12],
  violet: [.34, .018, 1], white: [1, 1, 1], pure: [1, 0, 0]
};

function grain(x, y) {
  let bits = Math.imul(x + 371, 1597334677) ^ Math.imul(y + 83, 3812015801);
  bits = Math.imul(bits ^ (bits >>> 16), 2246822519);
  return (bits >>> 0) / 4294967296 - .5;
}

function sphere(x, y, color, noise) {
  const u = (x - 316) / 153;
  const v = (190 - y) / 153;
  const r2 = u * u + v * v;
  const edge = 1 - smooth(.986, 1.01, r2);
  const z = Math.sqrt(Math.max(0, 1 - r2));
  const key = Math.max(0, -.54 * u + .56 * v + .626 * z);
  const bounce = Math.max(0, .60 * u - .61 * v + .51 * z);
  const fleck = .97 + noise * .10 + .019 * Math.sin(x * 1.06 + y * .21) * Math.sin(y * .89);
  const pigment = (.016 + 1.46 * key ** 1.5 + .18 * bounce ** 4) * fleck;
  const panelX = (u + .32 + .28 * (v - .32) + .21 * (v - .32) ** 2) / .285;
  const panelY = (v - .37 - .25 * (u + .31)) / .265;
  const softbox = 5.2 * (1 - smooth(.57, 1.08, panelX ** 2 + panelY ** 2)) * (1 - .51 * smooth(-.95, .65, panelX));
  const reflection = softbox + 1.6 * gaussian((u + .43) / .155) * gaussian((v - .39) / .19);
  const rim = .52 * Math.max(0, .85 * u + .32 * v) ** 3 * (1 - z) ** 1.7;
  const floor = smooth(251, 379, y);
  const shadow = 1 - .78 * gaussian((x - 332) / 137) * gaussian((y - 344) / 21);
  const studio = (.005 + .022 * gaussian((x - 191) / 234) * gaussian((y - 186) / 160) + floor * .023) * shadow;
  const block = smooth(481, 483, x) * (1 - smooth(556, 558, x)) * smooth(235 + .12 * (x - 480), 237 + .12 * (x - 480), y) * (1 - smooth(319, 322, y));
  const blockSide = smooth(481, 484, x) * (1 - smooth(501, 503, x));
  const background = studio * (1 - .90 * block) + block * (.0025 + .007 * blockSide);
  const veilCenter = 267 - .18 * (x - 320) + 10 * Math.sin((x - 82) / 86);
  const veil = .049 * gaussian((y - veilCenter) / 37) * gaussian((x - 397) / 226) * (.79 + .17 * Math.sin(x * .044 + y * .036) + .06 * noise);
  return [
    background * .79 * (1 - edge) + edge * (color[0] * pigment + reflection + rim * .43) + veil * .63,
    background * .95 * (1 - edge) + edge * (color[1] * pigment + reflection * .97 + rim * .66) + veil * .83,
    background * 1.24 * (1 - edge) + edge * (color[2] * pigment + reflection * 1.03 + rim) + veil * 1.24
  ];
}

function displayByte(value) {
  const q = clamp(value);
  const srgb = q <= .09047385 ? 12.92 * q ** 2.4 : 1.055 * q - .055;
  return Math.round(255 * clamp(srgb));
}
