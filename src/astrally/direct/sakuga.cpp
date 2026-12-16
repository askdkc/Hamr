// Project a registered drawing onto shared triangles. All coordinates are
// pixel edges. The bind projection is itself perspective, hence the z ratio.
#include <algorithm>
#include <cmath>
#include <cstdint>

using namespace std;
struct Vertex { double x, y, z; };
struct Sample { float x, y, z, face; };
struct Pixel { uint8_t c[4]; };

extern "C" void draw(int w, int h, int count, int offset, const int* indices,
                     const Vertex* pose, const Vertex* bind, const Pixel* texture,
                     const uint32_t* labels, Pixel* rgba, uint32_t* ids,
                     Sample* hits, float* depth) {
    for (int k = 0; k < count; ++k) {
        auto f = indices + k*3;
        auto a = pose[f[0]], b = pose[f[1]], c = pose[f[2]];
        auto p = bind[f[0]], q = bind[f[1]], r = bind[f[2]];
        double dx = b.x-a.x, dy = b.y-a.y, ex = c.x-a.x, ey = c.y-a.y;
        double det = dx*ey - dy*ex;
        // Derivatives of perspective-correct bind coordinates along the two
        // screen axes. Integrate a subdivided pixel only under minification.
        auto gradient = [&](double da, double db) {
            double P=-(da+db)*p.z/a.z/det, Q=da*q.z/b.z/det, R=db*r.z/c.z/det;
            return Vertex{P*p.x+Q*q.x+R*r.x, P*p.y+Q*q.y+R*r.y, P+Q+R};
        };
        auto gx=gradient(ey,-dy), gy=gradient(-ex,dx);
        int left = clamp(floor(min({a.x,b.x,c.x})),0.,double(w));
        int top = clamp(floor(min({a.y,b.y,c.y})),0.,double(h));
        int right = clamp(ceil(max({a.x,b.x,c.x})),0.,double(w));
        int bottom = clamp(ceil(max({a.y,b.y,c.y})),0.,double(h));
        for (int y=top; y<bottom; ++y) for (int x=left; x<right; ++x) {
            double u = ((x+.5-a.x)*ey - (y+.5-a.y)*ex)/det;
            double v = ((y+.5-a.y)*dx - (x+.5-a.x)*dy)/det;
            if (min({u,v,1-u-v}) < -1e-9) continue;
            double A=(1-u-v)/a.z, B=u/b.z, C=v/c.z;
            double z=1/(A+B+C);
            int i=y*w+x;
            if (depth[i] && depth[i] <= float(z)) continue;
            double inv=1/(A*p.z+B*q.z+C*r.z);
            double s=(A*p.x*p.z+B*q.x*q.z+C*r.x*r.z)*inv-.5;
            double t=(A*p.y*p.z+B*q.y*q.z+C*r.y*r.z)*inv-.5;
            // Axis-aligned box with the projected pixel's second moments.
            // A one-texel box is exactly bilinear. Fractional edge weights
            // vary continuously as the footprint crosses integer sizes.
            auto span = [&](double dx, double dy) {
                return clamp(sqrt(dx*dx+dy*dy)*inv,1.,64.);
            };
            double width=span(gx.x-(s+.5)*gx.z,gy.x-(s+.5)*gy.z);
            double height=span(gx.y-(t+.5)*gx.z,gy.y-(t+.5)*gy.z);
            double x0=s+.5-width*.5, x1=s+.5+width*.5;
            double y0=t+.5-height*.5, y1=t+.5+height*.5;
            if (!(x1>0 && y1>0 && x0<w && y0<h)) continue;
            double alpha=0, color[3]={}, peak=0;
            uint32_t label=0;
            for (int yy=max(0,int(floor(y0)));yy<min(y1,double(h));++yy) {
                double wy=min(y1,yy+1.)-max(y0,double(yy));
                for (int xx=max(0,int(floor(x0)));xx<min(x1,double(w));++xx) {
                    double wx=min(x1,xx+1.)-max(x0,double(xx));
                    int at=yy*w+xx;
                    auto pixel=texture[at];
                    double weight=wx*wy*pixel.c[3];
                    alpha+=weight;
                    for(int ch=0;ch<3;++ch) color[ch]+=weight*pixel.c[ch];
                    if (weight>peak) { peak=weight; label=labels[at]; }
                }
            }
            // Alpha is in byte units. Never assign depth or IDs to rounded zero.
            auto coverage=lround(alpha/(width*height));
            if (!coverage) continue;
            for(int l=0;l<3;++l) rgba[i].c[l]=lround(color[l]/alpha);
            rgba[i].c[3]=coverage;
            ids[i]=label;
            depth[i]=z;
            hits[i]={float(A*z),float(B*z),float(C*z),float(k+offset)};
        }
    }
}

