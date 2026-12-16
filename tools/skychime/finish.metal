#include <metal_stdlib>
#pragma clang fp contract(off)
using namespace metal;

// R10 final frames. Keep production rounding and the original BGR / planar 422 layout.
constant uint W = 1920, H = 1080, N = W * H;
struct Params { int shot; float flash; };
float lum(float3 c) { return fma(c.b,.0722f,fma(c.r,.2126f,c.g*.7152f)); }
float peak(float3 c) { return max(c.r,max(c.g,c.b)); }
float soft(float x) { x=saturate(x); return x*x*(3-2*x); }
float3 film(float3 c,float k) { return max(c*k+lum(c)*(1-k),0.f); }

// Refine the hardware quotient before quantization.
float quotient(float a,float b) {
    float inv=fast::divide(1.f,b), q=a*inv;
    q=fma(fma(-q,b,a),inv,q);
    return fma(fma(-q,b,a),inv,q);
}

struct LinearMap {int first,second; float weight; int vectorEnd;};
float4 interpX(const device float4 *row,LinearMap m,uint x){
    float4 a=row[m.first],b=row[m.second];
    float4 result=a*(1-m.weight)+b*m.weight;
    // The last few channels after the final NEON vector use scalar FMA.
    if (int(x)*3+2>=m.vectorEnd) {
        float4 tail=fma(a,float4(1-m.weight),b*m.weight);
        result.xyz=select(result.xyz,tail.xyz,int3(x*3)+int3(0,1,2)>=m.vectorEnd);
    }
    return result;
}
float4 enlarge(const device float4 *src,const device LinearMap *maps,uint i) {
    uint x=i%W;
    LinearMap col=maps[x],row=maps[W+i/W];
    float4 a=interpX(src+row.first,col,x),b=interpX(src+row.second,col,x);
    return fma(a,float4(1-row.weight),b*row.weight);
}
kernel void lighting(const device packed_uchar3 *src, const device float4 *illum,
                     const device float4 *spec, device packed_float3 *base,
                     device packed_float3 *bright, const device float *gammaIn,
                     const device float *radial, const device LinearMap *lightMap, constant Params &args,
                     uint i [[thread_position_in_grid]]) {
    uint x=i%W, y=i/W;
    int shot=args.shot;
    bool duo=shot==13, stage=shot==14, evil=shot==5 || shot==18;
    float u=quotient(x+.5f,W), t=quotient(y+.5f,H);
    uchar3 bgr=src[i];
    float3 original(gammaIn[bgr.z],gammaIn[bgr.y],gammaIn[bgr.x]);
    float l=lum(original), v=peak(original), m=-peak(-original);
    float skin=soft((original.r-original.g)*4)*soft((original.g-.135f)*5)*soft((original.r-original.b)*5);
    float keep=soft(quotient(l-.065f,.36f));
    float3 c=film(original,fma(.078f*(duo?1.45f:1.f)*fma(-.7f,skin,1.f),.5f+.5f*keep,1.f));
    float4 irradiance=enlarge(illum,lightMap,i);
    float a=stage?irradiance.w:0.f, p=0.f;
    if (!stage) {
        c=c*.985f+(c+float3(.08f,.065f,.093f))*irradiance.xyz*.39f;
    } else if (a>.001f) {
        float3 indirect=irradiance.xyz;
        float3 shine=enlarge(spec,lightMap,i).xyz;
        float coverage=a*soft((l+.01f)*16);
        float level=.78f*coverage*.86f;
        float mask=fma(-.56f,soft((l-.36f)*2.45f),1.f);
        indirect*=quotient(1.f,fma(.91f,peak(indirect),1.f));
        shine*=quotient(1.f,fma(.66f,peak(shine),1.f));
        p=lum(shine);
        float strength=.48f*fma(-.53f,skin,1.f);
        float3 bounce=(c*.74f+float3(.037f,.028f,.055f))*indirect;
        c=c*fma(-.162f,level,1.f)+bounce*(strength*level*mask);
        c+=shine*(fma(.094f,l,.019f)*level*mask*fma(-.68f,skin,1.f));
        c+=float3(.008f,.002f,.012f)*(coverage*level);
    }
    float protect=fma(-a,fma(-.58f,soft((v-m)*4.5f),.80f),1.f);
    if (a>.01f) {
        float graze=soft((p-.31f)*2.3f), hi=soft((v-.43f)*2.4f);
        c*=fma(a,fma(.085f,graze,fma(.118f,hi,-.065f)),1.f);
        c+=float3(.04f,.017f,.008f)*(graze*hi*a);
        if (t>.54f) {
            float ankle=soft((t-.545f)*3.33f)*a;
            c*=fma(float3(-.34f,-.30f,-.104f)*ankle,float3(soft((m-.23f)*4)),float3(1));
        }
    }
    float halo=0;
    if (a>.15f && x>15 && x<W-15 && y>17) {
        float dx=clamp((.5f-u)*1.7f,-.9f,.9f), fall=0, band=0;
        for (int d : {2,4,7,12}) {
            uint target=i-d*W+int(dx*d);
            float other=enlarge(illum,lightMap,target).w;
            float gap=saturate(a-other);
            fall+=gap*.25f;
            if (d<=4) band+=gap*.5f;
        }
        float glimmer=saturate(fma(.73f,band,.32f*fall))*a;
        float3 sunlight=u<.5f?float3(1.35f,.65f,.265f):float3(.68f,.82f,1.32f);
        c+=sunlight*(glimmer*.61f*(.47f+saturate(2*l)));
        halo=glimmer*.66f;
    }
    bool companion=(shot==3 && u>.65f)||(shot==4 && u<.32f)||(stage && (u<.15f || u>.85f));
    if (companion && a<.1f) {
        protect*=.43f;
        c*=fma(-.085f,soft((l-.41f)*2.2f),1.f);
    }
    float lamp=soft((m-.73f)*3.8f)*protect;
    float glint=soft((v-.73f)*3.7f)*soft((l-.29f)*2.2f)*protect;
    if (shot==20 && t>.62f) { lamp*=.16f; glint*=.25f; }
    if (shot==12 || evil) { lamp*=.31f; glint*=.25f; }
    float bloom=fma(.65f,lamp,.32f*glint)*fma(-.51f,skin,.95f);
    if (duo) bloom+=radial[i]*1.52f;
    bright[i]=original*bloom+float3(.91f,.71f,.51f)*halo+c*(.085f*a*min(2.f,p));
    base[i]=c*fma(.065f,glint,fma(duo?.36f:.24f,lamp,fma(.053f,l,.973f)));
}

