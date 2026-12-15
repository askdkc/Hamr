#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstring>

extern "C" int reproject(const char *shader, unsigned w, unsigned h, unsigned triangles,
                         void *hits, void *vertices, void *ids, void *prior, void *depth,
                         void *flow, void *invalid) {
    @autoreleasepool {
        static id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        static id<MTLCommandQueue> queue = [device newCommandQueue];
        if (!queue) return 1;
        static id<MTLComputePipelineState> pipeline;
        @synchronized(queue) {
            if (!pipeline) {
                NSError *err = nil;
                auto source = [NSString stringWithUTF8String:shader];
                auto lib = [device newLibraryWithSource:source options:nil error:&err];
                if (!lib) return 2;
                pipeline = [device newComputePipelineStateWithFunction:
                            [lib newFunctionWithName:@"reproject"] error:&err];
                if (!pipeline) return 3;
            }
        }
        size_t n = size_t(w)*h;
        size_t bytes[] = {16*n,48ul*triangles,4*n,4*n,4*n,8*n,n};
        void *data[] = {hits,vertices,ids,prior,depth,flow,invalid};
        id<MTLBuffer> buffers[7];
        auto cb = [queue commandBuffer];
        auto enc = [cb computeCommandEncoder];
        if (!enc) return 4;
        [enc setComputePipelineState:pipeline];
        for (int i=0; i<7; ++i) {
            buffers[i] = [device newBufferWithLength:bytes[i] options:MTLResourceStorageModeShared];
            if (!buffers[i]) return 5;
            if (i<5) memcpy(buffers[i].contents,data[i],bytes[i]);
            [enc setBuffer:buffers[i] offset:0 atIndex:i];
        }
        unsigned dims[]={w,h};
        [enc setBytes:dims length:sizeof(dims) atIndex:7];
        [enc dispatchThreads:MTLSizeMake(w,h,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [enc endEncoding];
        [cb commit];
        [cb waitUntilCompleted];
        if (cb.status!=MTLCommandBufferStatusCompleted) return 6;
        for (int i=5; i<7; ++i) memcpy(data[i],buffers[i].contents,bytes[i]);
        return 0;
    }
}
