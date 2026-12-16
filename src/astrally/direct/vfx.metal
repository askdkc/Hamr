#include <metal_stdlib>
using namespace metal;

constant float3 sunlight = float3(1,.72,.38);
typedef constant float4 *Params;

// Fixed lattice in world space, continuous interpolation in all three axes.
float hash3(int3 cell) {
    uint h = uint(cell.x)*1597334677u ^ uint(cell.y)*3812015801u ^ uint(cell.z)*2798796415u;
    h = (h ^ (h >> 16))*2246822519u;
    return float(h ^ (h >> 13)) / 4294967296.f;
}

float field(float3 p) {
    int3 i = int3(floor(p));
    float3 f = fract(p);
    f = f*f*(3-2*f);
    float2 layer;
    for (int k=0; k<2; ++k) {
        int3 a = i+int3(0,0,k), b = a+int3(0,1,0);
        layer[k] = mix(mix(hash3(a),hash3(a+int3(1,0,0)),f.x),
                       mix(hash3(b),hash3(b+int3(1,0,0)),f.x),f.y);
    }
    return mix(layer.x,layer.y,f.z);
}

float cloud(float3 p, Params u) {
    float height = saturate(1-abs(p.y-30.f)/10.f);
    float3 q = (p-float3(2,0,.45)*u[0].z)*float3(.042,.073,.042);
    float v = .58*field(q)+.27*field(q*2.3)+.15*field(q*5.7);
    return u[2].x*smoothstep(.43f,.71f,v-.22*(1-height))*smoothstep(0.f,.32f,height);
}

// Sun visibility through the same cloud slab for the water and the air below.
float transmission(float3 p, Params u) {
    float3 sun = u[1].xyz;
    float start = max(20.f-p.y,0.f), end = max(40.f-p.y,0.f);
    float ds = (end-start)/(6*max(sun.y,.03f)), depth = 0;
    for (int i=0;i<6;++i)
        depth += cloud(p+sun*(start/max(sun.y,.03f)+(i+.5)*ds),u);
    return exp(-.14*ds*depth);
}

float3 sky(float3 p, float3 d, Params u) {
    float mu = saturate(dot(d,u[1].xyz));
    float y = max(0.f,d.y);
    float3 haze = mix(float3(.38,.64,.89),sunlight,powr(mu,8.f));
    float3 rgb = mix(haze,float3(.014,.115,.38)*(1+mu*mu),1-exp(-5*y));
    rgb += sunlight*(.55*powr(mu,32.f)+1.3*powr(mu,480.f)
                     +15*smoothstep(.99991f,.99996f,mu));
    if (y < .049 || u[2].x == 0) return rgb;
    float ds = 20/(y*64), tr = 1;
    float3 scatter = 0;
    for (int i=0; i<64; ++i) {
        float3 q = p+d*((20-p.y)/y+(i+.5)*ds);
        float density = cloud(q,u);
        if (density <= 0) continue;
        float opacity = 1-exp(-.18*density*ds);
        float lit = exp(-1.6*cloud(q+u[1].xyz*4,u)-2.5*cloud(q+u[1].xyz*10,u));
        float3 ambient = mix(float3(.065,.095,.19),float3(.52,.60,.72),saturate((q.y-20)/20));
        scatter += tr*opacity*(ambient+sunlight*lit*(.78+2.2*powr(mu,16.f)));
        tr *= 1-opacity;
    }
    return mix(rgb,scatter+tr*rgb,smoothstep(.10f,.23f,y));
}

// Analytic wave slopes. Filter wavelengths smaller than the projected footprint.
float3 normalAt(float2 x, float footprint, Params u) {
    float2 flow = float2(.18,.04)+.04*sin(x.yx*.8);
    float2 slope = 0;
    for (int i=0; i<10; ++i) {
        float k = 2.4*exp(.33*i);
        float2 dir = float2(cos(2.4*i),sin(2.4*i));
        float phase = dot(dir,x)*k - (sqrt(9.81*k)+k*dot(dir,flow))*u[0].z;
        float band = 1-smoothstep(.45f,2.6f,footprint*k);
        slope += dir*(.067-.004*i)*sin(phase)*band;
    }
    return normalize(float3(-slope.x*u[3].x,1,-slope.y*u[3].x));
}

float2 floorHit(float2 x, float footprint, Params u) {
    float3 ray = refract(-u[1].xyz,normalAt(x,footprint,u),.75f);
    return x+ray.xz*(.85/-ray.y);
}

float2 impactSlope(float2 x, Params u) {
    float2 slope = 0;
    if (u[3].z == 0 || distance(x,float2(-1.75,5))>2.5) return slope;
    for (int i=0; i<48; ++i) {
        float4 ring = u[53+i];
        float2 delta = x-ring.xy;
        float radius = length(delta);
        float offset = (radius-ring.z)/.044;
        slope += ring.w*offset*exp(-offset*offset)*delta/max(.015f,radius);
    }
    return .43*u[3].z*slope;
}

