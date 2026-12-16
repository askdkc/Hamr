#include <metal_stdlib>
using namespace metal;

// Both directions point away from the interface in its UV tangent frame.
// Layout matches the 64x10 hidden matrix followed by the 65x3 RGB readout.
inline float3 silk_brdf(constant float *net, float3 wi, float3 wo) {
    if (wi.z <= 0.0f || wo.z <= 0.0f) return float3(0.0f);
    float3 a = wi + wo;
    float3 d = wi - wo;
    float3 b = d.x * d;
    float3 c = float3(d.y*d.y, d.y*d.z, d.z*d.z);
    float3 log_rgb = float3(net[640], net[641], net[642]);
    for (uint i=0; i<64; ++i) {
        constant float *w = net + 10*i;
        float v = dot(a, float3(w[0],w[1],w[2])) + dot(b, float3(w[3],w[4],w[5]))
                + dot(c, float3(w[6],w[7],w[8])) + w[9];
        constant float *rgb = net + 643 + 3*i;
        log_rgb += tanh(v) * float3(rgb[0],rgb[1],rgb[2]);
    }
    return exp(clamp(log_rgb, 0.0f, log(10001.0f))) - 1.0f;
}

// The input density is per unit solid angle. A zero pdf asks only for f.
// For a sampled ray the returned RGB is the multiplier on incident radiance.
struct Event { float4 incident; float4 view; };
kernel void silk_scatter(constant float *net [[buffer(0)]],
                         const device Event *events [[buffer(1)]],
                         device float4 *values [[buffer(2)]],
                         uint k [[thread_position_in_grid]]) {
    Event event = events[k];
    float3 f = silk_brdf(net, event.incident.xyz, event.view.xyz);
    float pdf = event.incident.w;
    float importance = pdf > 0.0f ? max(0.0f, event.incident.z)/pdf : 1.0f;
    values[k] = float4(f*importance,importance);
}
