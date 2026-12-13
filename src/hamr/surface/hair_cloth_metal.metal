#include <metal_stdlib>
using namespace metal;

// One non-conflicting constraint per thread. Finite closest-point weights and
// contact normals have already been computed by the CPU narrowphase.
kernel void project_contacts(device const packed_float3 *h [[buffer(0)]],
                             device const packed_float3 *c [[buffer(1)]],
                             device const float *hw [[buffer(2)]],
                             device const float *cw [[buffer(3)]],
                             device const float *contacts [[buffer(4)]],
                             device float *out [[buffer(5)]],
                             constant uint &count [[buffer(6)]],
                             uint i [[thread_position_in_grid]]) {
    if(i>=count) return;
    device const float *p=contacts+i*14;
    uint ha=uint(p[0]), hb=uint(p[1]), ca=uint(p[2]), cb=uint(p[3]), cc=uint(p[4]);
    float2 a=float2(p[5],p[6]), wh=float2(hw[ha],hw[hb]);
    float3 b=float3(p[7],p[8],p[9]), wc=float3(cw[ca],cw[cb],cw[cc]);
    float3 n=float3(p[10],p[11],p[12]);
    float3 x=a.x*float3(h[ha])+a.y*float3(h[hb]);
    float3 y=b.x*float3(c[ca])+b.y*float3(c[cb])+b.z*float3(c[cc]);
    float w=dot(a*a,wh)+dot(b*b,wc);
    float k=w>1.e-11f?max(0.f,p[13]-dot(x-y,n))/w:0.f;
    device float *r=out+i*3;
    r[0]=n.x*k; r[1]=n.y*k; r[2]=n.z*k;
}
