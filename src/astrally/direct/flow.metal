#include <metal_stdlib>
using namespace metal;

// Paired luminance pyramid and bidirectional patch flow.
inline uint indexOf(uint2 p, uint width) { return p.y * width + p.x; }
struct FlowLevel {
    uint2 size;
    uint2 parent;
    uint coarse;
};

inline uint clipped(int2 p, uint2 size) {
    return indexOf(uint2(clamp(p, 0, int2(size) - 1)), size.x);
}

inline void reduceLumaAt(FlowLevel level,
                       device const uchar2 *src,
                       device uchar2 *dst,
                       uint2 p) {
    // Low-pass before decimation. All levels keep the same pixel-centre origin.
    constexpr int weights[5] = {1, 4, 6, 4, 1};
    uint2 sum = 0;
    for (int y = -2; y <= 2; y++)
        for (int x = -2; x <= 2; x++) {
            uint i = clipped(int2(p * 2) + int2(x, y), level.parent);
            sum += uint2(src[i]) * uint(weights[x+2] * weights[y+2]);
        }
    dst[indexOf(p, level.size.x)] = uchar2((sum + 128u) / 256u);
}

// Grid points are four pixels apart. Sample between the four overlapping patches.
inline float2 fieldAt(device const float2 *field, float2 p, uint2 size) {
    p = clamp(p, 0.f, float2(size - 1u));
    uint2 a = uint2(p), b = min(a + 1u, size - 1u);
    float2 f = fract(p);
    uint w = size.x;
    return mix(mix(field[indexOf(a, w)], field[indexOf(uint2(b.x, a.y), w)], f.x),
               mix(field[indexOf(uint2(a.x, b.y), w)], field[indexOf(b, w)], f.x), f.y);
}

inline float patchCost(device const uchar2 *luma, int2 centre, int2 delta,
                       uint2 size, uint side) {
    float sum = 0;
    for (int y = -4; y <= 4; y++)
        for (int x = -4; x <= 4; x++) {
            int2 p = centre + int2(x, y);
            float a = luma[clipped(p, size)][side];
            float b = luma[clipped(p + delta, size)][1-side];
            sum += abs(a - b);
        }
    return sum;
}

inline void matchPatchesAt(FlowLevel level,
                         device const uchar2 *luma,
                         device const float2 *prior,
                         device float2 *matches,
                         uint3 pos) {
    uint side = pos.z;
    uint2 grid = (level.size + 3u) / 4u;
    int2 centre = int2(pos.xy * 4u);
    float2 seed = 0.f;
    if (!level.coarse) {
        uint2 parent = (level.parent + 3u) / 4u;
        seed = 2.f * fieldAt(prior + side * parent.x * parent.y, float2(pos.xy) * .5f, parent);
    }
    // A static candidate lets independently moving layers separate at each scale.
    int2 best = 0;
    float score = patchCost(luma, centre, best, level.size, side) + length(seed);
    int radius = level.coarse ? 5 : 2;
    for (int y = -radius; y <= radius; y++)
        for (int x = -radius; x <= radius; x++) {
            int2 d = int2(rint(seed)) + int2(x,y);
            if (any(abs(d) >= int2(level.size))) continue;
            float cost = patchCost(luma, centre, d, level.size, side) + length(float2(d) - seed);
            if (cost < score) {
                score = cost;
                best = d;
            }
        }
    // One regularised Lucas-Kanade step for fractional motion. On straight
    // edges the inherited tangential component remains unconstrained.
    float xx = 64, xy = 0, yy = 64;
    float2 rhs = 0;
    for (int y = -4; y <= 4; y++)
        for (int x = -4; x <= 4; x++) {
            int2 p = centre + int2(x,y), q = p + best;
            float error = float(luma[clipped(p, level.size)][side]) -
                          float(luma[clipped(q, level.size)][1-side]);
            float2 g;
            for (int k = 0; k < 2; k++) {
                int2 step = k ? int2(0,1) : int2(1,0);
                g[k] = .5f * (float(luma[clipped(q+step, level.size)][1-side]) -
                               float(luma[clipped(q-step, level.size)][1-side]));
            }
            xx += g.x*g.x;
            xy += g.x*g.y;
            yy += g.y*g.y;
            rhs += error * g;
        }
    float2 correction = float2(yy*rhs.x - xy*rhs.y, xx*rhs.y - xy*rhs.x) /
                        max(1.f, xx*yy - xy*xy);
    uint i = indexOf(pos.xy, grid.x) + side * grid.x * grid.y;
    matches[i] = float2(best) + clamp(correction, -.75f, .75f);
}

