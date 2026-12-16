#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstdio>
#include <random>
#include <vector>
#include "light.cpp" // Reuse the exact R10 transfer tables.

namespace {
constexpr int Width = 1920, Height = 1080, N = Width * Height;
using Buffer = id<MTLBuffer>;
using Pipeline = id<MTLComputePipelineState>;
id<MTLDevice> gpu;
id<MTLCommandQueue> queueGPU;
Pipeline lighting, grade, project, clearTiles, scatterGrid;

Buffer gammaBuf, sdrBuf, pqBuf, radial;
struct Params {
    int shot;
    float flash;
};

Buffer buffer(size_t size, const void *source = nullptr) {
    Buffer b = [gpu newBufferWithLength:size options:MTLResourceStorageModeShared];
    if (source && b)
        memcpy(b.contents, source, size);
    return b;
}

float flashFor(int shot, int frame) {
    switch (shot) {
    case 19:
        return soft((frame - 9.f) / 15.f);
    case 20:
        return expf(-frame * .28f);
    case 13:
        return .52f * expf(-frame * .45f);
    case 18:
        return soft((frame - 25.f) / 6.f);
    case 11:
    case 14:
        return .65f * expf(-frame * .32f);
    default:
        return 0;
    }
}

#include "counters.hpp"
#include "filter.hpp"
#include "tiles.hpp"
#include "effects.hpp"
struct Frame {
    Counters counters;
    Geometry geometry;
    ParticleList particles;
    Buffer titles[4];
    Scratch scratch;
    Buffer image = buffer(3 * N), sdrImage = buffer(3 * N), pqImage = buffer(4 * N);
    Buffer lit = buffer(12 * N), bright = buffer(12 * N);
    Buffer nearBlur = buffer(16 * N / 9), farBlur = buffer(16 * N / 100);
};
} // namespace

extern "C" const char *setup(const char *source, const float *weights) {
    @autoreleasepool {
        gpu = MTLCreateSystemDefaultDevice();
        if (!gpu)
            return nullptr;
        queueGPU = [gpu newCommandQueue];
        MTLCompileOptions *options = [MTLCompileOptions new];
        options.mathMode = MTLMathModeSafe;
        NSError *error = nil;
        auto lib = [gpu newLibraryWithSource:@(source) options:options error:&error];
        if (!lib) {
            NSLog(@"%@", error);
            return nullptr;
        }
        auto pipeline = [&](NSString *name) {
            NSError *err = nil;
            auto desc = [MTLComputePipelineDescriptor new];
            desc.label = name;
            desc.computeFunction = [lib newFunctionWithName:name];
            auto result = [gpu newComputePipelineStateWithDescriptor:desc
                                                             options:MTLPipelineOptionNone
                                                          reflection:nil
                                                               error:&err];
            if (!result)
                NSLog(@"%@", err);
            return result;
        };
        scatterGrid = pipeline(@"scatterGrid");
        clearTiles = pipeline(@"clearTiles");
        if (!scatterGrid || !clearTiles)
            return nullptr;
        project = pipeline(@"project");
        if (!project || !filters.init(pipeline, weights) || !overlay.init(pipeline))
            return nullptr;
        lighting = pipeline(@"lighting");
        grade = pipeline(@"grade");
        gammaBuf = buffer(sizeof(gammaIn), gammaIn);
        sdrBuf = buffer(sizeof(sdr), sdr);
        pqBuf = buffer(sizeof(pq), pq);
        radial = buffer(N * sizeof(float));
        if (!lighting || !grade || grade.threadExecutionWidth != 32 || !queueGPU || !gammaBuf ||
            !sdrBuf || !pqBuf || !radial)
            return nullptr;
        for (int y = 0; y < Height; y++)
            for (int x = 0; x < Width; x++) {
                float dx = ((x + .5f) / Width - .5f) * 1.778f, dy = (y + .5f) / Height - .184f;
                ((float *)radial.contents)[y * Width + x] = expf(-94.f * (dx * dx + dy * dy));
            }
        static char name[256];
        snprintf(name, sizeof(name), "%s", gpu.name.UTF8String);
        return name;
    }
}

