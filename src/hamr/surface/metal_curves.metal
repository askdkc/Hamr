// Round hardware curves with diagnostic, Chiang and Huang-inspired first-hit shading.
#include <metal_stdlib>
#include <metal_raytracing>
using namespace metal;
using namespace raytracing;

struct Camera {
    float4 centerHalfY;
    float4 rightHalfX;
    float4 frontDistance;
    uint2 dimensions;
    uint coverageSamples;
    uint cubicBasis;
};

// Original expression of Chiang et al. (CGF 2016), §§3–4 and appendix A,
// plus a separate Huang-inspired elliptical shading approximation (EGSR 2022).
// No Blender, PBRT, or Disney code is embedded. Equation source links: see SurfaceHairBSDF.md.
constant float PI = 3.141592653589793f;
constant float TAU = 6.283185307179586f;
struct Hair {
    float4 sigmaEta;                          // sigma per unit-radius travel, dielectric eta
    float4 roughTiltAspect;                   // longitudinal, azimuthal, radians, aspect
    float4 incidentPower;                     // direction from fibre to light, irradiance
    float4 displayRoll;                       // display exposure, ellipse roll, unused x2
    uint4 flags;                              // 0 preview, 1 Chiang, 2 Huang-inspired; lobe mask; transport mode; sphere rays
};
struct Lobes { float3 r, tt, trt, tail; };

