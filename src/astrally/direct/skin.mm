const std::vector<float>& skinPalette();

struct Skin {
    id<MTLBuffer> weights, deformed;
    Pipeline pipeline;
    id<MTLBuffer> poses[3]{};
    int slot = 0;
    void prepare(Renderer &gpu, id<MTLLibrary> library, NSUInteger bytes) {
        pipeline = gpu.compile(library, @"skinMesh");
        auto data = readFile("weights.bin",bytes/2);
        require(data.length == bytes/2, @"incorrect weight count");
        weights = [gpu.device newBufferWithBytes:data.bytes length:data.length options:MTLResourceStorageModeShared];
        deformed = [gpu.device newBufferWithLength:bytes options:MTLResourceStorageModePrivate];
        require(weights && deformed, @"GPU skin allocation failed");
        for (auto &pose : poses) {
            pose = [gpu.device newBufferWithLength:skinPalette().size()*sizeof(float)
                                           options:MTLResourceStorageModeShared];
            require(pose, @"joint palette allocation failed");
        }
        gpu.report[@"skinning"] = @"ozz+metal";
        gpu.report[@"joints"] = @(skinPalette().size()/16);
    }

    void encode(Command cmd, const Row &row, id<MTLBuffer> rest) {
        auto &palette = skinPalette();
        // passes.mm drains each command before reusing its slot.
        auto pose = poses[slot];
        slot = (slot+1)%3;
        std::copy(palette.begin(),palette.end(),static_cast<float *>(pose.contents));
        auto enc = [cmd computeCommandEncoder];
        require(enc && pose, @"skin dispatch unavailable");
        [enc setComputePipelineState:pipeline];
        [enc setBuffer:rest offset:0 atIndex:0];
        [enc setBuffer:weights offset:0 atIndex:1];
        [enc setBuffer:pose offset:0 atIndex:2];
        [enc setBuffer:deformed offset:0 atIndex:3];
        [enc setBytes:row.data() length:sizeof(row) atIndex:4];
        [enc dispatchThreads:MTLSizeMake(rest.length/64,1,1)
            threadsPerThreadgroup:MTLSizeMake(pipeline.threadExecutionWidth,1,1)];
        [enc endEncoding];
    }
};
