// Only the diagnostic run splits a command buffer at dispatch boundaries.
struct Counters {
    static constexpr unsigned Limit = 64;
    id<MTLCounterSampleBuffer> samples;
    unsigned used = 0;
    const char *names[Limit];
    double ns[Limit], elapsed;
    bool start() {
        if (![gpu supportsCounterSampling:MTLCounterSamplingPointAtStageBoundary])
            return false;
        auto descriptor = [MTLCounterSampleBufferDescriptor new];
        for (id<MTLCounterSet> set in gpu.counterSets)
            if ([set.name isEqualToString:MTLCommonCounterSetTimestamp])
                descriptor.counterSet = set;
        if (!descriptor.counterSet)
            return false;
        descriptor.storageMode = MTLStorageModeShared;
        descriptor.sampleCount = Limit * 2;
        NSError *error = nil;
        samples = [gpu newCounterSampleBufferWithDescriptor:descriptor error:&error];
        if (!samples)
            NSLog(@"GPU counters unavailable: %@", error);
        return samples != nil;
    }
    id<MTLComputeCommandEncoder> begin(id<MTLCommandBuffer> cmd, Pipeline pipeline) {
        if (used >= Limit)
            return nil;
        auto pass = [MTLComputePassDescriptor computePassDescriptor];
        auto stage = pass.sampleBufferAttachments[0];
        stage.sampleBuffer = samples;
        stage.startOfEncoderSampleIndex = used * 2;
        stage.endOfEncoderSampleIndex = used * 2 + 1;
        names[used++] = pipeline.label.UTF8String;
        return [cmd computeCommandEncoderWithDescriptor:pass];
    }
    bool read(id<MTLCommandBuffer> cmd) {
        if (!used || used >= Limit)
            return false;
        auto data = [samples resolveCounterRange:NSMakeRange(0, used * 2)];
        if (data.length != used * 2 * sizeof(MTLCounterResultTimestamp))
            return false;
        auto raw = (const MTLCounterResultTimestamp *)data.bytes;
        elapsed = (cmd.GPUEndTime - cmd.GPUStartTime) * 1e9;
        for (unsigned j = 0; j < used; j++) {
            auto a = raw[2 * j].timestamp, b = raw[2 * j + 1].timestamp;
            if (a == MTLCounterErrorValue || b == MTLCounterErrorValue || a >= b)
                return false;
            ns[j] = double(b - a);
        }
        return true;
    }
};
