#include <metal_stdlib>
using namespace metal;

struct Settings {
    uint2 size;
    uint2 flowSize;
    float shutter;
    uint masked;
};

inline uint indexOf(uint2 p, uint width) { return p.y * width + p.x; }

inline uint tileOf(uint2 p, uint width) {
    return indexOf(p / 256u, (width + 255u) / 256u);
}

// Shape the motion at tracking resolution before upscaling, as on the CPU.
inline void shapeMotionAt(Settings s,
                        device const float2 *flow,
                        device float2 *trail,
                        uint2 p) {
    uint i = indexOf(p, s.flowSize.x);
    float2 v = flow[i] * (float2(s.size) / float2(s.flowSize));
    float speed = length(v);
    float span = min(speed * (s.shutter / 360.f), 24.f) * saturate((speed - .6f) / 1.4f);
    trail[i] = v * (span / max(speed, 1e-6f));
}

// Use the maximum protected trail length per 256px tile for the same
// integration interval and sample count as the CPU. Groups never cross tiles.
inline void prepareMotionAt(Settings s,
                          device const float2 *trail,
                          device const uchar *mask,
                          device float2 *motion,
                          device atomic_uint *maxima,
                          uint2 p) {
    float2 pos = (float2(p) + .5f) * (float2(s.flowSize) / float2(s.size)) - .5f;
    pos = clamp(pos, 0.f, float2(s.flowSize - 1u));
    uint2 lo = uint2(pos), hi = min(lo + 1u, s.flowSize - 1u);
    float2 f = fract(pos);
    uint w = s.flowSize.x;
    float2 a = mix(trail[indexOf(lo, w)], trail[indexOf(uint2(hi.x, lo.y), w)], f.x);
    float2 b = mix(trail[indexOf(uint2(lo.x, hi.y), w)], trail[indexOf(hi, w)], f.x);
    uint i = indexOf(p, s.size.x);
    float2 v = mix(a, b, f.y);
    if (s.masked) v *= 1.f - mask[i] / 255.f;
    motion[i] = v;
    float longest = simd_max(length(v));
    // Non-negative IEEE floats are ordered by their unsigned bit patterns.
    if (simd_is_first() && longest >= .1f)
        atomic_fetch_max_explicit(maxima + tileOf(p, s.size.x), as_type<uint>(longest),
                                  memory_order_relaxed);
}

inline float4 pixel(device const packed_uchar3 *rgb, device const uchar *mask,
                    device const float *lut, uint masked, uint i) {
    uchar3 c = rgb[i];
    float weight = masked ? 1.f - mask[i] / 255.f : 1.f;
    return float4(lut[c.r], lut[c.g], lut[c.b], 1.f) * weight;
}

inline void integrateShutterAt(Settings s,
                             device const packed_uchar3 *rgb,
                             device const uchar *mask,
                             device const float2 *motion,
                             device const float *maxima,
                             device packed_uchar3 *out,
                             device const float *lut,
                             uint2 p) {
    uint i = indexOf(p, s.size.x);
    float span = maxima[tileOf(p, s.size.x)];
    float2 v = motion[i];
    if (span < .1f || all(v == 0.f) || (s.masked && mask[i] == 255)) {
        out[i] = rgb[i];
        return;
    }
    // Avoid adding two taps for a few ulps of error at an even-pixel span.
    int radius = int(ceil((span - 1e-5f) * .5f)) + 1;
    int samples = radius * 2 + 1;
    uint2 origin = uint2(max(int2((p / 256u) * 256u) - radius, 0));
    float4 total = 0.f;
    for (int k = -radius; k <= radius; k++) {
        // Keep fractional phase in tile-local coordinates, including at UHD.
        float2 q = float2(p - origin) + v * (float(k) / float(samples));
        q = clamp(q, 0.f, float2(s.size - 1u - origin));
        uint2 lo = uint2(q) + origin, hi = min(lo + 1u, s.size - 1u);
        float2 f = fract(q);
        uint w = s.size.x;
        float4 a = pixel(rgb, mask, lut, s.masked, indexOf(lo, w));
        float4 b = pixel(rgb, mask, lut, s.masked, indexOf(uint2(hi.x, lo.y), w));
        float4 c = pixel(rgb, mask, lut, s.masked, indexOf(uint2(lo.x, hi.y), w));
        float4 d = pixel(rgb, mask, lut, s.masked, indexOf(hi, w));
        total += mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
    }
    float3 color = total.rgb / max(total.a, 1e-6f);
    if (s.masked) {
        uchar3 c = rgb[i];
        color = mix(color, float3(lut[c.r], lut[c.g], lut[c.b]), mask[i] / 255.f);
    }
    float3 encoded = select(1.055f * pow(color, float3(1.f / 2.4f)) - .055f,
                            12.92f * color, color <= .0031308f);
    out[i] = packed_uchar3(rint(saturate(encoded) * 255.f));
}

#ifndef ASTRALLY_MLX
kernel void shapeMotion(constant Settings &s [[buffer(0)]],
                        device const float2 *flow [[buffer(1)]],
                        device float2 *trail [[buffer(2)]],
                        uint2 p [[thread_position_in_grid]]) {
    shapeMotionAt(s, flow, trail, p);
}

kernel void prepareMotion(constant Settings &s [[buffer(0)]],
                          device const float2 *trail [[buffer(1)]],
                          device const uchar *mask [[buffer(2)]],
                          device float2 *motion [[buffer(3)]],
                          device atomic_uint *maxima [[buffer(4)]],
                          uint2 p [[thread_position_in_grid]]) {
    prepareMotionAt(s, trail, mask, motion, maxima, p);
}

kernel void integrateShutter(constant Settings &s [[buffer(0)]],
                             device const packed_uchar3 *rgb [[buffer(1)]],
                             device const uchar *mask [[buffer(2)]],
                             device const float2 *motion [[buffer(3)]],
                             device const float *maxima [[buffer(4)]],
                             device packed_uchar3 *out [[buffer(5)]],
                             device const float *lut [[buffer(6)]],
                             uint2 p [[thread_position_in_grid]]) {
    integrateShutterAt(s, rgb, mask, motion, maxima, out, lut, p);
}
#endif
