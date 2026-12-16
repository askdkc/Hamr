#include <metal_stdlib>
using namespace metal;

// Diagnostic preview, not an implementation of measured fabric BSDFs.
struct Swatch { float4 base, spec, micro, extra; };
struct Params { uint tile, cols, count, map_flags; float warp, spanMM, pad0, pad1; };
constant float PI = 3.14159265358979323846;
constant float TAU = 6.28318530717958647692;

float3 display_srgb(float3 v) {
    v = max(float3(0), v) / (1.0 + 0.5 * max(float3(0), v));
    return select(1.055 * pow(v, float3(1.0 / 2.4)) - 0.055, 12.92 * v, v <= 0.0031308);
}

// Procedural warp/weft frequency is set in real-size mm.
// Stylized height field with explicit limiting at small pixel footprints.
float2 textile(float2 uv, uint family) {
    float2 w = sin(uv * TAU);
    float2 cross = cos(uv * TAU);
    if (family == 1) return float2(w.x * w.y, 0);                        // plain
    if (family == 2) return float2(0.75 * sin(TAU*(uv.x+uv.y*.46)) + 0.25*w.y, 0);
    if (family == 3) return float2(w.x*.30+sin(TAU*uv.y+w.x)*.70, 0);     // knit
    if (family == 4) return float2(w.x*.24+w.y*.76, 0);                   // floated satin
    if (family == 5) return float2(w.x*w.y*.48 + .52*sin(uv.x*2.461)*sin(uv.y*3.82), 0);
    if (family == 6) {
        float motif = sin(uv.x*0.55 + sin(uv.y*0.39)) * cos(uv.y*0.57);
        float metal_thread = smoothstep(0.27, 0.59, motif) * (.68+.32*cross.y);
        return float2(w.x * w.y + .4 * metal_thread, metal_thread);                   // brocade thread
    }
    if (family == 7) return float2(w.x*.22+w.y*.32+w.x*w.y*.46, 0);      // pile
    if (family == 8) return float2(sin(uv.x*7.25+sin(uv.y*2.7))*w.y, 0); // grain
    if (family == 9) return float2(w.x*.65+sin(uv.x*1.88)*.35, 0);       // brushed
    return float2(0.0);
}

float g1(float3 w, float3 n, float3 t, float3 b, float ax, float ay) {
    float nw = max(dot(n,w), .001);
    float2 tw = float2(dot(w,t)*ax,dot(w,b)*ay);
    return 2.0*nw / (nw+sqrt(nw*nw+dot(tw,tw)));
}

float3 microfacet(float3 n, float3 t, float3 b, float3 l, float rough, float ani, float3 f0) {
    float3 v = float3(0,0,1);
    float3 h = normalize(v+l);
    float ax = max(.032, rough*rough*sqrt(1.0+ani*2.3));
    float ay = max(.032, rough*rough/sqrt(1.0+ani*2.3));
    float2 x = float2(dot(t,h)/ax,dot(b,h)/ay);
    float hn = max(dot(n,h),0.0);
    float d = dot(x,x)+hn*hn;
    float D = 1.0/(PI*ax*ay*max(d*d,.0000001));
    float G = g1(v,n,t,b,ax,ay)*g1(l,n,t,b,ax,ay);
    float3 F = f0 + (1.0 - f0) * pow(1.0 - max(dot(v,h),0.0),5.0);
    return min(float3(5.0), D*G*F/(4.0*max(dot(n,v),.045)*max(dot(n,l),.045)));
}

