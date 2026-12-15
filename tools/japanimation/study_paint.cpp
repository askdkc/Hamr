// Dense registered materials on the original key charts. Keep colour and owner
// together even when a second visibility estimate uncovers another hair clump.
#include <algorithm>
#include <cmath>
#include <cstdint>

using namespace std;
struct Pixel { uint8_t c[4]; };
struct UV { float x,y; };
struct Stats { uint64_t hair, reveal, mixed, rejected, clipped, disagreement, absent; double gamma, brightness, dark; };
struct Sample {
    float alpha=0, peak=0, rgb[3]{}, linear[3]{};
    unsigned id=0;
};

static float srgb(float x) {
    return x<=.0031308f ? 12.92f*x : 1.055f*powf(x,1.f/2.4f)-.055f;
}
static Sample sampleKey(int n,const Pixel* tex,const uint32_t* ids,float x,float y,
                        const float* lut,Stats& stats,bool protect) {
    Sample p;
    x=clamp(x,0.f,float(n-1)); y=clamp(y,0.f,float(n-1));
    int ix=int(x),iy=int(y),at[4];float w[4];
    for(int k=0;k<4;k++){
        int i=min(n-1,iy+(k>>1))*n+min(n-1,ix+(k&1));
        at[k]=i;
        w[k]=tex[i].c[3]*(1-abs(x-(ix+(k&1))))*(1-abs(y-(iy+(k>>1))))/255.f;
        if(w[k]>p.peak){p.peak=w[k];p.id=ids[i];}
        p.alpha+=w[k];
    }
    float sum=0;
    for(int k=0;k<4;k++){
        int i=at[k];
        if(!w[k]) continue;
        if(ids[i]!=p.id && protect){++stats.rejected; continue;}
        sum+=w[k];
        for(int c=0;c<3;c++){
            auto v=tex[i].c[c];
            p.rgb[c]+=w[k]*v;
            p.linear[c]+=w[k]*lut[v];
        }
    }
    if(sum>0)for(int c=0;c<3;c++){p.rgb[c]/=sum;p.linear[c]/=sum;}
    return p;
}

extern "C" int study(int n,const Pixel* a,const Pixel* b,const uint32_t* x,const uint32_t* y,
    const UV* left,const UV* right,const float* mix,const uint8_t* hair,
    const float* lut,Pixel* dst,uint32_t* labels,uint8_t* problems,Stats* stats) {
    *stats={};
    for(int i=0;i<n*n;i++){
        int u=i%n,v=i/n;
        if(!isfinite(left[i].x)||!isfinite(left[i].y)||!isfinite(right[i].x)
           ||!isfinite(right[i].y)||!isfinite(mix[i])) return 1;
        auto p=sampleKey(n,a,x,u+left[i].x,v+left[i].y,lut,*stats,true);
        auto q=sampleKey(n,b,y,u+right[i].x,v+right[i].y,lut,*stats,true);
        float t=clamp(mix[i],0.f,1.f), l=p.alpha*t, r=q.alpha*(1-t);
        float covered=l+r;
        dst[i]={};labels[i]=0;problems[i]=0;
        if(covered<.5f/255.f) continue;
        auto primary=l>=r?p:q;
        labels[i]=primary.id;
        dst[i].c[3]=lroundf(clamp(covered*255.f,0.f,255.f));
        bool strand=hair[primary.id];
        if(strand){
            ++stats->hair;
            if(p.id!=q.id && min(l,r)>.005f){
                ++stats->mixed; problems[i]|=1;
                if(l>=r)r=0;else l=0;
            }
            if(min(p.alpha,q.alpha)<.01f && max(p.alpha,q.alpha)>.3f) {
                ++stats->reveal; problems[i]|=2;
            }
        }
        for(int k=0;k<3;k++){
            float original=(p.rgb[k]*l+q.rgb[k]*r)/(l+r);
            float value=strand?srgb((p.linear[k]*l+q.linear[k]*r)/(l+r))*255:original;
            if(strand)stats->gamma+=abs(value-original)/3;
            dst[i].c[k]=lroundf(clamp(value,0.f,255.f));
        }
    }
    return 0;
}
