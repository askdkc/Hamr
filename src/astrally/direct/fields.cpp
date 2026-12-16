// Orthographic, two-sided z buffer from evaluated Blender triangles.
#include <algorithm>
#include <cmath>
#include <cstdint>
using namespace std;
struct P {float x,y,z;};
struct Hit {float u,v,z; int face;};
struct Motion {float x,y; int valid;};

extern "C" void raster(int w,int h,int count,const P *verts,const int *faces,
                       const int *owner,Hit *hits,int *ids) {
    for(int k=0;k<count;k++) {
        const int *f=faces+3*k;
        P a=verts[f[0]],b=verts[f[1]],c=verts[f[2]];
        float dx=b.x-a.x,dy=b.y-a.y,ex=c.x-a.x,ey=c.y-a.y;
        float d=dx*ey-ex*dy;
        if(abs(d)<1e-7f) continue;
        int l=clamp(floor(min({a.x,b.x,c.x})),0.f,float(w));
        int r=clamp(ceil(max({a.x,b.x,c.x})),0.f,float(w));
        int t=clamp(floor(min({a.y,b.y,c.y})),0.f,float(h));
        int end=clamp(ceil(max({a.y,b.y,c.y})),0.f,float(h));
        for(int y=t;y<end;y++)for(int x=l;x<r;x++) {
            float px=x+.5f-a.x,py=y+.5f-a.y;
            float u=(px*ey-py*ex)/d, v=(dx*py-dy*px)/d;
            if(min({u,v,1-u-v})<-1e-6f) continue;
            int i=y*w+x;
            float z=a.z+u*(b.z-a.z)+v*(c.z-a.z);
            if(!ids[i]||hits[i].z>z) {
                hits[i]={u,v,z,k};
                ids[i]=owner[k];
            }
        }
    }
}

extern "C" void flow(int w,int h,const Hit *here,const int *ids,
                     const int *faces,const P *verts,const Hit *other,
                     const int *there,Motion *out) {
    for(int i=0;i<w*h;i++) {
        if(!ids[i]) continue;
        auto [u,v,depth,k]=here[i];
        const int *f=faces+3*k;
        P a=verts[f[0]],b=verts[f[1]],c=verts[f[2]];
        float x=a.x+u*(b.x-a.x)+v*(c.x-a.x);
        float y=a.y+u*(b.y-a.y)+v*(c.y-a.y);
        float z=a.z+u*(b.z-a.z)+v*(c.z-a.z);
        if(!(x>=0&&x<w&&y>=0&&y<h)) continue;
        int j=int(y)*w+int(x);
        out[i]={x-(i%w+.5f),y-(i/w+.5f),there[j]==ids[i]&&abs(other[j].z-z)<.003f};
    }
}