float y2020(float3 c) { return fma(c.b,.0593f,fma(c.r,.2627f,c.g*.678f)); }
float pqCode(float n, const device float *pq) {
    n=clamp(n,0.f,1000.f)*65.536f;
    int k=min(65535,int(n));
    return fma(pq[k+1]-pq[k],n-k,pq[k]);
}
uchar display(float x, const device float *sdr) {
    if (x>.72f) x=.72f+quotient(.28f*(x-.72f),.28f+x-.72f);
    return uchar(sdr[int(saturate(x)*65536)]+.5f);
}
// Each lane grades one pixel. Splitting the fixed-point totals into
// 16-bit low words and 26-bit high words keeps each 32-lane sum in uint.
struct Partial { ulong sum,lum; float peak; uint count; };
ulong groupSum(float value) {
    ulong fixedValue=ulong(rint(value*4294967296.f));
    uint low=simd_sum(uint(fixedValue & 65535ul));
    uint high=simd_sum(uint(fixedValue>>16));
    return (ulong(high)<<16)+low;
}

kernel void grade(const device packed_float3 *base, const device packed_float3 *bright,
                  const device float4 *nearBlur, const device float4 *farBlur,
                  device packed_uchar3 *view, device ushort *hdr, device Partial *totals,
                  const device float *sdr, const device float *pq,
                  const device LinearMap *nearMap,const device LinearMap *farMap,
                  constant Params &args,
                  uint i [[thread_position_in_grid]],ushort lane [[thread_index_in_simdgroup]]) {
    int shot=args.shot;
    float flash=args.flash, scale=shot==13?1.23f:shot==20?.76f:.98f;

        float3 c=base[i], b=bright[i];
        float3 nearValue=enlarge(nearBlur,nearMap,i).xyz;
        float3 farValue=enlarge(farBlur,farMap,i).xyz;
        float3 scatter=(nearValue*.155f+farValue*.09f)*scale;
        c+=scatter*fma(.52f,soft(lum(c)*9),.48f);
        if (shot==13 || shot==3 || shot==4 || shot==14)
            c*=1.f+clamp((lum(c)-.18f)*.28f,-.045f,.085f);
        float3 tone=film(c,1.02f);
        view[i]=uchar3(display(tone.b,sdr),display(tone.g,sdr),display(tone.r,sdr));
        float mask=saturate((lum(b)-.04f)*1.09f);
        float3 s=c*fma(-53.f,flash,170.f)+b*(fma(184.f,mask,235.f)*fma(-.93f,flash,1.f));
        s+=scatter*(90.f*(1.f-flash));
        float3 rgb=fma(float3(.0433131f,.0113623f,.8955953f),float3(s.b),
                   fma(float3(.6274039f,.0690973f,.0163914f),float3(s.r),
                       float3(.329283f,.9195404f,.0880133f)*s.g));
        float pm=peak(rgb);
        if (pm>620) rgb*=quotient(620.f+quotient(355.f*(pm-620.f),pm-620.f+355.f),pm);
        float hi=peak(rgb);
        Partial p={groupSum(hi),groupSum(y2020(rgb)),simd_max(hi),simd_sum(uint(hi>203))};
        if(lane==0)totals[i/32]=p;
        float3 code(pqCode(rgb.r,pq),pqCode(rgb.g,pq),pqCode(rgb.b,pq));
        float Y=y2020(code);
        hdr[i]=ushort(fma(876.f,saturate(Y),64.5f));
        float2 chroma=float2(quotient(code.b-Y,1.8814f),quotient(code.r-Y,1.4746f));
        chroma+=simd_shuffle_xor(chroma,1);
        if(lane&1)return;
        uint k=i/2;
    ushort2 uv=ushort2(fma(float2(448),clamp(chroma,-1.f,1.f),float2(512.5f)));
    hdr[N+k]=uv.x;
    hdr[N+N/2+k]=uv.y;
}

