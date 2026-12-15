#include <metal_stdlib>
using namespace metal;
struct Vertex { float4 position, normal, base, optics; };
struct Varying {
    float4 position [[position]];
    float3 normal, base;
    float4 optics;
    float3 uv;
};
struct Layers {
    half4 hdr [[color(0)]];
    half4 bright [[color(1)]];
};

vertex Varying projectMesh(const device Vertex *mesh [[buffer(0)]], uint id [[vertex_id]]) {
    Vertex v = mesh[id];
    return {float4(v.position.xyz,1),v.normal.xyz,v.base.xyz,v.optics,float3(v.position.w,v.normal.w,v.base.w)};
}

fragment Layers shadeMesh(Varying f [[stage_in]], texture2d<float> atlas [[texture(0)]], constant float4 *u [[buffer(0)]]) {
    constexpr sampler bilinear(filter::linear, address::clamp_to_edge);
    float3 pigment=f.uv.z>.5f ? atlas.sample(bilinear,f.uv.xy).rgb : f.base;
    float3 n = f.normal * rsqrt(max(dot(f.normal,f.normal),1e-8f));
    float3 l = normalize(u[0].xyz), v = float3(0,0,1), h = normalize(v+l);
    float nl = dot(n,l), ndl = saturate(nl), ndv = max(n.z,.001f);
    float rough = max(f.optics.x,.06f), metal = f.optics.y;
    float skin = f.optics.z, toon = f.optics.w;
    float a2 = powr(rough,4.f);
    float d = 1 + (a2-1)*powr(saturate(dot(n,h)),2.f);
    float k = (rough+1)*(rough+1)*.125;
    float3 F0 = mix(float3(.04),pigment,metal);
    float3 F = F0 + (1-F0)*powr(1-saturate(h.z),5.f);
    float3 spec = F*a2*ndl / max(4*d*d*mix(ndl,1.f,k)*mix(ndv,1.f,k),1e-6f);
    // Warm wrap approximates transport in thin skin for preview only.
    float3 diffuse = mix(float3(ndl),float3(1,.72,.56)*saturate((nl+.45)/1.45),skin);
    float3 cel = mix(float3(.08,.065,.10),float3(.92),smoothstep(.23,.31,nl));
    float3 key = mix(diffuse,cel,toon);
    float3 fill = float3(.76,.87,1)*u[0].w;
    float3 rgb = pigment*(fill + (1-metal)*(1-F)*key) + spec;
    return {half4(half3(rgb),1),half4(half3(max(rgb-1,0.f)),1)};
}

kernel void finishScene(texture2d<half,access::read> hdr [[texture(0)]],
                        texture2d<half,access::read> glow [[texture(1)]],
                        texture2d<float,access::write> result [[texture(2)]],
                        constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float4 sample = float4(hdr.read(p));
    float3 c = saturate(sample.rgb + u[1].x * float3(glow.read(p).rgb));
    float3 srgb = select(12.92*c,1.055*pow(c,1.f/2.4f)-.055,c>.0031308);
    result.write(float4(srgb,sample.a),p);
}
