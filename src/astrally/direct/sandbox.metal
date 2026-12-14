#include <metal_stdlib>
using namespace metal;

// Replace this calibration light with the shot's geometry or effect.
kernel void traceScene(texture2d<half, access::write> hdr [[texture(0)]],
                       texture2d<half, access::write> bright [[texture(1)]],
                       texture2d<float, access::read> plate [[texture(2)]],
                       constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float2 xy = (float2(p) + 0.5 - 0.5 * u[0].xy) / u[0].y;
    float2 d = xy - u[1].xy;
    float3 base = u[0].w > 0 ? pow(plate.read(p).rgb, 2.2f) : float3(0.002,0.005,0.012);
    float3 light = float3(4,1.2,0.3) * exp(-900.0 * dot(d,d));
    hdr.write(half4(half3(base + light),1), p);
    bright.write(half4(half3(light),1), p);
}

kernel void finishScene(texture2d<half, access::read> hdr [[texture(0)]],
                        texture2d<half, access::read> blur [[texture(1)]],
                        texture2d<float, access::write> result [[texture(2)]],
                        constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float3 rgb = float3(hdr.read(p).rgb) + u[1].z * float3(blur.read(p).rgb);
    result.write(float4(pow(saturate(rgb), 1.0f/2.2f), 1), p);
}