// Union of round-ended segments. Integrate the radial edge over a pixel,
// subtracting the opposite edge for subpixel widths.
extern "C" void ink_mask(int w,int h,int n,const double* xy,double width,uint8_t* mask) {
    double radius=.5*width, pad=radius+.5;
    for (int i=1;i<n;++i) {
        auto a=xy+2*i-2, b=a+2;
        double dx=b[0]-a[0], dy=b[1]-a[1], len=max(1e-20,dx*dx+dy*dy);
        int left=clamp(floor(min(a[0],b[0])-pad),0.,double(w));
        int top=clamp(floor(min(a[1],b[1])-pad),0.,double(h));
        int right=clamp(ceil(max(a[0],b[0])+pad),0.,double(w));
        int bottom=clamp(ceil(max(a[1],b[1])+pad),0.,double(h));
        for (int y=top;y<bottom;++y) for (int x=left;x<right;++x) {
            double u=x+.5-a[0], v=y+.5-a[1];
            double t=clamp((u*dx+v*dy)/len,0.,1.);
            double rx=u-t*dx, ry=v-t*dy;
            double coverage=clamp(pad-sqrt(rx*rx+ry*ry),0.,min(1.,width));
            auto& value=mask[y*w+x];
            value=max(value,uint8_t(lround(255*coverage)));
        }
    }
}

extern "C" void history(int w,int h,const Sample* hits,const Sample* previous,
                        const uint32_t* ids,const uint32_t* prior,const float* oldDepth,
                        float* flow,uint8_t* invalid) {
    for(int i=0;i<w*h;++i) {
        if(!ids[i]) continue;
        auto hit=hits[i];
        auto tri=previous+int(hit.face)*3;
        auto a=tri[0],b=tri[1],c=tri[2];
        float z=a.z*hit.x+b.z*hit.y+c.z*hit.z;
        float x=(a.x*hit.x+b.x*hit.y+c.x*hit.z)/z;
        float y=(a.y*hit.x+b.y*hit.y+c.y*hit.z)/z;
        if(!(x>=0 && x<w && y>=0 && y<h)) continue;
        int j=int(y)*w+int(x);
        if(prior[j]!=ids[i] || abs(oldDepth[j]-z)>.001f) continue;
        flow[2*i]=x-(i%w+.5f);
        flow[2*i+1]=y-(i/w+.5f);
        invalid[i]=0;
    }
}

// Local/global 2D ARAP on the projected material domain. The graph is cut at
// empty cells so adjacent silhouettes do not tether each other through space.
// Uniform edge weights; solve the two global coordinates together by PCG.
#include <complex>
#include <vector>

using V = complex<double>;
struct Edge { int a,b; };
static double dot(const vector<V>& a,const vector<V>& b) {
    double d=0;
    for(size_t i=0;i<a.size();++i) d+=real(conj(a[i])*b[i]);
    return d;
}

