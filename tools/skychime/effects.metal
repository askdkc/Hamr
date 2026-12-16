struct Glow {
    float x,y,inverse,amount,b,g,r;
    int cross;
};

struct Emitter {
    float x,y,vx,vy,sineX,sineY,scale,radius;
    float b,g,r,amount,dim;
    int kind,cross;
};
struct Motion {int marker,shot;float time,wash,fade;};
constant uint words=72, tileStride=2305;

kernel void clearParticles(device uint *bits,uint i [[thread_position_in_grid]]){bits[i]=0;}
kernel void emit(const device Emitter *source,const device packed_float3 *grid,
                 device Glow *glows,device atomic_uint *bits,constant Motion &m,
                 uint i [[thread_position_in_grid]]){
    Emitter e=source[i];
    float2 p(e.x,e.y);
    if(e.kind==1){
        p=fma(float2(e.vx,e.vy),float2(m.time),p);
        p=fma(float2(e.sineX,e.sineY),float2(27,12),p);
        p=fmod(p,float2(2650,1420))-float2(325,170);
        if((m.shot==13||m.shot==3||m.shot==4||m.shot==15||m.shot==16||m.shot==18)
            && p.y<730 && p.x>252 && p.x<1580)e.amount=e.dim;
    }else if(e.kind==2){
        float2 origin=0;
        if(m.marker>=0){
            float2 xy=float3(grid[m.marker]).xy*1920.f;
            origin=float2(quotient(xy.x,1920.f),quotient(xy.y,1920.f));
        }
        p=fma(float2(e.vx,e.vy),float2(e.scale),origin);
    }
    if(e.amount<.002f)return;
    int2 lo=max(int2(0),int2(p-e.radius));
    int2 hi=min(int2(W,H),int2(p+e.radius+1));
    if(any(lo>=hi))return;
    glows[i]=Glow{p.x,p.y,quotient(1.f,e.radius),e.amount,e.b,e.g,e.r,e.cross};
    // One bit per draw ID. Atomic arrival order cannot change compositing order.
    for(int y=lo.y/32;y<=(hi.y-1)/32;y++)for(int x=lo.x/32;x<=(hi.x-1)/32;x++)
        atomic_fetch_or_explicit(bits+(y*60+x)*words+i/32,1u<<(i%32),memory_order_relaxed);
}
kernel void orderParticles(const device uint *bits,device ushort *ids,constant int &count,
                           uint tile [[thread_position_in_grid]]){
    device ushort *out=ids+tile*tileStride;
    uint n=0;
    for(uint w=0;w<(count+31)/32;w++){
        uint flags=bits[tile*words+w];
        while(flags){
            out[++n]=ushort(w*32+ctz(flags));
            flags&=flags-1;
        }
    }
    out[0]=ushort(n);
}
kernel void particles(device packed_uchar3 *image,const device Glow *glows,
                      const device ushort *indices,
                      constant Motion &m,uint n [[thread_position_in_grid]]) {
    uint x=n%W,y=n/W, tile=(y/32)*(W/32)+x/32;
    uchar3 pixel=image[n];
    indices+=tile*tileStride;
    for(uint k=1;k<=indices[0];k++){
        Glow g=glows[indices[k]];
        float u=abs(x-g.x)*g.inverse,v=abs(y-g.y)*g.inverse;
        float f=max(0.f,fma(-v,v,fma(-u,u,1.f)));
        f=f*f*f;
        if(g.cross)f*=max(0.f,fma(-28.f*u,v,1-16*min(u,v)));
        float a=min(1.f,f*g.amount);
        float3 tint=float3(g.b,g.g,g.r);
        pixel=uchar3(float3(pixel)+fma((255.f-float3(pixel))*tint,float3(a),float3(.48f)));
    }
    float3 c=float3(pixel);
    float3 value=m.fade*fma(255.f-c,float3(m.wash),c);
    image[n]=uchar3(min(255.f,floor(value)+select(float3(0),float3(1),fract(value)>=.5f)));
}

struct TitleParams { float amount; int mode; };
kernel void caption(device packed_uchar3 *image,const device uchar4 *text,
                    const device float *shade,constant TitleParams &params,
                    uint i [[thread_position_in_grid]]) {
    float a=params.amount;
    float s=params.mode?shade[i]:0;
    uchar4 label=text[i];
    if(!label.w && s==0)return;
    float alpha=quotient(label.w*a,255.f);
    float3 col=fma(float3(uchar3(image[i])),float3(fma(-s,a,1.f)),float3(47,18,18)*s*a);
    float3 delta=(float3(label.xyz)-col)*alpha;
    // The source adds 0.5 in double precision. Resolve exact half-way
    // boundaries with the error of the float sum before truncation.
    float3 sum=col+delta;
    float3 z=sum-col;
    float3 err=(col-(sum-z))+(delta-z);
    float3 floorSum=floor(sum);
    bool3 up=(sum-floorSum>.5f)|((sum-floorSum==.5f)&(err>=0));
    image[i]=uchar3(clamp(floorSum+select(float3(0),float3(1),up),0.f,255.f));
}

// Source-space morphs are evaluated before perspective projection. Every
// texel has at most one offset, including where mouth and eye regions overlap.
kernel void morphCel(device packed_uchar3 *cel,const device uint2 *track,
                     uint i [[thread_position_in_grid]]){
    uint2 key=track[i];
    int3 value=int3((uint3(key.y)>>uint3(0,9,18))&511u)-255;
    cel[key.x]=uchar3(int3(uchar3(cel[key.x]))+value);
}