// Shared layout with tiles.hpp.
struct Triangle {
    float ax,ay,az,bz,cz,xx,yy,zz,tt,u,v,sign;
    int left,right,top,bottom;
};
// GPU bins can arrive in any order. Use the source ID as a secondary depth
// key. On an unusually crowded tile scan all triangles rather than drop one.
constant uint MaxPerTile=32;
constant uint TriangleCount=164*103*2;
kernel void clearTiles(device uint *counts,uint i [[thread_position_in_grid]]) {
    counts[i]=0;
}
float3 gridPoint(const device packed_float3 *points,int2 grid) {
    int2 p=clamp(grid,int2(0),int2(140,79));
    float3 v=points[p.y*141+p.x];
    if(any(p!=grid)){
        int2 q=clamp(grid,int2(1),int2(139,78));
        float3 other=points[q.y*141+q.x];
        int2 d=abs(grid-p);
        v.xy=fma(v.xy-other.xy,float2(d.x+d.y),v.xy);
    }
    v.x=quotient(v.x*1920,1920);
    v.y=quotient(v.y*1080,1080);
    return v;
}
kernel void scatterGrid(const device packed_float3 *points,device Triangle *triangles,
                        device atomic_uint *counts,device uint *indices,
                        uint id [[thread_position_in_grid]]){
    int direction=(id&1)?-1:1;
    int2 cell=int2((id/2)%164,(id/2)/164)-12+int(id&1);
    float3 a=gridPoint(points,cell);
    float3 b=gridPoint(points,cell+int2(direction,0));
    float3 c=gridPoint(points,cell+int2(0,direction));
    float2 m=b.xy-a.xy,n=c.xy-a.xy;
    float det=fma(m.x,n.y,-n.x*m.y);
    int2 lo=max(int2(0),int2(floor(min(a.xy,min(b.xy,c.xy)))));
    int2 hi=min(int2(W-1,H-1),int2(ceil(max(a.xy,max(b.xy,c.xy)))));
    if(det<.0001f || any(lo>hi)){
        triangles[id].left=W;
        return;
    }
    triangles[id]=Triangle{a.x,a.y,a.z,b.z,c.z,quotient(m.x,det),quotient(m.y,det),
        quotient(n.x,det),quotient(n.y,det),float(cell.x),float(cell.y),float(direction),
        lo.x,hi.x,lo.y,hi.y};
    for(int y=lo.y/8;y<=hi.y/8;y++) for(int x=lo.x/8;x<=hi.x/8;x++) {
        uint tile=y*(W/8)+x;
        uint pos=atomic_fetch_add_explicit(&counts[tile],1u,memory_order_relaxed);
        if(pos<MaxPerTile)indices[tile*MaxPerTile+pos]=id;
    }
}
int reflect101(int x,int size) {
    int n=abs(x);
    if(n>=2*size-2)n%=2*size-2;
    return min(n,2*size-2-n);
}
// Match OpenCV 5.1's Apple silicon FP16 cubic interpolation, with FP32
// coordinates and mask interpolation. All colour operations round to half.
half4 cubic(half a) {
    half b=1.h-a;
    half w0=-.75h*(a*(b*b)), w3=-.75h*((a*a)*b);
    half w1=fma(a*a,fma(1.25h,a,-2.25h),1.h);
    return half4(w0,w1,1.h-w0-w1-w3,w3);
}
kernel void project(const device Triangle *triangles, const device uint *starts,
                    const device uint *indices, const device packed_uchar3 *art,
                    const device uchar *mask,
                    device packed_uchar3 *image, constant int &signedWidth,
                    uint n [[thread_position_in_grid]]) {
    // A SIMD group processes four adjacent rows of one tile.
    uint tile=n/64;
    int x=(tile%(W/8))*8+n%8, y=(tile/(W/8))*8+(n/8)%8;
    n=y*W+x;
    float depth=999;
    float2 uv=-10;
    uint start=tile*MaxPerTile;
    uint count=starts[tile];
    bool overflow=count>MaxPerTile;
    uint winner=0;
    for (uint j=0; j<(overflow?TriangleCount:count); ++j) {
        uint id=overflow?j:indices[start+j];
        const device Triangle &a=triangles[id];
        if (x<a.left || x>a.right || y<a.top || y>a.bottom) continue;
        float f=x+.5f-a.ax, g=y+.5f-a.ay;
        float r=fma(f,a.tt,-g*a.zz), s=fma(g,a.xx,-f*a.yy), l=1-r-s;
        if (min(l,min(r,s))<-.00003f) continue;
        float z=quotient(1,quotient(l,a.az)+quotient(r,a.bz)+quotient(s,a.cz));
        if (depth<z || (depth==z && id<winner)) continue;
        winner=id;
        depth=z;
        uv.x=quotient((a.u+quotient(a.sign*r*z,a.bz))*1672,140)-.5f;
        uv.y=quotient((a.v+quotient(a.sign*s*z,a.cz))*941,79)-.5f;
    }
    int2 p=int2(floor(uv));
    float2 frac=uv-float2(p);
    int4 xs,ys;
    int stride=abs(signedWidth);
    if (p.x>0 && p.y>0 && p.x<stride-2 && p.y<939) {
        xs=p.x+int4(-1,0,1,2);
        ys=(p.y+int4(-1,0,1,2))*stride;
    } else
    for (int i=0;i<4;i++) {
        xs[i]=reflect101(p.x+i-1,stride);
        ys[i]=reflect101(p.y+i-1,941)*stride;
    }
    int alpha=255;
    if (signedWidth<0) {
        if (depth>900) return;
        float a=mask[ys.y+xs.y], b=mask[ys.y+xs.z], c=mask[ys.z+xs.y], d=mask[ys.z+xs.z];
        float top=fma(frac.x,b-a,a), bottom=fma(frac.x,d-c,c);
        alpha=int(rint(fma(frac.y,bottom-top,top)));
        if (!alpha) return;
    }
    half4 wx=cubic(half(frac.x)), wy=cubic(half(frac.y));
    half3 sum=0;
    #pragma unroll
    for (int j=0;j<4;j++) {
        half3 row=0;
        #pragma unroll
        for (int i=0;i<4;i++)
            row=fma(half3(uchar3(art[ys[j]+xs[i]])),half3(wx[i]),row);
        sum=fma(row,half3(wy[j]),sum);
    }
    int3 pixel=clamp(int3(rint(sum)),0,255);
    if (alpha<255) pixel=(int3(image[n])*(255-alpha)+pixel*alpha+127)/255;
    image[n]=uchar3(pixel);
}
