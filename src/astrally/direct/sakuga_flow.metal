#include <metal_stdlib>
using namespace metal;

kernel void reproject(device const float4 *hits [[buffer(0)]],
                      device const float4 *previous [[buffer(1)]],
                      device const uint *ids [[buffer(2)]],
                      device const uint *prior [[buffer(3)]],
                      device const float *oldDepth [[buffer(4)]],
                      device float2 *flow [[buffer(5)]],
                      device uchar *invalid [[buffer(6)]],
                      constant uint2 &size [[buffer(7)]],
                      uint2 pixel [[thread_position_in_grid]]) {
    uint i = pixel.y * size.x + pixel.x;
    flow[i] = 0;
    invalid[i] = 1;
    if (!ids[i]) return;
    float4 hit = hits[i];
    uint k = uint(hit.w)*3;
    float3 p = hit.x*previous[k].xyz + hit.y*previous[k+1].xyz + hit.z*previous[k+2].xyz;
    float2 xy = p.xy/p.z;
    if (any(xy<0) || any(xy>=float2(size))) return;
    uint j = uint(xy.y)*size.x + uint(xy.x);
    if (prior[j]!=ids[i] || abs(oldDepth[j]-p.z)>.001f) return;
    flow[i] = xy - (float2(pixel)+.5f);
    invalid[i] = 0;
}
