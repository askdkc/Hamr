#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cmath>
#include <cstdio>

// The event stream uses two float4s per tangent-space sample, GPU results one.
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 5) return 2;
        id<MTLDevice> gpu = MTLCreateSystemDefaultDevice();
        if (!gpu) { fprintf(stderr, "Metal device unavailable\n"); return 3; }
        NSError *err = nil;
        NSString *src = [NSString stringWithContentsOfFile:@(argv[1])
                                                  encoding:NSUTF8StringEncoding error:&err];
        NSData *weights = [NSData dataWithContentsOfFile:@(argv[2])];
        NSData *events = [NSData dataWithContentsOfFile:@(argv[3])];
        NSUInteger count = events.length / 32;
        if (!src || weights.length != 835*sizeof(float) || !count ||
            count > 4194304 || events.length != count*32) {
            fprintf(stderr, "Invalid neural reflection packet\n"); return 4;
        }
        auto lib = [gpu newLibraryWithSource:src options:nil error:&err];
        auto fn = [lib newFunctionWithName:@"silk_scatter"];
        auto pipe = fn ? [gpu newComputePipelineStateWithFunction:fn error:&err] : nil;
        if (!pipe) { NSLog(@"Metal kernel build failed %@",err); return 5; }
        auto storage = MTLResourceStorageModeShared;
        auto net = [gpu newBufferWithBytes:weights.bytes length:weights.length options:storage];
        auto rays = [gpu newBufferWithBytes:events.bytes length:events.length options:storage];
        auto output = [gpu newBufferWithLength:count*16 options:storage];
        auto queue = [gpu newCommandQueue];
        auto cmd = [queue commandBuffer];
        auto encoder = [cmd computeCommandEncoder];
        if (!net || !rays || !output || !encoder) return 6;
        [encoder setComputePipelineState:pipe];
        [encoder setBuffer:net offset:0 atIndex:0];
        [encoder setBuffer:rays offset:0 atIndex:1];
        [encoder setBuffer:output offset:0 atIndex:2];
        [encoder dispatchThreads:MTLSizeMake(count,1,1)
           threadsPerThreadgroup:MTLSizeMake(pipe.threadExecutionWidth,1,1)];
        [encoder endEncoding];
        [cmd commit];
        [cmd waitUntilCompleted];
        if (cmd.status != MTLCommandBufferStatusCompleted) { NSLog(@"%@",cmd.error); return 7; }
        NSData *result = [NSData dataWithBytes:output.contents length:count*16];
        if (![result writeToFile:@(argv[4]) options:NSDataWritingAtomic error:&err]) return 8;
        double ms = (cmd.GPUEndTime-cmd.GPUStartTime)*1000.0;
        NSDictionary *proof = @{@"device": gpu.name, @"events": @(count),
            @"gpu_ms": (std::isfinite(ms) && ms>0 ? @(ms) : NSNull.null)};
        auto json = [NSJSONSerialization dataWithJSONObject:proof options:0 error:&err];
        if (!json) return 9;
        fwrite(json.bytes,1,json.length,stdout);
        return 0;
    }
}
