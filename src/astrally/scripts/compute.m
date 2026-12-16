// Synchronous Metal jobs. The Python owner keeps all mappings alive until completion.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

static id<MTLDevice> gpu;
static char deviceName[256];
static id<MTLCommandQueue> queue;
static id<MTLLibrary> library;
static NSMutableDictionary<NSString *, id<MTLComputePipelineState>> *kernels;

const char *prepare(const char *source) {
    @autoreleasepool {
        gpu = MTLCreateSystemDefaultDevice();
        if (!gpu) return NULL;
        NSError *error = nil;
        library = [gpu newLibraryWithSource:@(source) options:nil error:&error];
        if (!library) {
            NSLog(@"Astrally Metal: %@", error);
            return NULL;
        }
        queue = [gpu newCommandQueue];
        kernels = [NSMutableDictionary new];
        snprintf(deviceName, sizeof(deviceName), "%s", gpu.name.UTF8String);
        return queue ? deviceName : NULL;
    }
}

int compute(const char *name, const void *a, size_t na, const void *b, size_t nb,
            void *output, size_t capacity, const void *parameters, size_t size,
            size_t threads, size_t group) {
    @autoreleasepool {
        NSString *key = @(name);
        id<MTLComputePipelineState> pipeline;
        @synchronized(kernels) {
            pipeline = kernels[key];
            if (!pipeline) {
                id<MTLFunction> fn = [library newFunctionWithName:key];
                if (!fn) return 1;
                pipeline = [gpu newComputePipelineStateWithFunction:fn error:nil];
                if (!pipeline) return 1;
                kernels[key] = pipeline;
            }
        }
        if (na > gpu.maxBufferLength || nb > gpu.maxBufferLength ||
            capacity > gpu.maxBufferLength || group > pipeline.maxTotalThreadsPerThreadgroup)
            return 2;
        id<MTLBuffer> left = [gpu newBufferWithBytes:a length:na options:MTLResourceStorageModeShared];
        id<MTLBuffer> right = [gpu newBufferWithBytes:b length:nb options:MTLResourceStorageModeShared];
        id<MTLBuffer> result = [gpu newBufferWithBytesNoCopy:output length:capacity
            options:MTLResourceStorageModeShared deallocator:nil];
        if (!left || !right || !result) return 3;
        id<MTLCommandBuffer> job = [queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [job computeCommandEncoder];
        if (!encoder) return 4;
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:left offset:0 atIndex:0];
        [encoder setBuffer:right offset:0 atIndex:1];
        [encoder setBuffer:result offset:0 atIndex:2];
        [encoder setBytes:parameters length:size atIndex:3];
        [encoder dispatchThreads:MTLSizeMake(threads, 1, 1)
             threadsPerThreadgroup:MTLSizeMake(group, 1, 1)];
        [encoder endEncoding];
        [job commit];
        [job waitUntilCompleted];
        return job.status == MTLCommandBufferStatusCompleted ? 0 : 5;
    }
}
