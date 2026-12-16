// One Metal context per take. Only the bundled kernels are compiled.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstdio>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <vector>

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

struct Level {
    uint32_t width, height;
    Buffer luma, patches;
};

struct Exposure {
    Settings config;
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue;
    Pipeline shape, prepare, integrate;
    Pipeline reduce, match, consistency, filter;
    std::vector<Level> levels;
    Buffer weighted, fields;
    Buffer rgb, mask, flow, trail, motion, maxima, out, lut;

    Buffer allocate(size_t bytes, bool shared = false) {
        auto flags = shared ? MTLResourceStorageModeShared : MTLResourceStorageModePrivate;
        Buffer b = [device newBufferWithLength:bytes options:flags];
        check(b != nil, "Insufficient Metal buffer memory");
        return b;
    }

    Pipeline pipeline(id<MTLLibrary> library, NSString *entry) {
        NSError *error = nil;
        auto fn = [library newFunctionWithName:entry];
        check(fn != nil, "Missing Metal kernel");
        auto p = [device newComputePipelineStateWithFunction:fn error:&error];
        check(p != nil, "Metal pipeline creation failed", error);
        return p;
    }

    Exposure(Settings s, const char *shader, const float *linear) : config(s) {
        check(device != nil, "No Metal GPU available");
        queue = [device newCommandQueue];
        check(queue != nil, "Metal queue unavailable");
        NSError *error = nil;
        auto options = [MTLCompileOptions new];
        if (@available(macOS 15.0, *)) options.mathMode = MTLMathModeSafe;
        auto library = [device newLibraryWithSource:@(shader) options:options error:&error];
        check(library != nil, "Metal shader compilation failed", error);
        shape = pipeline(library, @"shapeMotion");
        prepare = pipeline(library, @"prepareMotion");
        integrate = pipeline(library, @"integrateShutter");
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

    void initFlow(const char *shader) {
        NSError *error = nil;
        auto flowLib = [device newLibraryWithSource:@(shader) options:nil error:&error];
        check(flowLib != nil, "Metal flow compilation failed", error);
        reduce = pipeline(flowLib, @"reduceLuma");
        match = pipeline(flowLib, @"matchPatches");
        consistency = pipeline(flowLib, @"checkFlow");
        filter = pipeline(flowLib, @"filterFlow");
        uint32_t w = config.flowWidth, h = config.flowHeight;
        weighted = allocate(32*w*h);
        fields = allocate(16*w*h, true);
        for (;;) {
            auto luma = allocate(2*w*h, levels.empty());
            auto patches = allocate(16*((w+3)/4)*((h+3)/4));
            levels.push_back({w, h, luma, patches});
            if (w < 24 || h < 24 || levels.size() >= 6) break;
            w = (w+1)/2;
            h = (h+1)/2;
        }
    }

    double estimate(const void *pair, void *output) {
        check(!levels.empty(), "Flow tracking was not initialized");
        auto cmd = [queue commandBuffer];
        std::memcpy(levels.front().luma.contents, pair, levels.front().luma.length);
        auto pass = [&](Pipeline pipeline, size_t index, size_t other, NSArray<Buffer> *buffers,
                        unsigned stride = 1, unsigned directions = 2) {
            const auto &level = levels[index];
            const auto &parent = levels[other];
            const uint32_t args[6] = {level.width, level.height, parent.width, parent.height,
                                      uint32_t(index == other), 0};
            auto encoder = [cmd computeCommandEncoder];
            check(encoder != nil, "Metal flow encoder unavailable");
            [encoder setComputePipelineState:pipeline];
            [encoder setBytes:args length:sizeof(args) atIndex:0];
            for (NSUInteger i = 0; i < buffers.count; ++i)
                [encoder setBuffer:buffers[i] offset:0 atIndex:i+1];
            auto size = MTLSizeMake((level.width+stride-1)/stride, (level.height+stride-1)/stride,
                                    directions);
            [encoder dispatchThreads:size threadsPerThreadgroup:MTLSizeMake(8,8,1)];
            [encoder endEncoding];
        };
        for (size_t i = 1; i < levels.size(); ++i)
            pass(reduce, i, i-1, @[levels[i-1].luma, levels[i].luma], 1, 1);
        for (size_t i = levels.size(); i-- > 0;) {
            bool first = i+1 == levels.size();
            Buffer prior = first ? fields : levels[i+1].patches;
            pass(match, i, first ? i : i+1, @[levels[i].luma, prior, levels[i].patches], 4);
        }
        pass(consistency, 0, 0, @[levels[0].luma, levels[0].patches, weighted]);
        pass(filter, 0, 0, @[weighted, fields]);
        [cmd commit];
        [cmd waitUntilCompleted];
        check(cmd.status == MTLCommandBufferStatusCompleted, "Metal flow failed", cmd.error);
        std::memcpy(output, fields.contents, fields.length);
        return (cmd.GPUEndTime - cmd.GPUStartTime) * 1000;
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
                                const char *shader, const char *flowShader,
                                const float *linear, char *message) {
    @autoreleasepool {
        try {
            check(w && h && fw && fh && w <= 8192 && h <= 8192 && fw <= 1024 && fh <= 1024
                  && angle >= 0 && angle <= 360, "Invalid shutter parameters");
            auto ctx = std::make_unique<Exposure>(Settings{w,h,fw,fh,angle,0}, shader, linear);
            if (flowShader) ctx->initFlow(flowShader);
            std::snprintf(message, 2048, "%s", ctx->device.name.UTF8String);
            return ctx.release();
        } catch (const std::exception &e) {
            std::snprintf(message, 2048, "%s", e.what());
            return nullptr;
        }
    }
}

extern "C" double shutter_flow(Exposure *ctx, const void *pair, void *output, char *message) {
    @autoreleasepool {
        try {
            return ctx->estimate(pair, output);
        } catch (const std::exception &e) {
            std::snprintf(message, 2048, "%s", e.what());
            return -1;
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
