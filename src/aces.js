/*
Copyright Contributors to the OpenColorIO Project.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

* Redistributions of source code must retain the above copyright
  notice, this list of conditions and the following disclaimer.
* Redistributions in binary form must reproduce the above copyright
  notice, this list of conditions and the following disclaimer in the
  documentation and/or other materials provided with the distribution.
* Neither the name of the copyright holder nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
*/

// Linear Rec.709 to ACES 2.0 SDR 100 nits through the Rec.1886 Rec.709 display.
// Adapted from the OpenColorIO 2.5.2 GLSL processor. Define acesTables from
// aces-tables.json before calling acesSDR. Tables are sampled as in the shader.

const ACES_PEAK_J = 100;
const ACES_J_EXPONENT = 1.13705599;
const ACES_INVERSE_J_EXPONENT = 0.879464149;
const ACES_CAM_EXPONENT = 0.419999987;
const ACES_CAM_SCALE = 27.1299992;
const ACES_DEGREES = 180 / Math.PI;
const ACES_RADIANS = 0.0174532924;

function acesMix(low, high, weight) {
  return low + (high - low) * weight;
}

function acesToneScale(j) {
  const a = 0.0323680267 * Math.pow(j * 0.00999999978, ACES_INVERSE_J_EXPONENT);
  const y = Math.pow(ACES_CAM_SCALE * a / (1 - a), 2.380952380952381);
  const f = 1.04710376 * Math.pow(y / (y + 0.730092137093834), 1.14999998);
  const yScaled = f * f / (f + 0.0399999991);
  const adapted = Math.pow(0.793700572103262 * yScaled, 0.42);
  return ACES_PEAK_J * Math.pow(adapted / (ACES_CAM_SCALE + adapted) * 30.8946857, ACES_J_EXPONENT);
}

function acesToe(x, limit, k1Input, k2Input) {
  if (x > limit) return x;

  const k2 = Math.max(k2Input, 0.001);
  const k1 = Math.sqrt(k1Input * k1Input + k2 * k2);
  const k3 = (limit + k1) / (limit + k2);
  const term = k3 * x - k1;
  return (term + Math.sqrt(term * term + 4 * k2 * k3 * x)) * 0.5;
}

function acesCompressChroma(j, m, scaledJ, cosHue, sinHue, reachM) {
  const normalJ = scaledJ / ACES_PEAK_J;
  const inverseJ = Math.max(0, 1 - normalJ);
  const cos2 = 2 * cosHue * cosHue - 1;
  const sin2 = 2 * cosHue * sinHue;
  const cos3 = cosHue * (4 * cosHue * cosHue - 3);
  const sin3 = sinHue * (3 - 4 * sinHue * sinHue);
  const normalM = 77.133051547393805 +
    11.341321604032515 * cosHue + 16.469863649185896 * cos2 + 7.8842182208776475 * cos3 +
    14.665187919584513 * sinHue - 6.3725780354404442 * sin2 + 9.1941277054452897 * sin3;
  const limit = Math.pow(normalJ, ACES_INVERSE_J_EXPONENT) * reachM / normalM;
  const scaledM = m * Math.pow(scaledJ / j, ACES_INVERSE_J_EXPONENT) / normalM;
  const adjustedM = limit - acesToe(limit - scaledM, limit - 0.001, inverseJ * 1.29999995,
    Math.sqrt(normalJ * normalJ + 0.00499999989));
  return acesToe(adjustedM, limit, normalJ * 2.4000001, inverseJ) * normalM;
}

function acesIntersectJ(j, m, focusJ, slopeGain) {
  const scaledM = m / slopeGain;
  const a = scaledM / focusJ;
  if (j < focusJ) {
    const b = 1 - scaledM;
    return (2 * j) / (b + Math.sqrt(b * b + 4 * a * j));
  }

  const b = -(1 + scaledM + ACES_PEAK_J * a);
  const c = ACES_PEAK_J * scaledM + j;
  return (-2 * c) / (b - Math.sqrt(b * b - 4 * a * c));
}

