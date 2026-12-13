// Editable per-project pass graph. Compile with scene.cpp as a second translation unit.
#define ASTRALLY_SANDBOX
#include "host.mm"

#if __has_include("raster.mm")
#include "raster.mm"
#define USE_RASTER 1
#endif

void animate(float *, int, int, int, int, bool);

struct Slot {
    Texture plate, output;
    Command pending;
    int frame;
};

static void run(int w, int h, int fps, int start, int count, float sigma, bool plates) {
    Renderer gpu;
    NSString *source = [[NSString alloc] initWithData:readFile("scene.metal", 4 << 20)
                                            encoding:NSUTF8StringEncoding];
    require(source.length, @"empty or invalid shader");
    NSError *error = nil;
    auto library = [gpu.device newLibraryWithSource:source options:nil error:&error];
    require(library, @"MSL compilation failed", error);
#if USE_RASTER
    Raster raster(gpu.device,library,w,h);
    gpu.report[@"triangles"] = @(raster.vertices.length/192);
#else
    auto trace = gpu.compile(library, @"traceScene");
#endif
    auto finish = gpu.compile(library, @"finishScene");
    // Private intermediates stay on the same ordered queue across frames.
    auto hdr = gpu.texture(w,h,MTLPixelFormatRGBA16Float,false);
    auto bright = gpu.texture(w,h,MTLPixelFormatRGBA16Float,false);
    auto blurred = gpu.texture(w,h,MTLPixelFormatRGBA16Float,false);
    auto blur = [[MPSImageGaussianBlur alloc] initWithDevice:gpu.device sigma:sigma];
    require(blur, @"MPS blur unavailable");
    blur.edgeMode = MPSImageEdgeModeClamp;

    const int depth = std::min(count, 3);
    Slot slots[3]{};
    double elapsed = 0;
    std::vector<uint8_t> bytes(size_t(w)*h*4);
    auto region = MTLRegionMake2D(0,0,w,h);
    for (int i = 0; i < count + depth; ++i) @autoreleasepool {
        auto &slot = slots[i % depth];
        if (slot.pending) {
            [slot.pending waitUntilCompleted];
            require(slot.pending.status == MTLCommandBufferStatusCompleted,
                    @"Metal command failed", slot.pending.error);
            elapsed += 1000 * (slot.pending.GPUEndTime - slot.pending.GPUStartTime);
            [slot.output getBytes:bytes.data() bytesPerRow:w*4 fromRegion:region mipmapLevel:0];
            auto name = std::to_string(slot.frame) + ".rgba";
            auto data = [NSData dataWithBytesNoCopy:bytes.data() length:bytes.size() freeWhenDone:NO];
            require([data writeToFile:@(name.c_str()) options:NSDataWritingWithoutOverwriting error:&error],
                    @"frame write failed", error);
        }
        if (i >= count) continue;
        if (i < depth) {
            slot.plate = gpu.texture(w,h,MTLPixelFormatRGBA8Unorm,true);
            slot.output = gpu.texture(w,h,MTLPixelFormatRGBA8Unorm,true);
        }
        slot.frame = start + i;
        if (plates) {
            auto data = readFile(std::to_string(slot.frame) + ".input", bytes.size());
            require(data.length == bytes.size(), @"bad plate size");
            [slot.plate replaceRegion:region mipmapLevel:0 withBytes:data.bytes bytesPerRow:w*4];
        }
        Row row{};
        animate(row.data(),slot.frame,fps,w,h,plates);
        auto cmd = [gpu.queue commandBuffer];
        require(cmd, @"Metal command unavailable");
#if USE_RASTER
        raster.draw(cmd,row,hdr,bright);
#else
        gpu.dispatch(cmd,trace,row,hdr,bright,slot.plate);
#endif
        [blur encodeToCommandBuffer:cmd sourceTexture:bright destinationTexture:blurred];
        gpu.dispatch(cmd,finish,row,hdr,blurred,slot.output);
        [cmd commit];
        slot.pending = cmd;
    }
    gpu.report[@"frames"] = @(count);
    gpu.report[@"gpu_ms"] = @(elapsed);
    gpu.report[@"in_flight"] = @(depth);
    auto json = [NSJSONSerialization dataWithJSONObject:gpu.report options:0 error:&error];
    require(json, @"report serialization failed", error);
    std::fwrite(json.bytes,1,json.length,stdout);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        try {
            require(argc == 8, @"expected width height fps start count sigma plates");
            run(std::stoi(argv[1]),std::stoi(argv[2]),std::stoi(argv[3]),std::stoi(argv[4]),
                std::stoi(argv[5]),std::stof(argv[6]),std::stoi(argv[7]));
            return 0;
        } catch (const std::exception &e) {
            std::fprintf(stderr,"%s\n",e.what());
            return 1;
        }
    }
}
