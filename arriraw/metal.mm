// Private per-process bridge. The viewer and the decoder share a serialized queue.
// Python owns the source and destination arrays. Metal owns reusable scratch buffers.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

static id<MTLDevice> gpu;
static id<MTLCommandQueue> queue;
static NSDictionary<NSString *, id<MTLComputePipelineState>> *kernels;
static id<MTLBuffer> slots[12];

static int fail(char *reason, NSString *message) {
    snprintf(reason, 1024, "%s", message.UTF8String ?: "Metal unavailable");
    return 0;
}

extern "C" int prepare(const char *source, char *reason) {
    @autoreleasepool {
        gpu = MTLCreateSystemDefaultDevice();
        if (![gpu supportsFamily:MTLGPUFamilyApple4])
            return fail(reason, @"An Apple Silicon GPU is required");
        queue = [gpu newCommandQueue];
        if (!queue)
            return fail(reason, @"No Metal command queue");
        NSError *error = nil;
        auto options = [MTLCompileOptions new];
#if __MAC_OS_X_VERSION_MIN_REQUIRED >= 150000
        options.mathMode = MTLMathModeSafe;
#else
        options.fastMathEnabled = NO;
#endif
        auto lib = [gpu newLibraryWithSource:@(source) options:options error:&error];
        if (!lib)
            return fail(reason, error.localizedDescription);
        auto functions = [NSMutableDictionary new];
        for (NSString *name in lib.functionNames) {
            auto kernel = [gpu newComputePipelineStateWithFunction:[lib newFunctionWithName:name]
                                                             error:&error];
            if (!kernel)
                return fail(reason, error.localizedDescription);
            functions[name] = kernel;
        }
        kernels = functions;
        snprintf(reason, 1024, "%s", gpu.name.UTF8String);
        return 1;
    }
}

struct Buffer {
    size_t bytes;
    const void *input;
    void *output;
};
struct Pass {
    const char *name;
    unsigned width, height;
    int radius;
};

extern "C" int run(const Buffer *buffers, const Pass *steps, unsigned count, char *reason) {
    @autoreleasepool {
        id<MTLBuffer> bound[12] = {};
        auto cmd = [queue commandBuffer];
        if (!cmd)
            return fail(reason, @"No Metal command buffer");
        for (int i = 0; i < 12; ++i) {
            const Buffer &b = buffers[i];
            if (!b.bytes)
                continue;
            if (slots[i].length < b.bytes) {
                slots[i] = [gpu newBufferWithLength:b.bytes options:MTLResourceStorageModeShared];
                if (!slots[i])
                    return fail(reason, @"Metal buffer allocation failed");
            }
            bound[i] = slots[i];
            if (b.input)
                memcpy(slots[i].contents, b.input, b.bytes);
        }
        for (unsigned j = 0; j < count; ++j) {
            const Pass &s = steps[j];
            auto kernel = kernels[@(s.name)];
            auto encoder = [cmd computeCommandEncoder];
            if (!kernel || !encoder)
                return fail(reason, @"Missing Metal kernel or encoder");
            [encoder setComputePipelineState:kernel];
            for (int i = 0; i < 12; ++i) {
                if (buffers[i].bytes)
                    [encoder setBuffer:bound[i] offset:0 atIndex:i];
            }
            if (s.radius)
                [encoder setBytes:&s.radius length:sizeof(s.radius) atIndex:11];
            [encoder dispatchThreads:MTLSizeMake(s.width, s.height, 1)
                threadsPerThreadgroup:MTLSizeMake(16, 8, 1)];
            [encoder endEncoding];
        }
        [cmd commit];
        [cmd waitUntilCompleted];
        if (cmd.status != MTLCommandBufferStatusCompleted)
            return fail(reason, cmd.error.localizedDescription);
        for (int i = 0; i < 12; ++i) {
            const Buffer &b = buffers[i];
            if (b.output)
                memcpy(b.output, slots[i].contents, b.bytes);
        }
        return 1;
    }
}

extern "C" void releaseBuffers() {
    for (auto &slot : slots)
        slot = nil;
}

#include <atomic>

// Each HDE differential predictor restarts at a row. The Python reader has
// already checked the frame and plane headers. Reject any malformed row and
// let the reference decoder produce its full diagnostic.
extern "C" int unpackRows(const uint8_t *bytes, size_t size, const size_t *starts, uint32_t width,
                          uint32_t height, int bits, int interleave, uint16_t *output) {
    if (!width || !height || (bits != 12 && bits != 13))
        return 0;
    std::atomic<bool> ok(true);
    auto &valid = ok;
    dispatch_apply(height * 4, DISPATCH_APPLY_AUTO, ^(size_t row) {
      size_t at = starts[row], end = starts[row + 1];
      if (at > end || end > size || end - at < 8) {
          valid = false;
          return;
      }
      at += 8;
      size_t y = interleave ? row / 4 : row % height;
      size_t plane = interleave ? row % 4 : row / height;
      uint16_t *dest = output + (2 * y + plane / 2) * (2 * width) + plane % 2;
      int code = 0;
      for (size_t x = 0; x < width; x += 16) {
          if (at >= end) {
              valid = false;
              return;
          }
          unsigned indicator = bytes[at++];
          if (indicator > 171) {
              valid = false;
              return;
          }
          unsigned large = bits, small = bits;
          if (indicator) {
              unsigned n = indicator - 1;
              large = 0;
              while (n > large)
                  n -= ++large;
              small = n;
          }
          unsigned mask = 0xff00;
          if (large != small) {
              if (end - at < 2) {
                  valid = false;
                  return;
              }
              mask = (unsigned(bytes[at]) << 8) | bytes[at + 1];
              at += 2;
              if (__builtin_popcount(mask) != 8) {
                  valid = false;
                  return;
              }
          }
          if (end - at < large + small) {
              valid = false;
              return;
          }
          unsigned a = 0, b = large * 8;
          for (unsigned j = 0; j < 16 && x + j < width; ++j) {
              bool big = mask & (0x8000 >> j);
              unsigned count = big ? large : small, pos = big ? a : b;
              if (big)
                  a += count;
              else
                  b += count;
              unsigned value = 0;
              if (count) {
                  size_t offset = at + pos / 8;
                  unsigned window = unsigned(bytes[offset]) << 16;
                  if (offset + 1 < end)
                      window |= unsigned(bytes[offset + 1]) << 8;
                  if (offset + 2 < end)
                      window |= bytes[offset + 2];
                  value = (window >> (24 - pos % 8 - count)) & ((1u << count) - 1);
              }
              if (!indicator)
                  code = int(value);
              else
                  code += (int(value) >> 1) ^ -int(value & 1);
              if (code < 0 || code >= (1 << bits)) {
                  valid = false;
                  return;
              }
              dest[(x + j) * 2] = uint16_t(code);
          }
          at += large + small;
      }
      if (at != end)
          valid = false;
    });
    return valid.load();
}