float cos_from_sin(float s) { return sqrt(max(0.0f, 1.0f-s*s)); }
float dielectric_energy(float cosine, float eta) {
    float c = clamp(abs(cosine), 0.0f, 1.0f);
    float st = cos_from_sin(c)/eta;
    if (st >= 1.f) return 1.f;
    float ct = cos_from_sin(st);
    float rs = (c-eta*ct)/max(c+eta*ct, 1e-8f);
    float rp = (eta*c-ct)/max(eta*c+ct, 1e-8f);
    return 0.5f*(rs*rs+rp*rp);
}
float log_i0(float argument) {
    float x = abs(argument);
    if (x > 12.f) {
        float inv = 1.f/x;
        return x-.5f*log(TAU*x)+log(1.f+inv*(.125f+inv*(.0703125f+.0732421875f*inv)));
    }
    float power = x*x*.25f, series=1.f, tensor=1.f;
    for (uint k=1; k<=16; ++k) {
        tensor *= power / float(k*k);
        series += tensor;
    }
    return log(series);
}
float longitudinal_density(float thetaI, float thetaO, float variance) {
    float k = 1.f/max(.002f, variance);
    float a = max(0.f, cos(thetaI)*abs(cos(thetaO)))*k;
    float b = sin(thetaI)*sin(thetaO)*k;
    // 2 sinh(k) = exp(k) * (1-exp(-2k)); this avoids overflow at low roughness.
    float normalization = k+log(max(1e-7f, 1.f-exp(-2.f*k)))-log(k);
    return exp(log_i0(a)-b-normalization);
}
float angular_logistic(float angle, float scale) {
    float wrapped = abs(angle-TAU*floor((angle+PI)/TAU));
    float a = exp(-wrapped/scale);
    float end = exp(-PI/scale);
    return a / (scale*(1.f+a)*(1.f+a)) * (1.f+end)/max(1e-7f,1.f-end);
}
float phi_delta(float3 i, float3 o, float3 t) {
    float3 a=i-dot(i,t)*t, b=o-dot(o,t)*t;
    if (dot(a,a)*dot(b,b) < 1e-10f) return 0.f;
    return atan2(dot(cross(b,a),t),dot(a,b));
}
float3 fallback_side(float3 t) {
    return normalize(cross(t, abs(t.y)<.85f ? float3(0,1,0) : float3(1,0,0)));
}
float unit_ggx_density(float3 i,float3 o,float3 n,float3 t,float a,float b) {
    float ni=dot(n,i), no=dot(n,o);
    if (min(ni,no)<=1e-5f || length_squared(i+o)<1e-7f) return 0.f;
    float3 u=normalize(t-dot(t,n)*n), v=cross(n,u), h=normalize(i+o);
    float nh=dot(n,h);
    if (nh<=0.f) return 0.f;
    float qq=pow(dot(h,u)/a,2.f)+pow(dot(h,v)/b,2.f)+nh*nh;
    float d=1.f/(PI*a*b*qq*qq);
    float li=.5f*(sqrt(1.f+(pow(a*dot(i,u),2.f)+pow(b*dot(i,v),2.f))/(ni*ni))-1.f);
    float lo=.5f*(sqrt(1.f+(pow(a*dot(o,u),2.f)+pow(b*dot(o,v),2.f))/(no*no))-1.f);
    return d/(4.f*no*(1.f+li+lo)); // directional density, Fresnel energy handled separately
}
Lobes fibre_scatter(float3 i, float3 o, float3 t, float3 radial, float h, constant Hair& hair) {
    float thetaO = asin(clamp(dot(o,t),-.9999f,.9999f));
    float thetaI = asin(clamp(dot(i,t),-.9999f,.9999f));
    float scale = hair.roughTiltAspect.z;
    float eta = hair.sigmaEta.w;
    float gO = asin(clamp(h,-.999f,.999f)), co = cos(thetaO);
    float st = sin(thetaO)/eta;
    float etaPrime = sqrt(max(.001f,eta*eta-sin(thetaO)*sin(thetaO)))/co;
    float gT = asin(clamp(h/etaPrime,-.999f,.999f));
    float phi = phi_delta(i,o,t);
    float chord = 2.f*cos(gT)/max(.01f,cos_from_sin(st));
    float3 ellipseNormal=radial;
    if (hair.flags.x==2) {
        // An ellipse is evaluated in the cuticle frame. The hardware intersection is still round.
        float3 u=fallback_side(t), v=cross(t,u);
        float roll=hair.displayRoll.y, minor=hair.roughTiltAspect.w;
        float3 major=u*cos(roll)+v*sin(roll), axis=cross(t,major);
        float x=dot(radial,major), y=dot(radial,axis);
        ellipseNormal=normalize(major*x+axis*(y/(minor*minor)));
        float vx=dot(o,major), vy=dot(o,axis);
        chord *= sqrt((vx*vx+vy*vy+.00001f)/(vx*vx+vy*vy/(minor*minor)+.00001f));
    }
    float reflectance=dielectric_energy(cos(gO)*co,eta);
    float3 tr=exp(-hair.sigmaEta.xyz*chord);
    float3 f=reflectance*tr;
    float3 a0=float3(reflectance);
    float3 a1=pow(1.f-reflectance,2.f)*tr;
    float3 a2=a1*f;
    float3 an=a2*f/max(float3(1e-6f),1.f-f);

    float bm=hair.roughTiltAspect.x, bn=hair.roughTiltAspect.y;
    float vm = pow(.726f*bm+.812f*bm*bm+3.7f*pow(bm,20.f),2.f);
    float sn = max(.008f, sqrt(PI/8.f)*(.265f*bn+1.194f*bn*bn+5.372f*pow(bn,22.f)));
    float n0=angular_logistic(phi+2.f*gO,sn);
    float n1=angular_logistic(phi-(2.f*gT-2.f*gO+PI),sn);
    float n2=angular_logistic(phi-(4.f*gT-2.f*gO+TAU),sn);
    float dr = longitudinal_density(thetaI,thetaO-2.f*scale,vm)*n0;
    if (hair.flags.x==2) {
        // Coupled (non-separable) tilted GGX reflection, not the full published Huang integral.
        float3 n=normalize(cos(scale)*ellipseNormal+sin(scale)*t);
        float coupled=unit_ggx_density(i,o,n,t,max(.035f,bm*bm),max(.035f,bn*bn));
        dr=.22f*dr+.78f*coupled;
    }
    return Lobes {
        a0*dr,
        a1*longitudinal_density(thetaI,thetaO+scale,.25f*vm)*n1,
        a2*longitudinal_density(thetaI,thetaO+4.f*scale,4.f*vm)*n2,
        an*longitudinal_density(thetaI,thetaO,4.f*vm)/TAU,
    };
}
float3 lobe_sum(Lobes lobes, uint mask) {
    return ((mask&1u)?lobes.r:float3(0)) + ((mask&2u)?lobes.tt:float3(0)) +
           ((mask&4u)?lobes.trt:float3(0)) + ((mask&8u)?lobes.tail:float3(0));
}
float3 encode_srgb(float3 x) {
    x=clamp(x,0.f,1.f);
    return select(1.055f*pow(x,float3(1.f/2.4f))-.055f,12.92f*x,x<=.0031308f);
}

struct Fibre { float3 center, tangent; float radius; };

