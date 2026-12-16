#include <metal_stdlib>
using namespace metal;

kernel void tint(device float4 *pixels [[buffer(0)]],
                 constant float3 &target [[buffer(1)]],
                 device atomic_uint &retry [[buffer(2)]],
                 uint i [[thread_position_in_grid]]) {
    float4 rgba = pixels[i];
    float3 rgb = rgba.rgb;
    if (rgba.a <= 0.01f) return; // float32(0.01) is below the Python cutoff
    float sum = rgb.r + rgb.g + rgb.b;
    // Near the red seam, colorsys can round distinct green and blue to
    // the same complement in double precision, selecting hue zero.
    bool seam = rgb.r > rgb.b && rgb.b > rgb.g && rgb.b - rgb.g < 1e-15f;
    if (seam || !all(isfinite(rgb)) || any(rgb < 0.f) || any(rgb > 1.f) || abs(sum - 0.03f) < 1e-8f) {
        atomic_store_explicit(&retry, 1u, memory_order_relaxed);
        return;
    }
    if (sum < 0.03f) return;
    float v = max3(rgb.r, rgb.g, rgb.b);
    float d = v - min3(rgb.r, rgb.g, rgb.b);
    float h = 0.f;
    if (d > 0.f) {
        if (v == rgb.r) h = (rgb.g - rgb.b) / d + (rgb.g < rgb.b ? 6.f : 0.f);
        else if (v == rgb.g) h = (rgb.b - rgb.r) / d + 2.f;
        else h = (rgb.r - rgb.g) / d + 4.f;
    }
    float blend = target.z;
    h = (h + 6.f * target.x * blend) / (1.f + blend);
    float s = min(1.f, d / v * (1.f - blend) + target.y * blend);
    // Triangular RGB ramps over the six hue sectors.
    float3 ramp = abs(fmod(h + float3(0, 4, 2), 6.f) - 3.f) - 1.f;
    pixels[i] = float4(v * (1.f - s * (1.f - saturate(ramp))), rgba.a);
}
