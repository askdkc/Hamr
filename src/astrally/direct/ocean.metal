#include <metal_stdlib>
using namespace metal;

float3 atmosphere(float3 ray, float3 sun) {
    float alignment = saturate(dot(ray,sun));
    float3 warm = float3(1,.62,.31);
    float3 horizon = mix(float3(.57,.74,.84), warm, .75*powr(alignment,6.f));
    float3 sky = mix(horizon,float3(.045,.19,.42),1-exp(-4*max(ray.y,0.f)));
    return sky + warm*(.65*powr(alignment,64.f) + 1.6*powr(alignment,520.f)
                        + 18*smoothstep(.999948f,.999966f,alignment));
}

// Resolve large displacements first. Smaller waves perturb the optical normal.
float swell(float2 x, constant float4 *waves) {
    float height = 0;
    for (int i=0;i<15;++i) {
        float4 w = waves[i];
        float c = cos(dot(w.xy,x)+w.w);
        height += w.z*(c+.16*(2*c*c-1));
    }
    return height;
}

float3 water(float3 ray, constant float4 *u) {
    float3 sun = u[1].xyz;
    float wind = u[0].z, eye = u[0].w;
    float near = 0, far = (eye+4.5)/(-ray.y);
    // Search front to back for the first crossing, then bisect its bracket.
    float t = max(0.f,(eye-4.5)/(-ray.y));
    for (int i=0;i<36;++i) {
        float gap = eye + ray.y*t - swell(ray.xz*t,u+3);
        if (gap <= 0) { far=t; break; }
        near = t;
        t += max(.055f,gap/(.42-ray.y));
    }
    for (int i=0;i<7;++i) {
        t = (near+far)*.5;
        if (eye+ray.y*t > swell(ray.xz*t,u+3)) near=t;
        else far=t;
    }
    float2 pos = ray.xz*t;
    float2 gradient = 0;
    float crest = 0, trail = 0, breakup = 0;
    float footprint = t*2*u[1].w/u[0].y;
    for (int i=0;i<48;++i) {
        float4 w = u[3+i];
        float k = length(w.xy);
        float fade = 1-smoothstep(.55f,3.f,footprint*k);
        float phase = dot(w.xy,pos)+w.w;
        float c;
        float s = sincos(phase,c);
        gradient -= fade*w.z*w.xy*s*(1+.64*c);
        if (i<23) {
            crest += k*w.z*c;
            trail += k*w.z*cos(phase + .48*sqrt(9.81*k));
        } else breakup += fade*c;
    }
    float3 n = normalize(float3(-gradient.x,1,-gradient.y));
    float3 r = reflect(ray,n);
    float fresnel = .021+.979*powr(1-saturate(dot(-ray,n)),5.f);
    float3 deep = float3(.003,.054,.071) + float3(.005,.19,.16)*max(crest,0.f);
    float3 reflection = atmosphere(float3(r.x,abs(r.y),r.z),sun);
    float3 rgb = mix(deep,reflection,fresnel);
    float sparkle = powr(saturate(dot(r,sun)),900.f);
    rgb += float3(1,.65,.32)*sparkle*3;
    float compression = max(crest,.82*trail) + .019*breakup;
    float foam = smoothstep(.59f-.29f*wind,.74f-.29f*wind,compression)*wind;
    rgb = mix(rgb,float3(.63,.78,.81)+float3(.6,.35,.15)*saturate(dot(n,sun)),foam);
    return mix(rgb,atmosphere(normalize(float3(ray.x,0,ray.z)),sun),1-exp(-.0035*t));
}

kernel void traceScene(texture2d<half,access::write> hdr [[texture(0)]],
                       texture2d<half,access::write> bright [[texture(1)]],
                       constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float2 xy = (2*(float2(p)+.5)-u[0].xy)/u[0].y*u[1].w;
    float3 ray = normalize(float3(xy.x,-xy.y*u[2].y-u[2].x,u[2].y-xy.y*u[2].x));
    float3 color = ray.y < -.001 ? water(ray,u) : atmosphere(ray,u[1].xyz);
    hdr.write(half4(half3(color),1),p);
    bright.write(half4(half3(max(color-1,0.f)),1),p);
}

kernel void finishScene(texture2d<half,access::read> hdr [[texture(0)]],
                        texture2d<half,access::read> blur [[texture(1)]],
                        texture2d<float,access::write> result [[texture(2)]],
                        uint2 p [[thread_position_in_grid]]) {
    float3 x = float3(hdr.read(p).rgb) + .14*float3(blur.read(p).rgb);
    float3 mapped = saturate(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14));
    result.write(float4(pow(mapped,1.f/2.2f),1),p);
}