float3 sample_swatch(float2 xy, Swatch m, constant Params &p,
                     texture2d<float> albedo, texture2d<float> roughnessMap,
                     texture2d<float> normalMap) {
    float r2 = dot(xy, xy);
    if (r2 >= 1.0) {
        float v = .027 + .017 * max(0.0, 1.0-dot(xy*.42,xy*.42));
        return float3(v, v*1.03, v*1.25);
    }

    float3 n = float3(xy, sqrt(max(0.0,1.0-r2)));
    float2 rot = float2(cos(p.warp),sin(p.warp));
    float3 t0 = float3(rot, 0);
    float3 t = normalize(t0 - n * dot(t0,n));
    float3 b = cross(n,t);
    uint family = uint(m.extra.x+.5);
    float pitch = max(m.micro.x,.02);
    float2 local = float2(dot(xy,rot), dot(xy,float2(-rot.y,rot.x)));
    float2 uv = local * p.spanMM / pitch;
    float pixelsPerRepeat = pitch * float(p.tile) / (2.55 * p.spanMM);
    float visible = smoothstep(.8, 2.1, pixelsPerRepeat);
    float2 pattern = textile(uv,family);
    pattern.x *= visible;
    float dx = (textile(uv+float2(.08,0),family).x - textile(uv-float2(.08,0),family).x)*.5;
    float dy = (textile(uv+float2(0,.08),family).x - textile(uv-float2(0,.08),family).x)*.5;
    n = normalize(n - (t*dx+b*dy) * min(.9, m.micro.y/pitch) * visible);
    t = normalize(t - n * dot(t,n));
    b = cross(n,t);

    // Top-left image convention: sample +U along the tangent and flip +V for texture rows.
    // The GPU decodes the sRGB albedo resource to linear; scalar and vector maps are data.
    constexpr sampler uvSampler(coord::normalized, address::repeat,
                                mag_filter::linear, min_filter::linear, mip_filter::linear);
    float2 map_uv = float2(.5 + .5*local.x, .5 - .5*local.y);
    float mapScale = 1.275 / float(p.tile);
    float3 base_color = m.base.xyz;
    if (p.map_flags & 1) {
        float mip = max(0.0,log2(mapScale*float(max(albedo.get_width(),albedo.get_height()))));
        base_color = albedo.sample(uvSampler,map_uv,level(mip)).xyz;
    }
    float roughness = m.base.w;
    if (p.map_flags & 2) {
        float mip = max(0.0,log2(mapScale*float(max(roughnessMap.get_width(),roughnessMap.get_height()))));
        roughness = roughnessMap.sample(uvSampler,map_uv,level(mip)).r;
    }
    if (p.map_flags & 4) {
        float mip = max(0.0,log2(mapScale*float(max(normalMap.get_width(),normalMap.get_height()))));
        float3 mapped = normalMap.sample(uvSampler,map_uv,level(mip)).xyz * 2.0 - 1.0;
        if (p.map_flags & 8) mapped.y = -mapped.y;
        // Ignore pathological backfacing mapped normals; real tangent normals point outward.
        n = normalize(n*max(.001,mapped.z) + t*mapped.x + b*mapped.y);
        t = normalize(t - n*dot(t,n));
        b = cross(n,t);
    }
    float3 base = base_color * (1.0 + .12 * pattern.x);
    float rough = clamp(roughness*(1.0+.09*pattern.x),.075,1.0);
    float eta = m.spec.z;
    float dielectric = pow((eta-1)/(eta+1),2.0);
    float metallic = m.spec.y;
    // Metallic embroidery is a local layer on dielectric fabric, not a metallic garment.
    float metal_thread = pattern.y * min(1.0,visible+.52);
    metallic = mix(metallic,.8,metal_thread);
    base = mix(base,float3(.63,.34,.097),metal_thread*.78);
    float3 ks = mix(float3(dielectric),base,metallic);
    float3 diffuse = base * (1.0-metallic);
    float3 out = diffuse*.14 + ks*.048;
    float graze = pow(saturate(1.0-n.z), mix(6.0,1.85,m.extra.y));
    float fuzz = m.spec.w * mix(.33, 1.12, family==7 ? 1.0 : 0.0);
    float3 fiber = mix(float3(.73,.80,.92), sqrt(max(base,float3(0.0))),.55);
    out += fiber * graze * fuzz *.47;

    float3 lamps[4] = { normalize(float3(-.48,.58,.77)), normalize(float3(-.35,.69,.61)),
                       normalize(float3(.70,-.21,.83)), normalize(float3(.83,.84,-.21)) };
    float3 energy[4] = { float3(.91,.86,.78), float3(.60,.56,.49),
                         float3(.32,.39,.55), float3(.52,.59,.77) };
    for (uint j=0; j<4; ++j) {
        float nl = saturate(dot(n,lamps[j]));
        float3 refl = microfacet(n,t,b,lamps[j],rough,m.spec.x,ks);
        // A satin float reads as a broad anisotropic secondary reflection as well.
        if (family==4) refl = .72*refl + .28*microfacet(n,b,t,lamps[j],min(.9,rough+.17),.55,ks);
        float3 coat = m.micro.z*.65 * microfacet(n,t,b,lamps[j],m.micro.w,0,float3(.04));
        out += energy[j] * ((diffuse*(1.0-dielectric)*.38 + refl + coat)*nl
                            + diffuse*max(-dot(n,lamps[j]),0.0)*m.extra.z*.19);
    }
    return out;
}

kernel void astrally_surface_swatches(
    constant Params &p [[buffer(0)]], const device Swatch *records [[buffer(1)]],
    device uchar4 *pixels [[buffer(2)]],
    texture2d<float> albedo [[texture(0)]],
    texture2d<float> roughnessMap [[texture(1)]],
    texture2d<float> normalMap [[texture(2)]], uint2 gid [[thread_position_in_grid]]) {
    uint width=p.cols*p.tile;
    uint height=((p.count+p.cols-1)/p.cols)*p.tile;
    if (gid.x>=width || gid.y>=height) return;
    uint index = (gid.y/p.tile)*p.cols + gid.x/p.tile;
    uint dest = gid.y*width+gid.x;
    if (index>=p.count) { pixels[dest] = uchar4(37,39,48,255); return; }
    float2 corner=float2(gid % p.tile);
    float3 result=float3(0);
    const float2 subs[4]={float2(.25,.25),float2(.75,.25),float2(.25,.75),float2(.75,.75)};
    for (uint j=0;j<4;++j) {
        float2 xy=((corner+subs[j])/float(p.tile)-.5)*2.55;
        xy.y=-xy.y;
        result += sample_swatch(xy,records[index],p,albedo,roughnessMap,normalMap);
    }
    uchar3 color=uchar3(clamp(display_srgb(result*.25),0.0,1.0)*255.0+0.5);
    pixels[dest]=uchar4(color,255);
}