Fibre curve_at(uint primitive, float parameter, const device packed_float3* points,
               const device uint* starts, const device float* radii, uint basis) {
    uint start = starts[primitive];
    float u = clamp(parameter,0.f,1.f);
    float3 center,tangent;
    float fibreRadius;
    if (basis != 0u) {
        // Evaluate the same uniform Catmull-Rom basis as the hardware,
        // including radius and the analytic derivative at the intersection.
        float4 v0=float4(float3(points[start]),radii[start]);
        float4 v1=float4(float3(points[start+1]),radii[start+1]);
        float4 v2=float4(float3(points[start+2]),radii[start+2]);
        float4 v3=float4(float3(points[start+3]),radii[start+3]);
        float4 t0=.5f*(v2-v0), t1=.5f*(v3-v1), d=v2-v1;
        float4 cubic=t0+t1-2.f*d, quadratic=3.f*d-2.f*t0-t1;
        float4 pos=v1+u*(t0+u*(quadratic+u*cubic));
        float3 derivative=(t0+u*(2.f*quadratic+3.f*u*cubic)).xyz;
        center=pos.xyz;
        tangent=normalize(length_squared(derivative)>1e-18f ? derivative : d.xyz);
        fibreRadius=max(1e-8f,pos.w);
    } else {
        float3 a=float3(points[start]), b=float3(points[start+1]);
        center=mix(a,b,u);
        tangent=normalize(b-a);
        fibreRadius=max(1e-8f,mix(radii[start],radii[start+1],u));
    }
    return Fibre{center,tangent,fibreRadius};
}

float3 shade(Fibre g,float3 at,float3 i,float3 o,constant Hair& hair,uint mask) {
    float3 d=at-g.center, t=g.tangent, side=cross(t,o);
    side=length_squared(side)>1e-8f ? normalize(side) : fallback_side(t);
    float h=clamp(dot(d,side)/g.radius,-.999f,.999f);
    float3 n=d-dot(d,t)*t;
    n=length_squared(n)>1e-16f ? normalize(n) : side;
    return lobe_sum(fibre_scatter(i,o,t,n,h,hair),mask);
}

using CurveHit = intersection_result<curve_data>;

CurveHit next_fibre(thread intersector<curve_data>& it, primitive_acceleration_structure scene,
                   float3 p,float3 w,uint id,float radius,const device uint* ids,float extent) {
    float epsilon=max(1e-6f,radius*.005f);
    auto hit=it.intersect(ray(p,w,epsilon,extent),scene);
    for (uint j=0;j<5u && hit.type==intersection_type::curve &&
         ids[hit.primitive_id]==id && hit.distance<5.f*radius;++j) {
        hit=it.intersect(ray(p,w,hit.distance+epsilon,extent),scene);
    }
    return hit;
}

// Independent, repeatable paths. Keep the same samples through a shot for
// the same pixel, subpixel and strand. No frame-dependent reseeding.
float random_unit(thread uint& state) {
    state = state * 747796405u + 2891336453u;
    uint v = ((state >> ((state >> 28u) + 4u)) ^ state) * 277803737u;
    return (float(((v >> 22u) ^ v) >> 9u) + .5f) * (1.f / 8388608.f);
}

// Power-cosine proposals around forward transmission and reflection, plus
// a uniform sphere for full support. Evaluate the mixture PDF in sr^-1.
float3 sample_fibre(Fibre g, float3 at, float3 wo, float roughness,
                    thread uint& rng, thread float& pdf) {
    float3 radial=at-g.center;
    radial-=dot(radial,g.tangent)*g.tangent;
    float3 n=length_squared(radial)>1e-18f ? normalize(radial) : fallback_side(g.tangent);
    float3 forward=-wo, specular=reflect(forward,n);
    float power=clamp(1.f/(roughness*roughness),1.f,64.f);
    float choose=random_unit(rng), u=random_unit(rng), phi=TAU*random_unit(rng);
    float3 axis=choose<.6f ? forward : specular;
    float3 x=fallback_side(axis), y=cross(axis,x);
    float z=choose<.2f ? (2.f*u-1.f) : pow(u,1.f/(1.f+power));
    float3 wi=normalize(z*axis+cos_from_sin(z)*(cos(phi)*x+sin(phi)*y));
    pdf=.2f/(4.f*PI)+.4f*(power+1.f)/TAU*
        (pow(max(0.f,dot(wi,forward)),power)+pow(max(0.f,dot(wi,specular)),power));
    return wi;
}

