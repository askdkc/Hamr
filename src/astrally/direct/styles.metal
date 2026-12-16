#include <metal_stdlib>
using namespace metal;

// A calibration mobile built from distance fields in world space.
float2 turn(float2 p, float2 a) {
    return float2(dot(p,a),dot(p,float2(-a.y,a.x)));
}
float ring(float3 p, float radius, float wire) {
    return length(float2(length(p.xy)-radius,p.z))-wire;
}
float2 field(float3 p, float4 spin) {
    float3 a=p;
    a.xz=turn(p.xz,float2(.84,.542586));
    float3 b=p;
    b.xy=turn(p.xy,spin.xy);
    b.yz=turn(b.yz,float2(.55,.835165));
    float2 hit=float2(min(ring(a,1.12,.033),ring(b,.88,.043)),1);
    float3 c=p;
    c.xz=turn(p.xz,spin.zw);
    float d=length(c)-.485;
    if (d<hit.x) hit=float2(d,2);
    d=min(length(b-float3(.88,0,0))-.122,length(b+float3(.88,0,0))-.084);
    if(d<hit.x) hit=float2(d,3);
    d=length(a-float3(0,1.12,0))-.074;
    if(d<hit.x) hit=float2(d,1);
    d=length(a.xz)-.009;
    if(a.y>1.12 && d<hit.x) hit=float2(d,1);
    return hit;
}
float3 shade(float3 eye,float3 ray, float4 spin,int look) {
    float3 bg = mix(float3(.006,.014,.042),float3(.045,.16,.21),saturate(.5-ray.y));
    if(look==1) bg=float3(.88,.78,.57);
    if(look==2) bg=float3(.52,.23,.16);
    float t=max(.01f,length(eye)-1.5f);
    float2 hit;
    float3 p;
    for(int i=0;i<96;++i) {
        p=eye+t*ray;
        hit=field(p,spin);
        if(hit.x<.00065) break;
        t+=hit.x;
        if(t>length(eye)+1.6) return bg;
    }
    if(hit.x>.001) return bg;
    float2 e=float2(.00045,0);
    float3 n=normalize(float3(field(p+e.xyy,spin).x-field(p-e.xyy,spin).x,
                              field(p+e.yxy,spin).x-field(p-e.yxy,spin).x,
                              field(p+e.yyx,spin).x-field(p-e.yyx,spin).x));
    float3 l=normalize(float3(-.65,.85,.55));
    float key=saturate(dot(n,l)), edge=1-saturate(dot(n,-ray));
    float3 base=hit.y==1 ? float3(.86,.39,.095) : float3(.02,.38,.45);
    float3 q=p; q.xz=turn(p.xz,spin.zw);
    if(hit.y==2 && abs(q.y+.12*q.x)<.022) base=float3(.99,.59,.18);
    if(hit.y==3) return look==0 ? float3(7,1.9,.45) : float3(.95,.13,.045);
    if(look==1) {
        float hatch=step(.76f,fract(34*(p.x+p.y)+.13*sin(60*p.z)));
        return edge>.75 ? float3(.004,.012,.02) : mix(float3(.01,.03,.06),base,
            (.32+.68*step(.46f,key))*(1-hatch*(1-key)));
    }
    if(look==2) return base*(.32+.26*floor(3*key))+.09*edge;
    float3 r=reflect(ray,n);
    float spec=powr(saturate(dot(r,l)),65.f);
    float strip=smoothstep(.93f,.99f,r.y)*.8+smoothstep(.94f,.99f,r.x);
    return base*(.13+.88*key)+float3(1,.82,.61)*spec*2.6+
        (strip+.68*edge*edge)*float3(.56,.8,1);
}

kernel void traceScene(texture2d<half,access::write> hdr [[texture(0)]],
                       texture2d<half,access::write> bright [[texture(1)]],
                       constant float4* u [[buffer(0)]],uint2 p [[thread_position_in_grid]]) {
    float3 eye=u[1].xyz,f=normalize(-eye),x=normalize(cross(f,float3(0,1,0))),y=cross(x,f);
    float3 col=0;
    for(int i=0;i<4;++i) {
        float2 sub=.25+.5*float2(i%2,i/2);
        float2 uv=(2*(float2(p)+sub)-u[0].xy)*u[0].w/u[0].y;
        col+=.25*shade(eye,normalize(f+x*uv.x-y*uv.y),u[2],int(u[0].z));
    }
    hdr.write(half4(half3(col),1),p);
    bright.write(half4(half3(max(col-1,0.f)),1),p);
}
kernel void finishScene(texture2d<half,access::read> hdr [[texture(0)]],
                        texture2d<half,access::read> glow [[texture(1)]],
                        texture2d<float,access::write> result [[texture(2)]],
                        constant float4* u [[buffer(0)]],uint2 p [[thread_position_in_grid]]) {
    float3 c=float3(hdr.read(p).rgb)+.34*float3(glow.read(p).rgb);
    if(u[0].z==2) c*=.9+.2*fract(sin(dot(float2(p),float2(7.13,19.71)))*4231.39);
    result.write(float4(pow(saturate(c),1.f/2.2f),1),p);
}
