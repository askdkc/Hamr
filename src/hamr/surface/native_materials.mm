// Thin ObjC++ owner: compile a project-local shader and read an actual GPU buffer.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>

struct Params { uint32_t tile, cols, count, mapFlags; float warp, span, pad0, pad1; };
static_assert(sizeof(Params)==32);

static void expect(bool condition, NSString* error, NSError* detail=nil) {
    if (!condition) throw std::runtime_error(
        (detail ? [NSString stringWithFormat:@"%@: %@",error,detail.localizedDescription] : error).UTF8String);
}

int main(int argc, char** argv) {
    @autoreleasepool {
        try {
            expect(argc==4 || argc==5, @"usage: native_materials shader packet output-rgba [maps]");
            id<MTLDevice> gpu=MTLCreateSystemDefaultDevice();
            expect(gpu!=nil, @"native Metal device unavailable");
            NSError* err=nil;
            NSString* source=[NSString stringWithContentsOfFile:@(argv[1])
                                                       encoding:NSUTF8StringEncoding error:&err];
            expect(source!=nil, @"cannot read local swatch shader", err);
            NSData* input=[NSData dataWithContentsOfFile:@(argv[2]) options:0 error:&err];
            expect(input.length>=40, @"cannot read swatch packet", err);
            const char* bytes=static_cast<const char*>(input.bytes);
            expect(std::memcmp(bytes,"ASTSW001",8)==0, @"invalid swatch packet");
            Params p;
            memcpy(&p, bytes+8, sizeof(p));
            expect(p.tile>=96 && p.tile<=480 && p.cols>=1 && p.cols<=8 &&
                   p.count>=1 && p.count<=32 && p.cols<=p.count &&
                   p.span>1.0f && p.span<=100.0f && std::isfinite(p.warp) &&
                   input.length==40+size_t(p.count)*64, @"invalid native swatch dimensions");
            uint32_t w=p.tile*p.cols,h=p.tile*((p.count+p.cols-1)/p.cols);
            expect(size_t(w)*h<=5000000, @"swatch pixel budget exceeded");
            auto lib=[gpu newLibraryWithSource:source options:nil error:&err];
            expect(lib!=nil, @"Metal swatch shader did not compile", err);
            auto function=[lib newFunctionWithName:@"astrally_surface_swatches"];
            expect(function!=nil, @"Metal swatch shader entry point not found");
            auto pipe=[gpu newComputePipelineStateWithFunction:function error:&err];
            expect(pipe!=nil, @"cannot create Metal swatch pipeline", err);
            auto params=[gpu newBufferWithBytes:&p length:sizeof(p) options:MTLResourceStorageModeShared];
            auto materials=[gpu newBufferWithBytes:bytes+40 length:p.count*64 options:MTLResourceStorageModeShared];
            auto out=[gpu newBufferWithLength:size_t(w)*h*4 options:MTLResourceStorageModeShared];
            auto queue=[gpu newCommandQueue];
            auto cmd=[queue commandBuffer];
            expect(params && materials && out && cmd, @"Metal swatch resource allocation failed");
            expect((p.mapFlags&~15)==0 && ((p.mapFlags&7)!=0)==(argc==5),
                   @"native map flags do not match the texture packet");
            NSData* maps = argc==5 ? [NSData dataWithContentsOfFile:@(argv[4]) options:0 error:&err] : nil;
            const auto mapBytes=static_cast<const uint8_t*>(maps.bytes);
            const uint8_t fallback[3][4] = {{255,255,255,255},{255,255,255,255},{128,128,255,255}};
            if (argc==5) expect(maps.length>=8 && std::memcmp(mapBytes,"ASTMAP01",8)==0,
                               @"invalid native texture packet",err);
            size_t cursor=8;
            id<MTLTexture> textures[3];
            auto blit=[cmd blitCommandEncoder];
            expect(blit!=nil,@"Metal mipmap encoder was unavailable");
            for (unsigned i=0; i<3; ++i) {
                uint32_t width=1,height=1;
                const uint8_t* rgba=fallback[i];
                bool active=p.mapFlags & (1U<<i);
                if (active) {
                    expect(cursor+8<=maps.length,@"truncated texture dimensions");
                    memcpy(&width,mapBytes+cursor,4);
                    memcpy(&height,mapBytes+cursor+4,4);
                    cursor+=8;
                    expect(width && height && width<=4096 && height<=4096 &&
                           size_t(width)*height<=4000000 &&
                           cursor+size_t(width)*height*4<=maps.length,@"invalid texture dimensions");
                    rgba=mapBytes+cursor;
                    cursor+=size_t(width)*height*4;
                }
                auto format=i==0 ? MTLPixelFormatRGBA8Unorm_sRGB : MTLPixelFormatRGBA8Unorm;
                auto desc=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format
                          width:width height:height mipmapped:(width>1||height>1)];
                desc.storageMode=MTLStorageModeShared;
                desc.usage=MTLTextureUsageShaderRead;
                textures[i]=[gpu newTextureWithDescriptor:desc];
                expect(textures[i]!=nil,@"Metal swatch texture allocation failed");
                [textures[i] replaceRegion:MTLRegionMake2D(0,0,width,height)
                   mipmapLevel:0 withBytes:rgba bytesPerRow:size_t(width)*4];
                if (desc.mipmapLevelCount>1) [blit generateMipmapsForTexture:textures[i]];
            }
            [blit endEncoding];
            if (argc==5) expect(cursor==maps.length,@"unexpected bytes after texture payload");
            auto enc=[cmd computeCommandEncoder];
            expect(enc!=nil,@"Metal swatch compute encoder was unavailable");
            [enc setComputePipelineState:pipe];
            [enc setBuffer:params offset:0 atIndex:0];
            [enc setBuffer:materials offset:0 atIndex:1];
            [enc setBuffer:out offset:0 atIndex:2];
            for (unsigned i=0; i<3; ++i) [enc setTexture:textures[i] atIndex:i];
            [enc dispatchThreads:MTLSizeMake(w,h,1) threadsPerThreadgroup:MTLSizeMake(16,8,1)];
            [enc endEncoding];
            [cmd commit];
            [cmd waitUntilCompleted];
            expect(cmd.status==MTLCommandBufferStatusCompleted, @"Metal swatch dispatch failed", cmd.error);
            NSData* pixels=[NSData dataWithBytes:out.contents length:size_t(w)*h*4];
            expect([pixels writeToFile:@(argv[3]) options:NSDataWritingAtomic error:&err],
                   @"cannot save swatch GPU readback",err);
            double ms=(cmd.GPUEndTime-cmd.GPUStartTime)*1000.0;
            NSDictionary* proof=@{@"backend":@"native-metal-compute", @"device":gpu.name,
                @"width":@(w),@"height":@(h),@"threads":@(size_t(w)*h),@"command_status":@"completed", @"map_flags":@(p.mapFlags),
                @"gpu_ms":(std::isfinite(ms) && ms>0 ? @(ms) : NSNull.null)};
            auto json=[NSJSONSerialization dataWithJSONObject:proof options:0 error:&err];
            expect(json!=nil, @"cannot emit GPU evidence",err);
            fwrite(json.bytes, 1, json.length, stdout);
            return 0;
        } catch (const std::exception& e) {
            fprintf(stderr, "%s\n", e.what());
            return 1;
        }
    }
}