extern "C" void arap(int n, int m, const Edge* edges, const V* rest,
                     const V* targets, const double* weights, V* pose) {
    vector<double> diag(weights,weights+n);
    for(int e=0;e<m;++e) {
        ++diag[edges[e].a]; ++diag[edges[e].b];
    }
    vector<V> rot(n), residual(n), p(n), ap(n), y(n);
    for(int step=0;step<16;++step) {
        fill(rot.begin(),rot.end(),V{});
        for(int e=0;e<m;++e) {
            auto [a,b]=edges[e];
            V z=(pose[a]-pose[b])*conj(rest[a]-rest[b]);
            rot[a]+=z; rot[b]+=z;
        }
        for(int i=0;i<n;++i) {
            rot[i]=abs(rot[i])>1e-10 ? rot[i]/abs(rot[i]) : V(1,0);
            residual[i]=weights[i]*(targets[i]-pose[i]);
        }
        for(int e=0;e<m;++e) {
            auto [a,b]=edges[e];
            V d=.5*(rot[a]+rot[b])*(rest[a]-rest[b])-(pose[a]-pose[b]);
            residual[a]+=d; residual[b]-=d;
        }
        for(int i=0;i<n;++i) p[i]=residual[i]/diag[i];
        double r=dot(p,residual);
        if(r<1e-12) break;
        for(int iteration=0;iteration<65 && r>1e-10;++iteration) {
            for(int i=0;i<n;++i) ap[i]=diag[i]*p[i];
            for(int e=0;e<m;++e) {
                auto [a,b]=edges[e];
                ap[a]-=p[b]; ap[b]-=p[a];
            }
            double scale=r/dot(ap,p);
            for(int i=0;i<n;++i) {
                pose[i]+=scale*p[i];
                residual[i]-=scale*ap[i];
                y[i]=residual[i]/diag[i];
            }
            double next=dot(residual,y);
            for(int i=0;i<n;++i) p[i]=y[i]+(next/r)*p[i];
            r=next;
        }
    }
}

// Project lower bounds on signed area. Move low-confidence vertices first;
// never change the clock or mix the result with a previous frame.
extern "C" void area_constraints(int count,const int* faces,const V* rest,
                                  const double* weights,V* pose) {
    const V perpendicular(0,1);
    for(int pass=0;pass<64;++pass) {
        bool changed=false;
        for(int k=0;k<count;++k) {
            auto f=faces+3*k;
            int a=f[0],b=f[1],c=f[2];
            double reference=imag(conj(rest[b]-rest[a])*(rest[c]-rest[a]));
            double area=imag(conj(pose[b]-pose[a])*(pose[c]-pose[a]));
            double error=.35*reference-area;
            if(error<1.e-6) continue;
            V gb=-perpendicular*(pose[c]-pose[a]);
            V gc=perpendicular*(pose[b]-pose[a]);
            V ga=-gb-gc;
            double wa=1/(1+weights[a]),wb=1/(1+weights[b]),wc=1/(1+weights[c]);
            double step=error/(wa*norm(ga)+wb*norm(gb)+wc*norm(gc)+1.e-12);
            pose[a]+=step*wa*ga;
            pose[b]+=step*wb*gb;
            pose[c]+=step*wc*gc;
            changed=true;
        }
        if(!changed) break;
    }
}

// Same projected surface query as curves3.attach. Preserve first-face tie
// breaks, even for an edge-on surface where only the ribbon is available.
extern "C" void project_stroke(int count, int faces, const double* tris,
                                const double* points, int* indices, double* weights,
                                uint8_t* ribbon) {
    for (int i=0;i<count;++i) {
        const double x=points[2*i], y=points[2*i+1];
        auto w=weights+3*i;
        double best=INFINITY;
        for (int j=0;j<faces;++j) {
            auto a=tris+9*j;
            double dx=a[3]-a[0], dy=a[4]-a[1], ex=a[6]-a[0], ey=a[7]-a[1];
            double det=dx*ey-dy*ex;
            if (abs(det)<=1e-7) continue;
            double u=((x-a[0])*ey-(y-a[1])*ex)/det;
            double v=(dx*(y-a[1])-dy*(x-a[0]))/det;
            if (u<0 || v<0 || u+v>1) continue;
            double depth=a[2]*(1-u-v)+a[5]*u+a[8]*v;
            if (depth<best) {
                best=depth; indices[i]=j;
                w[0]=1-u-v; w[1]=u; w[2]=v;
            }
        }
        ribbon[i]=!isfinite(best);
        if (!ribbon[i]) continue;
        for (int j=0;j<faces;++j) for (int k=0;k<3;++k) {
            auto a=tris+9*j+3*k, b=tris+9*j+3*((k+1)%3);
            double dx=b[0]-a[0], dy=b[1]-a[1];
            double u=clamp(((x-a[0])*dx+(y-a[1])*dy)/max(dx*dx+dy*dy,1e-10),0.,1.);
            double rx=a[0]+u*dx-x, ry=a[1]+u*dy-y;
            double distance=rx*rx+ry*ry;
            if (distance<best) {
                best=distance; indices[i]=j;
                w[k]=1-u; w[(k+1)%3]=u; w[(k+2)%3]=0;
            }
        }
    }
}

