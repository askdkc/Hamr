#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstdint>
#include <cstring>
#include <cstdio>

@interface AstrallyContactGPU : NSObject
@property id<MTLDevice> device;
@property id<MTLCommandQueue> commands;
@property id<MTLComputePipelineState> pipeline;
@end
@implementation AstrallyContactGPU
@end

static void issue(char *reason, size_t size, NSString *text) {
    if (size) snprintf(reason,size,"%s",text.UTF8String ?: "unknown Metal error");
}

extern "C" void *hc_open(const char *shader, char *device, size_t devsz,
                         char *error, size_t errsz) {
    @autoreleasepool {
        NSError *e=nil;
        id<MTLDevice> d=MTLCreateSystemDefaultDevice();
        if (!d) { issue(error,errsz,@"Metal device unavailable"); return nullptr; }
        NSString *path=[NSString stringWithUTF8String:shader];
        NSString *source=[NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:&e];
        if (!source) { issue(error,errsz,e.localizedDescription); return nullptr; }
        MTLCompileOptions *options=[MTLCompileOptions new];
        options.mathMode=MTLMathModeSafe;
        id<MTLLibrary> lib=[d newLibraryWithSource:source options:options error:&e];
        if (!lib) { issue(error,errsz,e.localizedDescription); return nullptr; }
        id<MTLFunction> f=[lib newFunctionWithName:@"project_contacts"];
        if (!f) { issue(error,errsz,@"contact shader function not found"); return nullptr; }
        AstrallyContactGPU *o=[AstrallyContactGPU new];
        o.device=d;
        o.pipeline=[d newComputePipelineStateWithFunction:f error:&e];
        o.commands=[d newCommandQueue];
        if (!o.pipeline || !o.commands) { issue(error,errsz,e.localizedDescription); return nullptr; }
        issue(device,devsz,d.name);
        return (__bridge_retained void *)o;
    }
}

extern "C" void hc_close(void *raw) {
    if(raw) CFRelease(raw);
}

extern "C" int hc_project(void *raw, const float *h, unsigned nh, const float *c, unsigned nc,
                          const float *hw, const float *cw, const float *contacts, unsigned n,
                          float *dst, char *error, size_t errsz) {
    @autoreleasepool {
        if (!raw || n==0 || n>4096 || nh>2048 || nc>512) return 1;
        AstrallyContactGPU *o=(__bridge AstrallyContactGPU *)raw;
        id<MTLDevice> d=o.device;
        MTLResourceOptions so=MTLResourceStorageModeShared;
        id<MTLBuffer> bufs[]={
            [d newBufferWithBytes:h length:nh*3*sizeof(float) options:so],
            [d newBufferWithBytes:c length:nc*3*sizeof(float) options:so],
            [d newBufferWithBytes:hw length:nh*sizeof(float) options:so],
            [d newBufferWithBytes:cw length:nc*sizeof(float) options:so],
            [d newBufferWithBytes:contacts length:n*14*sizeof(float) options:so],
            [d newBufferWithLength:n*3*sizeof(float) options:so]};
        for(auto b: bufs) {
            if(!b) { issue(error,errsz,@"cannot allocate Metal contact buffers"); return 1; }
        }
        id<MTLCommandBuffer> b=[o.commands commandBuffer];
        id<MTLComputeCommandEncoder> e=[b computeCommandEncoder];
        if(!b || !e) { issue(error,errsz,@"cannot create Metal encoder"); return 1; }
        [e setComputePipelineState:o.pipeline];
        for(uint32_t i=0;i<6;++i) [e setBuffer:bufs[i] offset:0 atIndex:i];
        [e setBytes:&n length:sizeof(n) atIndex:6];
        NSUInteger group=MIN((NSUInteger)n,o.pipeline.threadExecutionWidth);
        [e dispatchThreads:MTLSizeMake(n,1,1) threadsPerThreadgroup:MTLSizeMake(group,1,1)];
        [e endEncoding];
        [b commit];
        [b waitUntilCompleted];
        if(b.status!=MTLCommandBufferStatusCompleted) {
            issue(error,errsz,b.error.localizedDescription);
            return 1;
        }
        std::memcpy(dst,bufs[5].contents,n*3*sizeof(float));
        return 0;
    }
}

// The Metal projector collects a complete batch before applying impulses.
// Both endpoints of every triangle and anchor are immutable during this scan.
#include <algorithm>
#include <cmath>

namespace {
struct Bounds {
    double lo[3], hi[3], first[3], last[3];

    bool cells(double cell) {
        double count = 1;
        for (int k = 0; k < 3; ++k) {
            first[k] = std::floor(lo[k] / cell);
            last[k] = std::floor(hi[k] / cell);
            count *= last[k] - first[k] + 1;
        }
        return std::isfinite(count) && count >= 1 && count <= 4096;
    }
};
}

// Count the original closed grid intersections for receipts. Only reject
// narrow-phase tests when even the swept, padded boxes are disjoint.
extern "C" int hc_scan(const double *points, const double *prev, const double *radius,
                       unsigned n, const double *faces, const double *oldFaces,
                       unsigned m, double cell, int *counts, int *pairs) {
    if (!n || n > 1024 || !m || m > 900 || !(cell > 0)) return -1;
    Bounds boxes[900];
    for (unsigned j = 0; j < m; ++j) {
        auto &box = boxes[j];
        for (int k = 0; k < 3; ++k) {
            auto a = faces + 9*j + k, b = oldFaces + 9*j + k;
            box.lo[k] = std::min({a[0], a[3], a[6], b[0], b[3], b[6]});
            box.hi[k] = std::max({a[0], a[3], a[6], b[0], b[3], b[6]});
        }
        if (!box.cells(cell)) return -1;
    }
    int size = 0;
    for (unsigned i = 0; i < n; ++i) {
        Bounds anchor;
        for (int k = 0; k < 3; ++k) {
            double a = points[3*i+k], b = prev[3*i+k];
            anchor.lo[k] = std::min(a,b) - radius[i];
            anchor.hi[k] = std::max(a,b) + radius[i];
        }
        if (!anchor.cells(cell)) return -1;
        int count = 0;
        for (unsigned j = 0; j < m; ++j) {
            auto &box = boxes[j];
            bool shared = true, possible = true;
            for (int k = 0; k < 3; ++k) {
                shared &= anchor.first[k] <= box.last[k] && box.first[k] <= anchor.last[k];
                // The swept crossing test has a 10 nm floor. Include an
                // additional margin for interpolation at the domain limits.
                possible &= anchor.lo[k] <= box.hi[k] + 2e-8 && box.lo[k] <= anchor.hi[k] + 2e-8;
            }
            count += shared;
            if (shared && possible) {
                pairs[2*size] = i;
                pairs[2*size+1] = j;
                ++size;
            }
        }
        counts[i] = count;
    }
    return size;
}