inline float lumaAt(device const uchar2 *image, float2 p, uint2 size, uint side) {
    uint2 a = uint2(p), b = min(a + 1u, size - 1u);
    float2 f = fract(p);
    uint w = size.x;
    return mix(mix(float(image[indexOf(a,w)][side]), float(image[indexOf(uint2(b.x,a.y),w)][side]), f.x),
               mix(float(image[indexOf(uint2(a.x,b.y),w)][side]), float(image[indexOf(b,w)][side]), f.x), f.y);
}

inline void checkFlowAt(FlowLevel level,
                      device const uchar2 *luma,
                      device const float2 *matches,
                      device float4 *weighted,
                      uint3 pos) {
    uint2 size = level.size, grid = (size + 3u) / 4u;
    uint n = grid.x * grid.y, side = pos.z;
    uint i = indexOf(pos.xy, size.x);
    float2 p = float2(pos.xy);
    float2 v = fieldAt(matches + side*n, p*.25f, grid);
    float2 q = p + v;
    float confidence = 0;
    if (all(q >= 0.f) && all(q <= float2(size - 1u))) {
        float2 back = fieldAt(matches + (1-side)*n, q*.25f, grid);
        float error = abs(float(luma[i][side]) - lumaAt(luma, q, size, 1-side));
        confidence = saturate(1.5f - length(v+back) / (1.25f + .08f*length(v)))
                   * saturate(1.5f - error / 48.f);
    }
    float change = abs(float(luma[i].x) - float(luma[i].y));
    weighted[i + side*size.x*size.y] = float4(v*confidence, confidence, change);
}

inline void filterFlowAt(FlowLevel level,
                       device const float4 *weighted,
                       device float2 *result,
                       uint3 pos) {
    uint base = pos.z * level.size.x * level.size.y;
    constexpr float weights[5] = {1,4,6,4,1};
    float3 sum = 0;
    float support = 0;
    for (int y = -5; y <= 5; y++)
        for (int x = -5; x <= 5; x++) {
            float4 v = weighted[base + clipped(int2(pos.xy)+int2(x,y), level.size)];
            support = max(support, v.w);
            if (abs(x) <= 2 && abs(y) <= 2)
                sum += v.xyz * weights[x+2] * weights[y+2];
        }
    result[base + indexOf(pos.xy, level.size.x)] =
        sum.xy / max(256.f * .55f, sum.z) * saturate(support / 24.f);
}

#ifndef ASTRALLY_MLX
kernel void reduceLuma(constant FlowLevel &level [[buffer(0)]],
                       device const uchar2 *src [[buffer(1)]],
                       device uchar2 *dst [[buffer(2)]],
                       uint2 p [[thread_position_in_grid]]) {
    reduceLumaAt(level, src, dst, p);
}

kernel void matchPatches(constant FlowLevel &level [[buffer(0)]],
                         device const uchar2 *luma [[buffer(1)]],
                         device const float2 *prior [[buffer(2)]],
                         device float2 *matches [[buffer(3)]],
                         uint3 pos [[thread_position_in_grid]]) {
    matchPatchesAt(level, luma, prior, matches, pos);
}

kernel void checkFlow(constant FlowLevel &level [[buffer(0)]],
                      device const uchar2 *luma [[buffer(1)]],
                      device const float2 *matches [[buffer(2)]],
                      device float4 *weighted [[buffer(3)]],
                      uint3 pos [[thread_position_in_grid]]) {
    checkFlowAt(level, luma, matches, weighted, pos);
}

kernel void filterFlow(constant FlowLevel &level [[buffer(0)]],
                       device const float4 *weighted [[buffer(1)]],
                       device float2 *result [[buffer(2)]],
                       uint3 pos [[thread_position_in_grid]]) {
    filterFlowAt(level, weighted, result, pos);
}
#endif
