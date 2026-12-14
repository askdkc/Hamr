// One Metal context per take. Only the bundled kernels are compiled.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstdio>
#include <cstring>
#include <memory>
#include <stdexcept>

namespace {
using Buffer = id<MTLBuffer>;
using Pipeline = id<MTLComputePipelineState>;
struct Settings {
    uint32_t width, height, flowWidth, flowHeight;
    float shutter;
    uint32_t masked;
};
static_assert(sizeof(Settings) == 24);

void check(bool ok, const char *message, NSError *error = nil) {
    if (!ok) throw std::runtime_error(error ? error.localizedDescription.UTF8String : message);
}

struct Exposure {
    Settings config;
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue;
    Pipeline shape, prepare, integrate;
    Buffer rgb, mask, flow, trail, motion, maxima, out, lut;

    Exposure(Settings s, const char *shader, const float *linear) : config(s) {
        check(device != nil, "No Metal GPU available");
        queue = [device newCommandQueue];
        check(queue != nil, "Metal queue unavailable");
        NSError *error = nil;
        auto options = [MTLCompileOptions new];
        if (@available(macOS 15.0, *)) options.mathMode = MTLMathModeSafe;
        auto library = [device newLibraryWithSource:@(shader) options:options error:&error];
        check(library != nil, "Metal shader compilation failed", error);
        auto pipeline = [&](NSString *entry) {
            auto fn = [library newFunctionWithName:entry];
            check(fn != nil, "Missing Metal kernel");
            auto p = [device newComputePipelineStateWithFunction:fn error:&error];
            check(p != nil, "Metal pipeline creation failed", error);
            return p;
        };
        shape = pipeline(@"shapeMotion");
        prepare = pipeline(@"prepareMotion");
        integrate = pipeline(@"integrateShutter");
        auto allocate = [&](size_t bytes, bool shared) {
            auto flags = shared ? MTLResourceStorageModeShared : MTLResourceStorageModePrivate;
            Buffer b = [device newBufferWithLength:bytes options:flags];
            check(b != nil, "Insufficient Metal buffer memory");
            return b;
        };
        size_t pixels = size_t(s.width) * s.height;
        size_t vectors = size_t(s.flowWidth) * s.flowHeight;
        rgb = allocate(3 * pixels, true);
        out = allocate(3 * pixels, true);
        mask = allocate(pixels, true);
        flow = allocate(8 * vectors, true);
        trail = allocate(8 * vectors, false);
        motion = allocate(8 * pixels, false);
        maxima = allocate(4 * ((s.width + 255) / 256) * ((s.height + 255) / 256), false);
        lut = allocate(256 * sizeof(float), true);
        std::memcpy(lut.contents, linear, lut.length);
    }

    double run(const void *source, const void *velocity, const void *protection, void *result) {
        std::memcpy(rgb.contents, source, rgb.length);
        std::memcpy(flow.contents, velocity, flow.length);
        config.masked = protection != nullptr;
        if (protection) std::memcpy(mask.contents, protection, mask.length);
        auto cmd = [queue commandBuffer];
        auto clear = [cmd blitCommandEncoder];
        check(clear != nil, "Metal blit creation failed");
        [clear fillBuffer:maxima range:NSMakeRange(0, maxima.length) value:0];
        [clear endEncoding];
        auto pass = [&](Pipeline pipeline, NSUInteger w, NSUInteger h, NSArray<Buffer> *buffers) {
            auto encoder = [cmd computeCommandEncoder];
            check(encoder != nil, "Metal compute encoder unavailable");
            [encoder setComputePipelineState:pipeline];
            [encoder setBytes:&config length:sizeof(config) atIndex:0];
            for (NSUInteger i = 0; i < buffers.count; i++)
                [encoder setBuffer:buffers[i] offset:0 atIndex:i+1];
            [encoder dispatchThreads:MTLSizeMake(w, h, 1)
               threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
            [encoder endEncoding];
        };
        pass(shape, config.flowWidth, config.flowHeight, @[flow, trail]);
        pass(prepare, config.width, config.height, @[trail, mask, motion, maxima]);
        pass(integrate, config.width, config.height, @[rgb, mask, motion, maxima, out, lut]);
        [cmd commit];
        [cmd waitUntilCompleted];
        check(cmd.status == MTLCommandBufferStatusCompleted, "Metal command failed", cmd.error);
        std::memcpy(result, out.contents, out.length);
        return (cmd.GPUEndTime - cmd.GPUStartTime) * 1000;
    }
};
}

extern "C" void *shutter_create(unsigned w, unsigned h, unsigned fw, unsigned fh, float angle,
                                const char *shader, const float *linear, char *message) {
    @autoreleasepool {
        try {
            check(w && h && fw && fh && w <= 8192 && h <= 8192 && fw <= 1024 && fh <= 1024
                  && angle >= 0 && angle <= 360, "Invalid shutter parameters");
            auto ctx = std::make_unique<Exposure>(Settings{w,h,fw,fh,angle,0}, shader, linear);
            std::snprintf(message, 2048, "%s", ctx->device.name.UTF8String);
            return ctx.release();
        } catch (const std::exception &e) {
            std::snprintf(message, 2048, "%s", e.what());
            return nullptr;
        }
    }
}

extern "C" double shutter_run(Exposure *ctx, const void *rgb, const void *velocity,
                              const void *mask, void *out, char *message) {
    @autoreleasepool {
        try {
            return ctx->run(rgb, velocity, mask, out);
        } catch (const std::exception &e) {
            std::snprintf(message, 2048, "%s", e.what());
            return -1;
        }
    }
}

extern "C" void shutter_destroy(Exposure *ctx) {
    @autoreleasepool { delete ctx; }
}
