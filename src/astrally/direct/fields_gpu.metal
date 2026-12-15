#include <metal_stdlib>
using namespace metal;
struct Hit {float u,v,z;int face;};
struct Motion {float x,y;int valid;};
kernel void transport(device const Hit *here [[buffer(0)]],
                      device const int *ids [[buffer(1)]],
                      device const packed_int3 *faces [[buffer(2)]],
                      device const packed_float3 *verts [[buffer(3)]],
                      device const Hit *other [[buffer(4)]],
                      device const int *there [[buffer(5)]],
                      device Motion *out [[buffer(6)]],
                      constant uint2 &size [[buffer(7)]],
                      uint2 xy [[thread_position_in_grid]]) {
    uint i=xy.y*size.x+xy.x;
    out[i]={0,0,0};
    if(!ids[i])return;
    Hit h=here[i];
    int3 f=faces[h.face];
    float3 a=verts[f.x],b=verts[f.y],c=verts[f.z];
    float3 p=a+h.u*(b-a)+h.v*(c-a);
    if(any(p.xy<0)||any(p.xy>=float2(size)))return;
    uint j=uint(p.y)*size.x+uint(p.x);
    float2 delta=p.xy-(float2(xy)+.5f);
    out[i]={delta.x,delta.y,int(ids[i]==there[j]&&abs(p.z-other[j].z)<.003f)};
}
