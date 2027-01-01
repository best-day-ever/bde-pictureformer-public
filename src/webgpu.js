async function createPictureGPU() {
  const adapter = await navigator.gpu?.requestAdapter();
  if (!adapter) throw new Error('WebGPU adapter unavailable');
  const device = await adapter.requestDevice();

  // This device is private to the renderer. Scope errors so failed allocations,
  // validation and submissions reach the caller's CPU fallback.
  async function checked(work) {
    for (const filter of ['validation', 'out-of-memory', 'internal']) {
      device.pushErrorScope(filter);
    }
    try {
      return await work();
    } finally {
      const errors = await Promise.all([
        device.popErrorScope(), device.popErrorScope(), device.popErrorScope()
      ]);
      const error = errors.find(Boolean);
      if (error) throw new Error(error.message || 'WebGPU operation failed');
    }
  }

  const { limits } = device;
  const groupSize = Math.min(256, limits.maxComputeInvocationsPerWorkgroup, limits.maxComputeWorkgroupSizeX);
  const bytes = Math.min(128 * 1024 ** 2, limits.maxStorageBufferBindingSize, limits.maxBufferSize);
  const maxPixels = Math.min(Math.floor(bytes / 12), groupSize * limits.maxComputeWorkgroupsPerDimension);
  let pipeline, uniforms;
  try {
    if (maxPixels < 1) throw new Error('WebGPU storage unavailable');
    await checked(async () => {
      const module = device.createShaderModule({ code: `/*WGSL*/` });
      pipeline = await device.createComputePipelineAsync({
        layout: 'auto',
        compute: { module, entryPoint: 'render', constants: { workgroup_size: groupSize } }
      });
      uniforms = device.createBuffer({ size: 32, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    });
  } catch (error) {
    device.destroy();
    throw error;
  }

  let buffers, cachedSource, failure;
  let busy = false;
  let destroyed = false;

  device.lost.then(info => {
    cachedSource = undefined;
    failure = new Error(info.message || 'WebGPU device lost');
  });
  device.addEventListener('uncapturederror', event => {
    failure = new Error(event.error.message || 'WebGPU operation failed');
  });

  function checkDevice() {
    if (destroyed) throw new Error('Pictureformer GPU renderer has been destroyed');
    if (failure) throw failure;
  }

  function releaseBuffers() {
    buffers?.input.destroy();
    buffers?.output.destroy();
    buffers?.staging.destroy();
    buffers = undefined;
    cachedSource = undefined;
  }

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    releaseBuffers();
    uniforms.destroy();
    device.destroy();
  }

  function ensureBuffers(capacity) {
    if (buffers?.capacity === capacity) return;
    releaseBuffers();
    const input = device.createBuffer({
      size: capacity * 12,
      usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST
    });
    // The first word is an error flag. The remaining words hold packed RGBA.
    const outputBytes = 4 + capacity * 4;
    const output = device.createBuffer({
      size: outputBytes,
      usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC | GPUBufferUsage.COPY_DST
    });
    const staging = device.createBuffer({
      size: outputBytes,
      usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ
    });
    buffers = { input, output, staging, capacity };
    buffers.group = device.createBindGroup({
      layout: pipeline.getBindGroupLayout(0),
      entries: [input, output, uniforms].map((buffer, binding) => ({ binding, resource: { buffer } }))
    });
  }

  async function render(rgb, width, height, params, stillCurrent = () => true) {
    checkDevice();
    if (!stillCurrent()) return null;
    if (busy) throw new Error('Pictureformer GPU renders must be serialized');
    const pixels = width * height;
    if (!(rgb instanceof Float32Array) || !Number.isSafeInteger(width) || !Number.isSafeInteger(height)
        || width < 1 || height < 1 || rgb.length !== pixels * 3) {
      throw new RangeError('Expected interleaved Float32 RGB at the given image size');
    }
    const { exposure, look, mix, flight, input, basis, inspect } = params;
    if (![exposure, look, mix, flight].every(Number.isFinite)
        || Math.abs(exposure) > 6 || look < 0.7 || look > 1.5
        || mix < 0 || mix > 0.5 || Math.abs(flight) > 1
        || ![input, basis, inspect].every(Number.isInteger)
        || input < 0 || input > 6 || basis < 0 || basis > 4 || inspect < 0 || inspect > 2) {
      throw new RangeError('Invalid Pictureformer controls');
    }

    busy = true;
    try {
      const frame = new ImageData(width, height);
      const capacity = Math.min(pixels, maxPixels);
      await checked(() => ensureBuffers(capacity));
      checkDevice();
      const { input: source, output, staging, group } = buffers;
      const data = new Float32Array([input, basis, exposure, look, mix, flight, inspect, 0]);
      const count = new Uint32Array(data.buffer, 28, 1);
      // The caller supplies immutable source snapshots. Cache only a complete
      // frame so larger scenes can reuse the same bounded buffers for each chunk.
      const reuseSource = pixels === capacity && cachedSource?.deref() === rgb;
      if (!reuseSource) cachedSource = undefined;
      for (let first = 0; first < pixels; first += capacity) {
        if (!stillCurrent()) return null;
        count[0] = Math.min(capacity, pixels - first);
        const outputBytes = 4 + count[0] * 4;
        try {
          await checked(() => {
            if (!reuseSource) device.queue.writeBuffer(source, 0, rgb, first * 3, count[0] * 3);
            device.queue.writeBuffer(uniforms, 0, data);
            const encoder = device.createCommandEncoder();
            encoder.clearBuffer(output, 0, 4);
            const pass = encoder.beginComputePass();
            pass.setPipeline(pipeline);
            pass.setBindGroup(0, group);
            pass.dispatchWorkgroups(Math.ceil(count[0] / groupSize));
            pass.end();
            encoder.copyBufferToBuffer(output, 0, staging, 0, outputBytes);
            device.queue.submit([encoder.finish()]);
            return staging.mapAsync(GPUMapMode.READ, 0, outputBytes);
          });
          checkDevice();
          if (!stillCurrent()) return null;
          const mapped = staging.getMappedRange(0, outputBytes);
          if (new Uint32Array(mapped, 0, 1)[0]) throw new RangeError('Source exceeds the WebGPU sample range');
          frame.data.set(new Uint8Array(mapped, 4), first * 4);
        } finally {
          if (staging.mapState === 'mapped') staging.unmap();
        }
      }
      if (pixels === capacity) cachedSource = new WeakRef(rgb);
      return frame;
    } catch (error) {
      releaseBuffers();
      throw error;
    } finally {
      busy = false;
    }
  }

  return { render, destroy };
}