extern "C" void select_paint(int n, const Pixel* a, const Pixel* b, const uint32_t* x,
                             const uint32_t* y, const bool* choice, const bool* hidden,
                             Pixel* out, uint32_t* label) {
    for (int i=0;i<n;++i) {
        unsigned p=x[i], q=y[i];
        bool second=hidden[p] || choice[p] ||
            (q>p && !hidden[q] && choice[q]);
        unsigned id=second?q:p;
        label[i]=hidden[id]?0:id;
        out[i]=hidden[id]?Pixel{}:(second?b[i]:a[i]);
    }
}

extern "C" void tones(int n, const Pixel* image, const uint8_t* base, const bool* ink,
                       int16_t* line, int16_t* shade, uint8_t* light) {
    for (int i=0;i<n;++i) for (int k=0;k<3;++k) {
        int j=3*i+k;
        int delta=int(image[i].c[k])-base[j];
        line[j]=ink[i]?delta:0;
        shade[j]=ink[i]?0:min(0,delta);
        light[j]=ink[i]?0:max(0,delta);
    }
}

struct Pigment {
    float rgb[3]{}, coverage=0;
    uint32_t owner=0;
};

static Pigment sample_paint(int w,int h,const Pixel* pixels,const uint32_t* ids,
                             float x,float y,const bool* hidden) {
    Pigment p;
    int left=floor(x), top=floor(y);
    float peak=0;
    for (int j=0;j<4;++j) {
        int u=left+(j&1),v=top+(j>>1);
        if (u<0 || u>=w || v<0 || v>=h) continue;
        int at=v*w+u;
        if (!ids[at] || hidden[ids[at]]) continue;
        float weight=(1-abs(x-u))*(1-abs(y-v))*pixels[at].c[3];
        p.coverage+=weight;
        for (int k=0;k<3;++k) p.rgb[k]+=weight*pixels[at].c[k];
        if (weight>peak) { peak=weight; p.owner=ids[at]; }
    }
    if (p.coverage>0) for (auto& c:p.rgb) c/=p.coverage;
    return p;
}

// Reconstruct paint at the common registered position. Visibility comes
// from coverage. Keep explicit drawing exposures and hidden parts discrete.
extern "C" void registered_paint(int w,int h,float t,const Pixel* a,const Pixel* b,
        const uint32_t* x,const uint32_t* y,const float* motion,const bool* choose,
        const bool* hidden,const bool* locked,Pixel* color,uint32_t* ids) {
    for (int i=0;i<w*h;++i) {
        int u=i%w,v=i/w;
        float dx=motion[2*i],dy=motion[2*i+1];
        if (!isfinite(dx) || !isfinite(dy)) dx=dy=0;
        // Residual motion has no samples outside the same camera crop.
        dx*=min(1.f,min(u,w-1-u)/32.f);
        dy*=min(1.f,min(v,h-1-v)/32.f);
        if (locked[x[i]] || locked[y[i]]) {
            bool right=hidden[x[i]] || choose[x[i]] || (y[i]>x[i] && !hidden[y[i]] && choose[y[i]]);
            unsigned id=right?y[i]:x[i];
            ids[i]=hidden[id]?0:id;
            color[i]=hidden[id]?Pixel{}:(right?b[i]:a[i]);
            continue;
        }
        auto p=sample_paint(w,h,a,x,u-t*dx,v-t*dy,hidden);
        auto q=sample_paint(w,h,b,y,u+(1-t)*dx,v+(1-t)*dy,hidden);
        // Sharpen the ownership transition where material labels disagree.
        float s=t*t*(3-2*t);
        float contrast=0;
        for (int k=0;k<3;++k) contrast=max(contrast,abs(p.rgb[k]-q.rgb[k]));
        // Disputed silhouettes and incompatible ink are single exposures.
        // Do not leave the lower-confidence material as a translucent afterimage.
        float confidence=clamp(1.f-contrast/48.f,0.f,1.f);
        if (p.owner!=q.owner || abs(p.coverage-q.coverage)>32) confidence=0;
        float exposure=choose[max(p.owner,q.owner)] ? 1.f : 0.f;
        s=exposure+confidence*(s-exposure);
        float l=(1-s)*p.coverage,r=s*q.coverage;
        if (!lroundf(l+r)) { ids[i]=0; color[i]=Pixel{}; continue; }
        ids[i]=l>=r?p.owner:q.owner;
        for (int k=0;k<3;++k)
            color[i].c[k]=lround((l*p.rgb[k]+r*q.rgb[k])/(l+r));
        color[i].c[3]=lround(l+r);
    }
}

