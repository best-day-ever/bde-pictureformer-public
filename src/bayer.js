// Simulate top-left-red RGGB on scene-linear RGB with a two-pixel border.
// Reconstruct the interior from the mosaic while preserving measured values.
function studyDemosaic(rgb, width, height, method) {
  if (method !== 'bilinear' && method !== 'mhc') {
    throw new RangeError(`Unknown Bayer reconstruction method: ${method}`);
  }

  const mosaic = new Float32Array(width * height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const index = y * width + x;
      const measuredChannel = (x & 1) + (y & 1);
      mosaic[index] = rgb[3 * index + measuredChannel];
    }
  }

  const output = new Float32Array((width - 4) * (height - 4) * 3);
  const mhc = method === 'mhc';

  // Malvar, He and Cutler, “High-Quality Linear Interpolation for Demosaicing
  // of Bayer-Patterned Color Images” (ICASSP 2004), Figure 2. Divide by eight.
  // https://web.stanford.edu/class/ee367/reading/Demosaicing_ICASSP04.pdf
  const greenAtRedOrBlue = [
     0, 0, -1, 0,  0,
     0, 0,  2, 0,  0,
    -1, 2,  4, 2, -1,
     0, 0,  2, 0,  0,
     0, 0, -1, 0,  0,
  ];
  const chromaAtGreenHorizontal = [
     0,  0, 0.5,  0,  0,
     0, -1,   0, -1,  0,
    -1,  4,   5,  4, -1,
     0, -1,   0, -1,  0,
     0,  0, 0.5,  0,  0,
  ];
  const redAtBlueOrBlueAtRed = [
       0, 0, -1.5, 0,    0,
       0, 2,    0, 2,    0,
    -1.5, 0,    6, 0, -1.5,
       0, 2,    0, 2,    0,
       0, 0, -1.5, 0,    0,
  ];

  function taps(kernel, transpose = false) {
    const result = [];
    for (let row = 0; row < 5; row++) {
      for (let column = 0; column < 5; column++) {
        const weight = kernel[row * 5 + column];
        if (weight === 0) continue;
        const offset = transpose
          ? (column - 2) * width + row - 2
          : (row - 2) * width + column - 2;
        result.push([offset, weight]);
      }
    }
    return result;
  }
  const green = taps(greenAtRedOrBlue);
  const horizontal = taps(chromaAtGreenHorizontal);
  const vertical = taps(chromaAtGreenHorizontal, true);
  const opposite = taps(redAtBlueOrBlueAtRed);

  function filter(index, kernelTaps) {
    let sum = 0;
    for (const [offset, weight] of kernelTaps) sum += mosaic[index + offset] * weight;
    return sum / 8;
  }

  for (let y = 2; y < height - 2; y++) {
    for (let x = 2; x < width - 2; x++) {
      const index = y * width + x;
      const dest = 3 * ((y - 2) * (width - 4) + x - 2);
      const measuredChannel = (x & 1) + (y & 1);
      output[dest + measuredChannel] = mosaic[index];

      if (measuredChannel === 1) {
        // A green site on a red row has red neighbours on the horizontal axis.
        const horizontalChannel = y & 1 ? 2 : 0;
        output[dest + horizontalChannel] = mhc
          ? filter(index, horizontal)
          : (mosaic[index - 1] + mosaic[index + 1]) / 2;
        output[dest + 2 - horizontalChannel] = mhc
          ? filter(index, vertical)
          : (mosaic[index - width] + mosaic[index + width]) / 2;
      } else {
        output[dest + 1] = mhc
          ? filter(index, green)
          : (mosaic[index - 1] + mosaic[index + 1] + mosaic[index - width] + mosaic[index + width]) / 4;
        output[dest + 2 - measuredChannel] = mhc
          ? filter(index, opposite)
          : (mosaic[index - width - 1] + mosaic[index - width + 1]
            + mosaic[index + width - 1] + mosaic[index + width + 1]) / 4;
      }
    }
  }
  return output;
}