kernel void astrally_curve_rt(
    primitive_acceleration_structure scene [[buffer(0)]],
    const device packed_float3* points [[buffer(1)]],
    const device uint* starts [[buffer(2)]],
    const device uint* strandIDs [[buffer(3)]],
    device uchar4* rgba [[buffer(4)]],
    device uint* hitIDs [[buffer(5)]],
    constant Camera& cam [[buffer(6)]],
    const device float* radii [[buffer(7)]],
    constant Hair& hair [[buffer(8)]],
    device float4* hdr [[buffer(9)]],
    uint2 p [[thread_position_in_grid]]
) {
    if (any(p >= cam.dimensions)) return;
    uint pixel = p.y * cam.dimensions.x + p.x;
    float3 front = cam.frontDistance.xyz;
    intersector<curve_data> tester;
    tester.assume_geometry_type(geometry_type::curve);
    tester.assume_curve_type(curve_type::round);
    if (cam.cubicBasis != 0u) {
        tester.assume_curve_basis(curve_basis::catmull_rom);
        tester.assume_curve_control_point_count(4);
    } else {
        tester.assume_curve_basis(curve_basis::linear);
        tester.assume_curve_control_point_count(2);
    }
    uint axis = cam.coverageSamples == 16 ? 4u : (cam.coverageSamples == 4 ? 2u : 1u);
    float3 accumulated = 0.f;
    uint coverage = 0u;
    uint frontHit = 0xffffffffu;
    float closest = 1e30f;
    for (uint y=0; y<axis; ++y) for (uint x=0; x<axis; ++x) {
        float2 offset = (float2(x,y) + .5f) / float(axis);
        float2 screen = (float2(p) + offset) / float2(cam.dimensions) * 2.0 - 1.0;
        float3 origin = cam.centerHalfY.xyz + front * cam.frontDistance.w
            + cam.rightHalfX.xyz * (screen.x * cam.rightHalfX.w)
            + float3(0.0, -screen.y * cam.centerHalfY.w, 0.0);
        ray r(origin, -front, 0.0, cam.frontDistance.w * 2.0 + 1.0);
        auto result = tester.intersect(r, scene);
        if (result.type != intersection_type::curve) {
            if (hair.flags.x==0u) accumulated += float3(17,22,35) / 255.f;
            continue;
        }

        uint primitive = result.primitive_id;
        Fibre g = curve_at(primitive,result.curve_parameter,points,starts,radii,cam.cubicBasis);
        float3 center=g.center, tangent=g.tangent;
        float3 radial = origin - front * result.distance - center;
        float3 normal = length_squared(radial) > 1e-12 ? normalize(radial) : front;
        coverage += 1u;
        if (hair.flags.x!=0u) {
            float3 wi=hair.incidentPower.xyz, at=origin-front*result.distance;
            uint mask=hair.flags.y, mode=hair.flags.z, count=hair.flags.w;
            float3 light=shade(g,at,wi,front,hair,mask);
            if (mode!=0u && hair.incidentPower.w>0.f) {
                float extent=cam.frontDistance.w*2.f+1.f;
                uint id=strandIDs[primitive];
                auto hit=next_fibre(tester,scene,at,wi,id,g.radius,strandIDs,extent);
                if (hit.type==intersection_type::curve) light=float3(0);
                if (mode==2u) {
                    // Equal-solid-angle quadrature, PDF=1/(4*pi), stable per-strand rotation.
                    float3 indirect=0.f;
                    float spin=fract(float(id%4093u)*.61803399f);
                    for (uint k=0;k<count;++k) {
                        float z=1.f-2.f*(float(k)+.5f)/float(count);
                        float az=TAU*fract(float(k)*.61803399f+spin), r=cos_from_sin(z);
                        float3 w=float3(r*cos(az),z,r*sin(az));
                        auto h=next_fibre(tester,scene,at,w,id,g.radius,strandIDs,extent);
                        if (h.type!=intersection_type::curve) continue;
                        uint other=strandIDs[h.primitive_id];
                        if (other==id) continue;
                        Fibre f=curve_at(h.primitive_id,h.curve_parameter,points,starts,radii,cam.cubicBasis);
                        float3 second=at+w*h.distance;
                        auto shadow=next_fibre(tester,scene,second,wi,other,f.radius,strandIDs,extent);
                        if (shadow.type==intersection_type::curve) continue;
                        indirect+=shade(f,second,wi,-w,hair,15u)*shade(g,at,w,front,hair,mask);
                    }
                    light+=indirect*(4.f*PI/float(count));
                }
                if (mode==3u) {
                    float3 indirect=0.f;
                    for (uint k=0;k<count;++k) {
                        uint rng=(pixel*1597334677u)^(id*3812015801u)^
                                 ((x+y*axis)*2798796415u)^(k*2246822519u);
                        Fibre f=g;
                        float3 point=at, wo=front, weight=1.f;
                        uint owner=id;
                        for (uint depth=0;depth<4u;++depth) {
                            float pdf;
                            float3 w=sample_fibre(f,point,wo,hair.roughTiltAspect.x,rng,pdf);
                            auto h=next_fibre(tester,scene,point,w,owner,f.radius,strandIDs,extent);
                            if (h.type!=intersection_type::curve || strandIDs[h.primitive_id]==owner)
                                break;
                            // shade() already returns a directional density.
                            weight*=shade(f,point,w,wo,hair,depth==0u ? mask : 15u)/pdf;
                            if (all(weight==float3(0))) break;
                            owner=strandIDs[h.primitive_id];
                            point+=w*h.distance;
                            wo=-w;
                            f=curve_at(h.primitive_id,h.curve_parameter,points,starts,radii,cam.cubicBasis);
                            auto shadow=next_fibre(tester,scene,point,wi,owner,f.radius,strandIDs,extent);
                            if (shadow.type!=intersection_type::curve)
                                indirect+=weight*shade(f,point,wi,wo,hair,15u);
                        }
                    }
                    light+=indirect/float(count);
                }
            }
            accumulated += light*hair.incidentPower.w;
        } else {
        float3 light = normalize(float3(-.49,.72,.49));
        float3 halfVector = normalize(light+front);
        float scatter = .32 + .55*max(0.f, dot(normal, light));
        float tangentSpec = sqrt(max(0.f, 1.f-pow(dot(tangent, halfVector),2.f)));
        float grain = .84+.16*fract(float(strandIDs[primitive] % 4093u)*.61803399f);
        float3 color = grain * float3(.78,.43,.26)*scatter;
        color += float3(.18,.13,.085)*pow(tangentSpec, 24.f)*max(0.f,dot(normal,light));
        accumulated += clamp(color, 0.f, 1.f);
        }
        if (result.distance < closest) {
            closest = result.distance;
            frontHit = strandIDs[primitive];
        }
    }
    float3 result = accumulated/float(axis*axis);
    if (hair.flags.x!=0u) {
        hdr[pixel]=float4(result,float(coverage)/float(axis*axis));
        result=encode_srgb(result*exp2(hair.displayRoll.x));
    }
    rgba[pixel] = uchar4(uchar3(result*255.f+.5f), uchar(255));
    hitIDs[pixel] = frontHit;
}