extern "C" Frame *allocateFrame(void **dest) {
    Frame *f = new Frame;
    if (!f->image || !f->sdrImage || !f->pqImage || !f->lit || !f->bright || !f->nearBlur ||
        !f->farBlur) {
        delete f;
        return nullptr;
    }
    dest[0] = f->image.contents;
    dest[1] = f->sdrImage.contents;
    dest[2] = f->pqImage.contents;
    return f;
}
extern "C" void freeFrame(Frame *f) { delete f; }
// Each track is created once per selected animation key, before rendering.
// It contains source-space animation data only, independent of the camera,
// projected art, lighting, grade and saved reference frames.
namespace {
struct Cue {
    animation::Track particles;
    int sourceLayer;
    float flash;
    Buffer pose;
    int changed = 0;
};
using Act = void (*)(int, int, uint8_t *);
struct Delta {
    uint32_t index, channels;
};
} // namespace
extern "C" Cue *makeCue(int shot, int offset, int length, int marker, int layer, const uint8_t *ink,
                        Act act) {
    @autoreleasepool {
        if (length <= 1 || offset < 0 || offset >= length || marker >= Rows * Cols || layer < 0 ||
            layer > 1)
            return nullptr;
        auto c = new Cue;
        c->sourceLayer = layer;
        c->flash = flashFor(shot, offset);
        auto &track = c->particles;
        track.prepare(shot, offset, float(double(offset) / (length - 1)), marker);
        if (!track.emitters || track.count > ParticleList::Limit) {
            delete c;
            return nullptr;
        }
        if (ink && act) {
            // Sample the authored C++ cel rig in its native rounding mode.
            // Retain only nonzero source-space signed RGB morph offsets.
            constexpr unsigned pixels = 1672 * 941;
            vector<uint8_t> pose(ink, ink + pixels * 3);
            act(shot, offset, pose.data());
            vector<Delta> deltas;
            deltas.reserve(32768);
            for (unsigned j = 0; j < pixels;) {
                if (j + 16 <= pixels && memcmp(&pose[3 * j], ink + 3 * j, 48) == 0) {
                    j += 16;
                    continue;
                }
                unsigned end = min(j + 16, pixels);
                for (; j < end; j++) {
                    const uint8_t *p = pose.data() + 3 * j, *q = ink + 3 * j;
                    if (p[0] == q[0] && p[1] == q[1] && p[2] == q[2])
                        continue;
                    unsigned b = p[0] - q[0] + 255, g = p[1] - q[1] + 255, r = p[2] - q[2] + 255;
                    deltas.push_back({j, b | (g << 9) | (r << 18)});
                }
            }
            c->changed = deltas.size();
            if (c->changed) {
                c->pose = buffer(sizeof(Delta) * deltas.size(), deltas.data());
                if (!c->pose) {
                    delete c;
                    return nullptr;
                }
            }
        }
        return c;
    }
}
extern "C" void releaseCue(Cue *c) { delete c; }
extern "C" bool process(Frame *f, int shot, int offset, const void **planes, float *report,
                        const Cue *cue, const Title *titles, int count, int layerCount) {
    @autoreleasepool {
        auto &s = f->scratch;
        bool dance = shot == 14 && offset < 120;
        if (!s.ensure(dance))
            return false;
        for (int j = 0; j < (dance ? 4 : 1); j++)
            memcpy(s.rgb[j].contents, planes[j], 6 * (dance ? 960 * 540 : 576 * 324));
        if (dance)
            memcpy(s.rgba.contents, planes[4], 8 * 960 * 540);
        Params args{shot, cue->flash};
        Batch batch(f->counters);
        if (cue->changed) {
            if (layerCount < 2)
                return false;
            for (int i = 1; i < layerCount; i++) {
                batch.add(overlay.morph, cue->changed, {f->geometry.layers[i].art, cue->pose});
            }
        }
        if (!f->geometry.render(batch, layerCount, f->image))
            return false;
        {
            auto &p = f->particles;
            auto &track = cue->particles;
            if (!p.bits || !p.indices || !p.commands || count > 4)
                return false;
            if (track.params.marker >= 0 && cue->sourceLayer >= layerCount)
                return false;
            Buffer grid =
                track.params.marker < 0 ? f->image : f->geometry.layers[cue->sourceLayer].grid;
            batch.add(overlay.clear, ParticleList::Tiles * (ParticleList::Limit / 32), {p.bits});
            batch.add(overlay.emit, track.count, {track.emitters, grid, p.commands, p.bits},
                      &track.params);
            batch.add(overlay.order, ParticleList::Tiles, {p.bits, p.indices}, &track.count);
            batch.add(overlay.particles, N, {f->image, p.commands, p.indices}, &track.params);
            for (int i = 0; i < count; i++) {
                auto &title = f->titles[i];
                if (!title)
                    title = buffer(4 * N);
                if (!title)
                    return false;
                memcpy(title.contents, titles[i].pixels, 4 * N);
                struct {
                    float amount;
                    int mode;
                } params = {titles[i].amount, titles[i].mode};
                if (params.mode < 0 || params.mode > 3)
                    return false;
                batch.add(overlay.caption, N,
                          {f->image, title, overlay.shade[max(0, params.mode - 1)]}, &params);
            }
        }
        batch.passes(s, dance);
        batch.add(lighting, N,
                  {f->image, dance ? s.diffuse : s.blurred, dance ? s.gloss : s.blurred, f->lit,
                   f->bright, gammaBuf, radial, dance ? filters.dance : filters.ordinary},
                  &args);
        batch.bloom(s, f->bright, f->nearBlur, f->farBlur);
        batch.add(grade, N,
                  {f->lit, f->bright, f->nearBlur, f->farBlur, f->sdrImage, f->pqImage, s.totals,
                   sdrBuf, pqBuf, filters.nearMap, filters.farMap},
                  &args);
        batch.measure(s);
        if (!batch.finish())
            return false;
        memcpy(report, s.report.contents, 16);
        return true;
    }
}

extern "C" bool stageLayer(Frame *f, int index, const Vertex *grid, const uint8_t *art,
                           const uint8_t *mask, int width) {
    if (index < 0 || index >= 3 || !grid || !art || !(width == 1672 || (!mask && width == 1671)))
        return false;
    return f->geometry.layers[index].upload(grid, art, mask, width);
}

extern "C" bool profileStart(Frame *f) {
    @autoreleasepool {
        return f->counters.start();
    }
}
extern "C" int profileRead(Frame *f, const char **names, double *times) {
    auto &c = f->counters;
    for (unsigned i = 0; i < c.used; i++) {
        names[i] = c.names[i];
        times[i] = c.ns[i];
    }
    times[c.used] = c.elapsed;
    return c.used;
}

#include "motion.hpp"
