struct Filter {
    int width, height, radius;
    float cap;
    float taps[49];
};
struct LinearMap {
    int first, second;
    float weight;
    int vectorEnd;
};
Buffer linearMap(int w, int h, int channels) {
    vector<LinearMap> table(Width + Height);
    int end = Width;
    for (int x = 0; x < Width; x++) {
        float u = (x + .5) * (double(w) / Width) - .5;
        if (u >= w - 1)
            end = min(x, end);
        u = clamp(u, 0.f, float(w - 1));
        table[x] = {int(u), min(int(u) + 1, w - 1), u - int(u), 0};
    }
    for (int x = 0; x < Width; x++)
        table[x].vectorEnd = channels == 3 ? (end * 3 / 4) * 4 : Width * 3;
    for (int y = 0; y < Height; y++) {
        float v = (y + .5) * (double(h) / Height) - .5;
        int j = floor(v);
        table[Width + y] = {max(0, j) * w, min(j + 1, h - 1) * w, v - j, 0};
    }
    return buffer(sizeof(LinearMap) * table.size(), table.data());
}

struct Filters {
    Filter kernels[8];
    Buffer ordinary, dance, nearMap, farMap;
    Pipeline unpack, horizontal, vertical, combine, shrink3, shrink10, merge, exposure;
    template <class Compile> bool init(Compile pipeline, const float *weights) {
        ordinary = linearMap(576, 324, 4);
        dance = linearMap(960, 540, 4);
        nearMap = linearMap(640, 360, 3);
        farMap = linearMap(192, 108, 3);
        kernels[0] = {576, 324, 24, 1.25f};
        kernels[1] = {960, 540, 11, 2.8f};
        kernels[2] = {960, 540, 15, 3.f};
        kernels[3] = {960, 540, 6, 5.f};
        kernels[4] = {960, 540, 5, 6.f};
        kernels[5] = {960, 540, 2, 0};
        kernels[6] = {640, 360, 9, 0};
        kernels[7] = {192, 108, 12, 0};
        for (auto &f : kernels) {
            memcpy(f.taps, weights, sizeof(f.taps));
            weights += 49;
        }
        unpack = pipeline(@"unpackLight");
        horizontal = pipeline(@"horizontal");
        vertical = pipeline(@"vertical");
        combine = pipeline(@"combineLight");
        shrink3 = pipeline(@"shrink3");
        shrink10 = pipeline(@"shrink10");

        merge = pipeline(@"mergeRows");
        exposure = pipeline(@"exposure");
        return ordinary && dance && nearMap && farMap && unpack && horizontal && vertical &&
               combine && shrink3 && shrink10 && merge && exposure;
    }
} filters;

struct Scratch {
    static constexpr int Max = 960 * 540;
    Buffer rgb[4], rgba, temp, input, blurred, diffuse, gloss, totals, merged, report;
    bool ensure(bool dance) {
        if (!report) {
            rgb[0] = buffer(Max * 6);
            temp = buffer(Max * 16);
            input = buffer(Max * 16);
            blurred = buffer(Max * 16);
            totals = buffer(N / 32 * 24);
            merged = buffer(270 * 24);
            report = buffer(16);
        }
        if (dance && !rgba) {
            for (int i = 1; i < 4; i++)
                rgb[i] = buffer(Max * 6);
            rgba = buffer(Max * 8);
            diffuse = buffer(Max * 16);
            gloss = buffer(Max * 16);
        }
        return rgb[0] && temp && input && blurred && totals && merged && report &&
               (!dance || (rgb[1] && rgb[2] && rgb[3] && rgba && diffuse && gloss));
    }
};

struct Batch {
    id<MTLCommandBuffer> cmd = [queueGPU commandBuffer];
    id<MTLComputeCommandEncoder> enc;
    Counters &trace;
    explicit Batch(Counters &c) : trace(c) {
        trace.used = 0;
        if (!trace.samples)
            enc = [cmd computeCommandEncoder];
    }
    template <typename T = int>
    void add(Pipeline kernel, int count, initializer_list<Buffer> inputs, const T *args = nullptr) {
        if (trace.samples)
            enc = trace.begin(cmd, kernel);
        [enc setComputePipelineState:kernel];
        int index = 0;
        for (auto b : inputs)
            [enc setBuffer:b offset:0 atIndex:index++];
        if (args)
            [enc setBytes:args length:sizeof(T) atIndex:index];
        [enc dispatchThreads:MTLSizeMake(count, 1, 1)
            threadsPerThreadgroup:MTLSizeMake(min(256, count), 1, 1)];
        if (trace.samples)
            [enc endEncoding];
    }
    bool finish() {
        if (!trace.samples)
            [enc endEncoding];
        [cmd commit];
        [cmd waitUntilCompleted];
        if (cmd.status != MTLCommandBufferStatusCompleted) {
            NSLog(@"Metal batch failed: %@", cmd.error);
            return false;
        }
        return !trace.samples || trace.read(cmd);
    }
    void blur(Scratch &s, const Filter &f, Buffer dest) {
        add(filters.horizontal, f.width * f.height / 4, {s.input, s.temp}, &f);
        add(filters.vertical, f.width * f.height / 2, {s.temp, dest}, &f);
    }
    void passes(Scratch &s, bool dance) {
        for (int j = 0; j < (dance ? 5 : 1); j++) {
            auto &f = filters.kernels[dance ? j + 1 : 0];
            int pixels = f.width * f.height;
            // The last pass filters the original alpha still in s.input.
            if (j < 4)
                add(filters.unpack, pixels, {s.rgb[j], dance ? s.rgba : s.rgb[0], s.input}, &f);
            blur(s, f, s.blurred);
            if (dance)
                add(filters.combine, pixels, {s.blurred, (j == 2 || j == 3) ? s.gloss : s.diffuse},
                    &j);
        }
    }
    void bloom(Scratch &s, Buffer bright, Buffer nearBlur, Buffer farBlur) {
        for (int j = 0; j < 2; j++) {
            int size = j ? 10 : 3;
            add(j ? filters.shrink10 : filters.shrink3, N / (size * size), {bright, s.input});
            blur(s, filters.kernels[6 + j], j ? farBlur : nearBlur);
        }
    }
    void measure(Scratch &s) {
        add(filters.merge, 270, {s.totals, s.merged});
        add(filters.exposure, 1, {s.merged, s.report});
    }
};
