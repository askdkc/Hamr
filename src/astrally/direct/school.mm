// Sweep the compiled instance buffer in parallel, without expanding frames or meshes.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstring>

extern "C" int sweep_school(const char *shader, const float *rows, unsigned count,
                            const float *settings, float *result) {
    @autoreleasepool {
        auto device = MTLCreateSystemDefaultDevice();
        auto queue = [device newCommandQueue];
        if (!queue) return 1;
        NSError *error = nil;
        auto code = [NSString stringWithUTF8String:shader];
        auto library = [device newLibraryWithSource:code options:nil error:&error];
        auto function = [library newFunctionWithName:@"sweep_school"];
        if (!function) return 2;
        auto pipeline = [device newComputePipelineStateWithFunction:function error:&error];
        if (!pipeline) return 3;
        const size_t bytes = size_t(count) * sizeof(float) * 8;
        auto input = [device newBufferWithBytes:rows length:bytes options:MTLResourceStorageModeShared];
        auto output = [device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
        auto command = [queue commandBuffer];
        auto encoder = [command computeCommandEncoder];
        if (!encoder || !input || !output) return 4;
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:input offset:0 atIndex:0];
        [encoder setBytes:settings length:sizeof(float) * 8 atIndex:1];
        [encoder setBuffer:output offset:0 atIndex:2];
        [encoder dispatchThreads:MTLSizeMake(count, 1, 1)
           threadsPerThreadgroup:MTLSizeMake(pipeline.threadExecutionWidth, 1, 1)];
        [encoder endEncoding];
        [command commit];
        [command waitUntilCompleted];
        if (command.status != MTLCommandBufferStatusCompleted) return 5;
        std::memcpy(result, output.contents, bytes);
        return 0;
    }
}
