#include <cmath>
// Geometry pass for reconstructed surfaces. The compute finish and MPS are shared.
#if __has_include("skin.mm")
#include "skin.mm"
#define USE_SKIN 1
#endif
struct Raster {
#if USE_SKIN
    Skin skin;
#endif
    id<MTLBuffer> vertices;
    id<MTLRenderPipelineState> pipeline;
    id<MTLDepthStencilState> depth;
    Texture z, atlas;

    Raster(Renderer &gpu, id<MTLLibrary> library, int w, int h) {
        auto device = gpu.device;
        auto data = readFile("triangles.bin", 192 << 20);
        require(data.length && data.length % (3*64) == 0, @"invalid triangle packet");
        vertices = [device newBufferWithBytes:data.bytes length:data.length options:MTLResourceStorageModeShared];
#if USE_SKIN
        skin.prepare(gpu,library,data.length);
#endif
        // Always bind a valid texture, including vertex-only previews.
        NSData *rgba=nil;
        int side=1;
        if ([[NSFileManager defaultManager] fileExistsAtPath:@"albedo.bin"]) {
            rgba=readFile("albedo.bin", 16 << 20);
            side=int(std::sqrt(rgba.length/4));
            require(side>=16 && 4*side*side==rgba.length,@"invalid albedo atlas");
        }
        auto image=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm_sRGB
                                                                      width:side height:side mipmapped:NO];
        image.usage=MTLTextureUsageShaderRead;
        atlas=[device newTextureWithDescriptor:image];
        require(atlas!=nil,@"atlas allocation failed");
        if (rgba) [atlas replaceRegion:MTLRegionMake2D(0,0,side,side) mipmapLevel:0
                            withBytes:rgba.bytes bytesPerRow:4*side];
        auto desc = [MTLRenderPipelineDescriptor new];
        desc.vertexFunction = [library newFunctionWithName:@"projectMesh"];
        desc.fragmentFunction = [library newFunctionWithName:@"shadeMesh"];
        desc.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA16Float;
        desc.colorAttachments[1].pixelFormat = MTLPixelFormatRGBA16Float;
        desc.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
        NSError *error = nil;
        pipeline = [device newRenderPipelineStateWithDescriptor:desc error:&error];
        require(pipeline, @"mesh pipeline failed",error);
        auto test = [MTLDepthStencilDescriptor new];
        test.depthCompareFunction = MTLCompareFunctionLess;
        test.depthWriteEnabled = YES;
        depth = [device newDepthStencilStateWithDescriptor:test];
        auto tex = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float
                                                                      width:w height:h mipmapped:NO];
        tex.storageMode = MTLStorageModePrivate;
        tex.usage = MTLTextureUsageRenderTarget;
        z = [device newTextureWithDescriptor:tex];
        require(z && depth && vertices, @"mesh resource allocation failed");
    }

    void draw(Command cmd, const Row &row, Texture hdr, Texture bright) {
        auto geometry = vertices;
#if USE_SKIN
        skin.encode(cmd,row,vertices);
        geometry = skin.deformed;
#endif
        auto pass = [MTLRenderPassDescriptor renderPassDescriptor];
        for (int i=0; i<2; ++i) {
            auto target = pass.colorAttachments[i];
            target.texture = i ? bright : hdr;
            target.loadAction = MTLLoadActionClear;
            target.storeAction = MTLStoreActionStore;
            target.clearColor = MTLClearColorMake(0,0,0,0);
        }
        pass.depthAttachment.texture = z;
        pass.depthAttachment.loadAction = MTLLoadActionClear;
        pass.depthAttachment.storeAction = MTLStoreActionDontCare;
        pass.depthAttachment.clearDepth = 1;
        auto enc = [cmd renderCommandEncoderWithDescriptor:pass];
        require(enc, @"mesh encoder unavailable");
        [enc setRenderPipelineState:pipeline];
        [enc setDepthStencilState:depth];
        [enc setVertexBuffer:geometry offset:0 atIndex:0];
        [enc setFragmentTexture:atlas atIndex:0];
        [enc setFragmentBytes:row.data() length:sizeof(row) atIndex:0];
        [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:vertices.length/64];
        [enc endEncoding];
    }
};