function acesGamutBoundary(cuspJ, cuspM, upperGamma, sourceIntersection, cuspIntersection, slope) {
  const lowerM = cuspIntersection * Math.pow(sourceIntersection / cuspIntersection, 0.877192974) /
    (cuspJ / cuspM - slope);
  const upperM = cuspM * (ACES_PEAK_J - cuspIntersection) *
    Math.pow((ACES_PEAK_J - sourceIntersection) / (ACES_PEAK_J - cuspIntersection), upperGamma) /
    (slope * cuspM + ACES_PEAK_J - cuspJ);

  // Smooth the join between the upper and lower boundaries near the cusp.
  const smoothing = 0.119999997 * cuspM;
  const weight = Math.max(smoothing - Math.abs(lowerM - upperM), 0) / smoothing;
  return Math.min(lowerM, upperM) - weight * weight * weight * smoothing / 6;
}

function acesRemapM(m, gamutM, reachM) {
  const proportion = Math.max(gamutM / reachM, 0.75);
  const threshold = proportion * gamutM;
  if (proportion >= 1 || m <= threshold) return m;

  const gamutOffset = gamutM - threshold;
  const reachOffset = reachM - threshold;
  const scale = reachOffset / (reachOffset / gamutOffset - 1);
  const distance = (m - threshold) / scale;
  return threshold + scale * distance / (1 + distance);
}

function acesAdapt(component) {
  const magnitude = Math.pow(Math.abs(component), ACES_CAM_EXPONENT);
  return Math.sign(component) * magnitude / (ACES_CAM_SCALE + magnitude);
}

function acesUnadapt(component) {
  const magnitude = Math.min(Math.abs(component), 0.99000001);
  return Math.sign(component) * Math.pow(ACES_CAM_SCALE * magnitude / (1 - magnitude), 2.38095236);
}

function acesClamp(value, max) {
  return Math.min(max, Math.max(0, value));
}