#if defined(__FLT16_MANT_DIG__)
// Both inverse maps refer to the same two premultiplied keys. Resolve
// categorical owner IDs by maximum covered contribution, never by filtering IDs.
struct CoverageSample {
    float c[4]{};
    float peak=0;
    uint32_t id=0;
};

static void accumulate(CoverageSample& out, const Pixel* image, const uint32_t* owners,
                       int n, float x, float y, float fraction) {
    x=clamp(x,0.f,float(n-1)); y=clamp(y,0.f,float(n-1));
    int u=int(x), v=int(y);
    float dx=x-u, dy=y-v;
    for(int k=0;k<4;++k) {
        int i=min(n-1,v+(k>>1))*n+min(n-1,u+(k&1));
        float w=fraction*((k&1)?dx:1-dx)*((k&2)?dy:1-dy);
        for(int j=0;j<4;++j) out.c[j]+=w*image[i].c[j];
        float confidence=w*image[i].c[3];
        if(confidence>out.peak) { out.peak=confidence; out.id=owners[i]; }
    }
}

extern "C" int field_color(int n, const Pixel* a, const Pixel* b,
                            const uint32_t* x,const uint32_t* y,
                            const _Float16* pigment,const _Float16* matte,
                            const uint8_t* hair,const uint8_t* ink,int restore,
                            Pixel* rgba,uint32_t* labels) {
    int count=n*n;
    for (int i=0;i<count;++i) {
        CoverageSample c[2];
        for(int layer=0;layer<2;++layer) {
            const auto* src=layer?matte:pigment;
            float m=src[count*4+i];
            auto uv=src+4*i;
            if(!isfinite(m)||!isfinite(float(uv[0]))||!isfinite(float(uv[1]))
               ||!isfinite(float(uv[2]))||!isfinite(float(uv[3]))) return 1;
            float s=1.f/(1.f+expf(-clamp(m,-30.f,30.f)));
            accumulate(c[layer],a,x,n,i%n+float(uv[0]),i/n+float(uv[1]),s);
            accumulate(c[layer],b,y,n,i%n+float(uv[2]),i/n+float(uv[3]),1-s);
        }
        auto& p=c[0];
        float alpha=p.c[3], coverage=c[1].c[3];
        bool strand=hair[p.id] || hair[c[1].id];
        // Keep delicate strands, filling newly exposed regions with their
        // own shadow pigment. Bound matte disagreement on opaque anatomy.
        float limit=min(22.f,.2f*alpha);
        if(!strand) coverage=clamp(coverage,alpha-limit,alpha+limit);
        else if(coverage>alpha) {
            // Downweight the newly exposed strand where pigment lacks support.
            float mismatch=(coverage-alpha)/255.f;
            coverage-=.36f*mismatch*(coverage-alpha);
        }
        if(coverage<.5f) { labels[i]=0; rgba[i]=Pixel{}; continue; }
        labels[i]=p.id?p.id:c[1].id;
        for(int j=0;j<3;++j) {
            // Borrow the corresponding hair paint from the coverage
            // field for disocclusions. Keep deep color at strand roots.
            float revealed=255.f*c[1].c[j]/max(.5f,c[1].c[3]);
            float backing=restore && strand ? .74f*revealed+.26f*ink[j] : ink[j];
            float fill=max(0.f,coverage-alpha)*backing;
            rgba[i].c[j]=lroundf(clamp((255.f*p.c[j]+fill)/coverage,0.f,255.f));
        }
        rgba[i].c[3]=lroundf(coverage);
    }
    return 0;
}
#endif
