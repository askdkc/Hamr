#include <metal_stdlib>
using namespace metal;

// Two float4s match the compiler and Three.js instance layout. Positions are
// sampled in metres. The fourth lanes retain scale and stable instance index.
kernel void sweep_school(device const float4 *rows [[buffer(0)]],
                         constant float4 *settings [[buffer(1)]],
                         device float4 *bounds [[buffer(2)]],
                         uint i [[thread_position_in_grid]]) {
    const float4 base = rows[2*i], turn = rows[2*i+1];
    const float3 drift = settings[0].xyz;
    const float a = settings[0].w;
    const float4 clock = settings[1]; // angular frequency, Hz, duration, steps
    float3 low = base.xyz, high = base.xyz;
    const float phase = turn.y;
    const float sy = sin(phase), cz = cos(phase);
    for (uint tick = 1; tick <= uint(clock.w); ++tick) {
        float t = min(float(tick) / clock.y, clock.z);
        float q = phase + clock.x*t;
        float3 p = base.xyz + drift*t;
        p.y += a*(sin(q)-sy);
        p.z += 0.3f*a*(cos(q)-cz);
        low = min(low,p);
        high = max(high,p);
    }
    bounds[2*i] = float4(low,base.w);
    bounds[2*i+1] = float4(high,turn.z);
}