function acesSDR(r, g, b) {
  // Convert to AP1, apply the OCIO input range, then convert to AP0.
  const ap1r = acesClamp(0.61309740240118837 * r + 0.33952314618410556 * g + 0.047379451414707348 * b, 1024);
  const ap1g = acesClamp(0.070193722469581638 * r + 0.91635387905734145 * g + 0.013452398473073933 * b, 1024);
  const ap1b = acesClamp(0.020615592882227002 * r + 0.10956977293813569 * g + 0.86981463417963978 * b, 1024);
  const ap0r = 0.69545224135745176 * ap1r + 0.14067869647029416 * ap1g + 0.16386906217225403 * ap1b;
  const ap0g = 0.044794563372037646 * ap1r + 0.85967111845642163 * ap1g + 0.095534318171540358 * ap1b;
  const ap0b = -0.0055258825581135443 * ap1r + 0.0040252103059786586 * ap1g + 1.0015006722521349 * ap1b;

  // Convert from AP0 to the ACES JMh color appearance space.
  const adaptedL = acesAdapt(0.445181042 * ap0r + 0.34964928 * ap0g - 0.00112973328 * ap0b);
  const adaptedM = acesAdapt(0.123734146 * ap0r + 0.613643706 * ap0g + 0.0563228093 * ap0b);
  const adaptedS = acesAdapt(0.0117007261 * ap0r + 0.0280607939 * ap0g + 0.753939092 * ap0b);
  const achromatic = 20.2588081 * adaptedL + 10.1294041 * adaptedM + 0.506470203 * adaptedS;
  if (achromatic <= 0) return [0, 0, 0];

  const originalJ = ACES_PEAK_J * Math.pow(achromatic, ACES_J_EXPONENT);
  const opponentA = 15480 * adaptedL - 16887.2734 * adaptedM + 1407.27271 * adaptedS;
  const opponentB = 1720 * (adaptedL + adaptedM - 2 * adaptedS);
  const originalM = Math.sqrt(opponentA * opponentA + opponentB * opponentB);
  let hue = opponentA === 0 ? 0 : Math.atan2(opponentB, opponentA) * ACES_DEGREES;
  if (hue < 0) hue += 360;
  const cosHue = Math.cos(hue * ACES_RADIANS);
  const sinHue = Math.sin(hue * ACES_RADIANS);

  let j = acesToneScale(originalJ);
  let m = 0;
  if (originalM > 0 && j > 0) {
    const { reach, cusp, hues } = acesTables;
    const integerHue = Math.floor(hue);
    const reachM = acesMix(reach[integerHue + 1], reach[integerHue + 2], hue - integerHue);
    m = acesCompressChroma(originalJ, originalM, j, cosHue, sinHue, reachM);

    if (m > 0 && j <= ACES_PEAK_J) {
      // The texture stores cusp samples at nonuniform hue angles.
      let low = integerHue + 1;
      let high = Math.min(low + 2, hues.length - 2);
      let index = low;
      while (low + 1 < high) {
        if (hue > hues[index]) low = index;
        else high = index;
        index = (low + high) >> 1;
      }
      const weight = (hue - hues[high - 1]) / (hues[high] - hues[high - 1]);
      const lower = 3 * (high - 1);
      const upper = 3 * high;
      const cuspJ = acesMix(cusp[lower], cusp[upper], weight);
      const cuspM = acesMix(cusp[lower + 1], cusp[upper + 1], weight);
      const upperGamma = acesMix(cusp[lower + 2], cusp[upper + 2], weight);

      const focusJ = acesMix(cuspJ, 34.096539, Math.min(1, 1.3 - cuspJ / ACES_PEAK_J));
      const focusThreshold = acesMix(cuspJ, ACES_PEAK_J, 0.3);
      let focusGain = 1;
      if (j > focusThreshold) {
        const gain = Math.log10((ACES_PEAK_J - focusThreshold) / Math.max(0.0001, ACES_PEAK_J - j));
        focusGain += gain * gain;
      }
      const slopeGain = 135 * focusGain;
      const sourceIntersection = acesIntersectJ(j, m, focusJ, slopeGain);
      const cuspIntersection = acesIntersectJ(cuspJ, cuspM, focusJ, slopeGain);
      const slope = (sourceIntersection < focusJ ? sourceIntersection : ACES_PEAK_J - sourceIntersection) *
        (sourceIntersection - focusJ) / (focusJ * slopeGain);
      const gamutM = acesGamutBoundary(cuspJ, cuspM, upperGamma, sourceIntersection, cuspIntersection, slope);

      if (gamutM > 0) {
        const reachBoundaryM = ACES_PEAK_J * Math.pow(sourceIntersection / ACES_PEAK_J, ACES_INVERSE_J_EXPONENT) /
          (ACES_PEAK_J / reachM - slope);
        m = acesRemapM(m, gamutM, reachBoundaryM);
        j = sourceIntersection + m * slope;
      } else {
        m = 0;
      }
    } else {
      m = 0;
    }
  }

  // Convert JMh to display RGB and encode it with the Rec.1886 gamma.
  const a = 0.0323680304 * Math.pow(j * 0.00999999978, ACES_INVERSE_J_EXPONENT);
  const hueA = m * cosHue;
  const hueB = m * sinHue;
  const l = acesUnadapt(a + 2.07657631e-05 * hueA + 1.3260621e-05 * hueB);
  const middle = acesUnadapt(a - 4.10250432e-05 * hueA - 1.20174373e-05 * hueB);
  const s = acesUnadapt(a - 1.01296409e-05 * hueA - 0.000290076074 * hueB);
  return [
    Math.pow(acesClamp(7.45048428 * l - 6.13018274 * middle - 0.0603808463 * s, 1), 1 / 2.4),
    Math.pow(acesClamp(-1.47506738 * l + 3.11835718 * middle - 0.383369029 * s, 1), 1 / 2.4),
    Math.pow(acesClamp(0.0106288651 * l - 0.3185727 * middle + 1.56786489 * s, 1), 1 / 2.4),
  ];
}
