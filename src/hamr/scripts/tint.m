#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

static id<MTLCommandQueue> queue;
static id<MTLComputePipelineState> pipeline;

const char *prepare_tint(const char *source) {
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device || !device.hasUnifiedMemory || ![device supportsFamily:MTLGPUFamilyApple1]) return NULL;
        MTLCompileOptions *options = [MTLCompileOptions new];
        options.fastMathEnabled = NO;
        NSError *error = nil;
        id<MTLLibrary> library = [device newLibraryWithSource:@(source) options:options error:&error];
        id<MTLFunction> kernel = [library newFunctionWithName:@"tint"];
        if (kernel) pipeline = [device newComputePipelineStateWithFunction:kernel error:&error];
        queue = [device newCommandQueue];
        if (!pipeline || !queue) {
            fprintf(stderr, "Metal tint unavailable: %s\n", error.localizedDescription.UTF8String);
            return NULL;
        }
        static char name[256];
        snprintf(name, sizeof(name), "%s", device.name.UTF8String);
        return name;
    }
}

// The caller owns the page-aligned mapping until the synchronous dispatch returns.
int tint_rgba(void *data, size_t length, size_t count, float hue, float saturation, float blend) {
    @autoreleasepool {
        if (!pipeline || !count || count > UINT32_MAX || length < count * 16 ||
            length > queue.device.maxBufferLength) return 0;
        id<MTLBuffer> pixels = [queue.device newBufferWithBytesNoCopy:data length:length
            options:MTLResourceStorageModeShared deallocator:nil];
        id<MTLBuffer> retry = [queue.device newBufferWithLength:sizeof(uint32_t)
            options:MTLResourceStorageModeShared];
        if (!pixels || !retry) return 0;
        *(uint32_t *)retry.contents = 0;
        float params[] = {hue, saturation, blend, 0};
        id<MTLCommandBuffer> command = [queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
        if (!encoder) return 0;
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:pixels offset:0 atIndex:0];
        [encoder setBytes:params length:sizeof(params) atIndex:1];
        [encoder setBuffer:retry offset:0 atIndex:2];
        [encoder dispatchThreads:MTLSizeMake(count, 1, 1)
            threadsPerThreadgroup:MTLSizeMake(pipeline.threadExecutionWidth, 1, 1)];
        [encoder endEncoding];
        [command commit];
        [command waitUntilCompleted];
        return command.status == MTLCommandBufferStatusCompleted && !*(uint32_t *)retry.contents;
    }
}