float3 water(float3 p, float3 d, float dist, Params u) {
    // A grazing camera stretches the footprint along the viewing direction.
    float pixel = dist*u[0].w/u[0].y/max(.08f,-d.y);
    float3 n = normalAt(p.xz,pixel,u);
    float2 ripple = impactSlope(p.xz,u);
    n = normalize(n+float3(ripple.x,0,ripple.y));
    float3 r = reflect(d,n);
    float fresnel = .021+.979*powr(1-saturate(dot(-d,n)),5.f);
    float3 bounce = sky(p,float3(r.x,abs(r.y),r.z),u);
    float3 under = refract(d,n,.75f);
    float2 bed = p.xz+under.xz*(.85/-under.y);
    // Approximate concentration by the inverse area of a refracted sun beam.
    float3 meanRay = refract(-u[1].xyz,float3(0,1,0),.75f);
    float2 x = bed+.85*meanRay.xz/meanRay.y;
    float step = max(.037f,pixel);
    float2 a = floorHit(x,step,u);
    float2 b = (floorHit(x+float2(step,0),step,u)-a)/step;
    float2 c = (floorHit(x+float2(0,step),step,u)-a)/step;
    float area = b.x*c.y-b.y*c.x;
    float focus = sqrt(1.09f/(.09+area*area));
    float visible = transmission(p,u);
    float3 sand = float3(.14,.48,.39)*(.45+.4*field(float3(bed*4,1)));
    float3 base = sand*(.36+visible*mix(1.f,focus,u[3].y));
    float3 deep = float3(.006,.095,.14);
    base = mix(base,deep,1-exp(-.09*dist));
    float3 glint = sunlight*(4*powr(saturate(dot(r,u[1].xyz)),460.f)*visible);
    return mix(base,bounce,fresnel)+glint;
}

float3 air(float3 eye, float3 d, float dist, float3 rgb, Params u) {
    float ds = min(dist,95.f)/16;
    float tr = 1;
    float3 scatter = 0;
    float phase = powr(saturate(dot(d,u[1].xyz)),12.f);
    for (int i=0; i<16; ++i) {
        float3 p = eye+d*((i+.5)*ds);
        float fog = .012*u[2].y*exp(-.16*max(0.f,p.y));
        float plume = 0;
        if (u[2].z>0) {
            float3 q = p-float3(-10+.4*p.y,0,26);
            float shape = exp(-dot(q.xz,q.xz)/(2+.8*p.y)-.14*p.y);
            plume = u[2].z*shape*field(q*.8-float3(0,1,0)*u[0].z);
        }
        float opacity = 1-exp(-(fog+plume)*ds);
        float3 light = float3(.23,.38,.60)+sunlight*(.35+phase)*transmission(p,u)*u[2].w;
        scatter += tr*opacity*light*(1-.82*plume/max(fog+plume,.00001f));
        tr *= 1-opacity;
    }
    return rgb*tr+scatter;
}

kernel void traceScene(texture2d<half,access::write> hdr [[texture(0)]],
                       texture2d<half,access::write> bright [[texture(1)]],
                       constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float pixel = 2*u[0].w/u[0].y;
    float2 xy = (float2(p)+.5-u[0].xy*.5)*float2(pixel,-pixel);
    float3 eye = float3(0,u[1].w,0);
    float3 d = normalize(float3(xy,1));
    float dist = eye.y/max(.001f,-d.y);
    float3 rgb = sky(eye,d,u);
    if (d.y<-.001) {
        float3 sum = 0;
        for (int i=0;i<4;++i) {
            float2 offset = float2((i*3+1)%4,i)-1.5;
            float3 ray = normalize(float3(xy+offset*(.25*pixel),1));
            float t = eye.y/max(.001f,-ray.y);
            sum += water(eye+ray*t,ray,t,u);
        }
        rgb = mix(rgb,sum*.25,smoothstep(.001f,.028f,-d.y));
    }
    rgb = air(eye,d,dist,rgb,u);
    float2 sun = u[1].xy/max(.001f,u[1].z);
    float2 delta = abs(xy-sun);
    float streak = exp(-delta.y*220-delta.x*7);
    float ghost = exp(-abs(length(xy+.63*sun)-.045)*230);
    float lens = 1-smoothstep(.95f,1.1f,max(abs(sun.x)*u[0].y/u[0].x,abs(sun.y))/u[0].w);
    rgb += sunlight*u[4].y*transmission(eye,u)*lens*(2*streak+.38*ghost);
    for (int i=0; i<48; ++i) {
        float4 drop = u[5+i];
        float2 v = xy-drop.xy;
        float area = drop.z*drop.z, width = area+.35*pixel*pixel;
        rgb += sunlight*(4*u[3].z*drop.w*area/width*exp(-dot(v,v)/width));
    }
    hdr.write(half4(half3(rgb),1),p);
    bright.write(half4(half3(max(rgb-1,0.f)),1),p);
}

kernel void finishScene(texture2d<half,access::read> hdr [[texture(0)]],
                        texture2d<half,access::read> blur [[texture(1)]],
                        texture2d<float,access::write> result [[texture(2)]],
                        constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float3 x = u[4].z*(float3(hdr.read(p).rgb)+u[4].x*float3(blur.read(p).rgb));
    float3 mapped = saturate(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14));
    result.write(float4(pow(mapped,1.f/2.2f),1),p);
}
