// OpenCV 5.1 float image paths on arm64. Keep the reduction and FMA order,
// including the special 5-tap alpha filter and the scalar tail in resize.
struct Filter {
    int width, height, radius;
    float cap;
    float taps[49];
};

kernel void unpackLight(const device packed_half3 *rgb,const device half4 *rgba,
                        device float4 *out,constant Filter &f,uint i [[thread_position_in_grid]]) {
    float alpha=f.width==960?float(rgba[i].w):0;
    out[i]=float4(clamp(float3(half3(rgb[i])),0.f,f.cap),alpha);
}

kernel void horizontal(const device float4 *src,device float4 *dst,constant Filter &f,
                       uint i [[thread_position_in_grid]]) {
    // Process four consecutive outputs. Slide the input window one pixel
    // per tap, without changing the order of any pixel's multiply-adds.
    i*=4;
    int x=i%f.width;
    const device float4 *row=src+i-x;
    int start=x-f.radius;
    float4 a=row[abs(start)],b=row[abs(start+1)],c=row[abs(start+2)];
    float4 sums[4]={float4(0),float4(0),float4(0),float4(0)};
    if(f.radius==2){
        for(int j=0;j<4;j++){
            int t=x+j;
            float4 s1=row[reflect101(t-1,f.width)]+row[reflect101(t+1,f.width)];
            float4 s2=row[reflect101(t-2,f.width)]+row[reflect101(t+2,f.width)];
            sums[j]=fma(s2,float4(f.taps[4]),fma(src[i+j],float4(f.taps[2]),s1*f.taps[3]));
        }
    }else{
        for (int k=0;k<=2*f.radius;k++){
            int p=start+k+3;
            float4 d=row[min(abs(p),2*f.width-2-p)];
            float4 t=f.taps[k];
            sums[0]=fma(a,t,sums[0]);
            sums[1]=fma(b,t,sums[1]);
            sums[2]=fma(c,t,sums[2]);
            sums[3]=fma(d,t,sums[3]);
            a=b;b=c;c=d;
        }
    }
    for(int j=0;j<4;j++)dst[i+j]=sums[j];
}
kernel void vertical(const device float4 *src,device float4 *dst,constant Filter &f,
                     uint i [[thread_position_in_grid]]) {
    int x=i%f.width,y=2*(i/f.width);
    const device float4 *col=src+x;
    float4 a=col[y*f.width],b=col[(y+1)*f.width];
    float4 top=a*f.taps[f.radius],bottom=b*f.taps[f.radius];
    for(int k=1;k<=f.radius;k++){
        float4 above=col[abs(y-k)*f.width];
        float4 below=col[min(y+1+k,2*f.height-3-y-k)*f.width];
        float4 t=f.taps[k+f.radius];
        top=fma(above+b,t,top);
        bottom=fma(a+below,t,bottom);
        a=above;b=below;
    }
    dst[y*f.width+x]=top;
    dst[(y+1)*f.width+x]=bottom;
}

// The C14 diffuse and glossy plates have different Gaussian radii.
// Normalize each pass separately to preserve coverage at the silhouette.
kernel void combineLight(const device float4 *filtered,device float4 *dst,
                         constant int &pass,uint i [[thread_position_in_grid]]) {
    float4 a=filtered[i];
    if(pass==4) {dst[i].w=a.w;return;}
    float d=max(a.w,.075f);
    float3 color(quotient(a.x,d),quotient(a.y,d),quotient(a.z,d));
    if(pass==0) dst[i]=float4(color,0);
    if(pass==1) dst[i].xyz+=color*.087f;
    if(pass==2) dst[i]=float4(color*.31f,0);
    if(pass==3) dst[i].xyz+=color*.16f;
}

// R10 uses only 3x3 and 10x10 box averages. Preserve the four-tap
// addition groups used by the CPU. Static strides remove per-tap division.
template<int size>
float3 box(const device packed_float3 *src,uint i) {
    constexpr int width=W/size;
    int base=(i/width)*size*W+(i%width)*size;
    float3 sum=0;
    #pragma unroll
    for(int k=0;k+3<size*size;k+=4){
        float3 part=0;
        #pragma unroll
        for(int n=0;n<4;n++)part+=float3(src[base+(k+n)/size*W+(k+n)%size]);
        sum+=part;
    }
    if (size==3)sum+=float3(src[base+2*W+2]);
    return sum*(size==3?1.f/9.f:.01f);
}
kernel void shrink3(const device packed_float3 *src,device float4 *dst,
                    uint i [[thread_position_in_grid]]){
    dst[i]=float4(box<3>(src,i),0);
}
kernel void shrink10(const device packed_float3 *src,device float4 *dst,
                     uint i [[thread_position_in_grid]]){
    dst[i]=float4(box<10>(src,i),0);
}

kernel void mergeRows(const device Partial *src,device Partial *dst,
                      uint k [[thread_position_in_grid]]) {
    Partial p={0,0,0,0};
    for(uint i=k;i<N/32;i+=270){
        Partial a=src[i];
        p.sum+=a.sum;p.lum+=a.lum;
        p.peak=max(p.peak,a.peak);p.count+=a.count;
    }
    dst[k]=p;
}
float meanValue(ulong total) {
    if(total==0)return 0;
    float guess=float(total)/float(N);
    int shift=max(0,int((as_type<uint>(guess)>>23))-127-23);
    ulong step=ulong(N)<<shift;
    ulong q=total/step,r=total-q*step;
    if(shift==0 && q<(1u<<23))return guess/4294967296.f;
    if(r*2>step || (r*2==step && (q&1))) q++;
    return float(q<<shift)/4294967296.f;
}
kernel void exposure(const device Partial *src,device float4 *report,
                     uint k [[thread_position_in_grid]]) {
    Partial p={0,0,0,0};
    for(uint i=0;i<270;i++){
        Partial a=src[i];
        p.sum+=a.sum;p.lum+=a.lum;
        p.peak=max(p.peak,a.peak);p.count+=a.count;
    }
    report[0]=float4(p.peak,meanValue(p.sum),meanValue(p.lum),quotient(p.count,N));
}