// Add the owning guide's new control and the authored rest offset.
// Offsets and parent controls are input buffers; the output drives AS construction directly.
kernel void astrally_follow_guide(
    const device packed_float3* movedGuides [[buffer(0)]],
    const device packed_float3* restOffsets [[buffer(1)]],
    const device uint* parentPoint [[buffer(2)]],
    device packed_float3* output [[buffer(3)]],
    constant uint& count [[buffer(4)]],
    uint point [[thread_position_in_grid]]
) {
    if (point >= count) return;
    output[point] = packed_float3(float3(movedGuides[parentPoint[point]]) + float3(restOffsets[point]));
}


// Equal-solid-angle numerical energy integration of the same density used by the ray shader.
kernel void astrally_bsdf_audit(
    constant Hair& hair [[buffer(0)]],
    device float4* grid [[buffer(1)]],
    uint bin [[thread_position_in_grid]]
) {
    constexpr uint A=256u, L=192u;
    uint u=bin%A, v=(bin/A)%L, view=bin/(A*L);
    if (view>=9u) return;
    float thetaO=(float(view/3u)-1.f)*.45f;
    float h=(float(view%3u)-1.f)*.72f;
    float3 t=float3(0,1,0), o=float3(0,sin(thetaO),cos(thetaO));
    float3 radial=float3(h,0,cos_from_sin(h));
    float mu=(float(v)+.5f)*(2.f/float(L))-1.f;
    float phi=(float(u)+.5f)*(TAU/float(A))-PI;
    float3 i=float3(cos_from_sin(mu)*sin(phi),mu,cos_from_sin(mu)*cos(phi));
    Lobes s=fibre_scatter(i,o,t,radial,h,hair);
    grid[bin]=float4(lobe_sum(s,15u),max(max(s.r.x,s.tt.x),max(s.trt.x,s.tail.x)));
}
