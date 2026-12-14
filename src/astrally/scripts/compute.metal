#include <metal_stdlib>
using namespace metal;

// Exact integer sufficient statistics for the existing RGB population SSIM.
kernel void moments(device const uchar *a, device const uchar *b, device uint *out,
                    constant uint2 &size, uint id [[thread_position_in_grid]]) {
    uint columns = (size.x + 7) / 8;
    uint x = id % columns * 8, y = id / columns * 8;
    uint3 sx = 0, sy = 0, xx = 0, yy = 0, xy = 0;
    for (uint j = 0; j < 8; ++j) {
        uint row = min(y + j, size.y - 1) * size.x;
        for (uint i = 0; i < 8; ++i) {
            uint k = (row + min(x + i, size.x - 1)) * 3;
            uint3 u(a[k], a[k+1], a[k+2]), v(b[k], b[k+1], b[k+2]);
            sx += u; sy += v; xx += u*u; yy += v*v; xy += u*v;
        }
    }
    for (uint c = 0; c < 3; ++c) {
        uint k = 15*id + c;
        out[k] = sx[c]; out[k+3] = sy[c]; out[k+6] = xx[c];
        out[k+9] = yy[c]; out[k+12] = xy[c];
    }
}

inline void order(thread int &x, thread int &y) {
    int high = max(x, y);
    y = min(x, y);
    x = high;
}

// One invocation owns a 4x4 block in one channel. Match upscale.cpp, including
// the signed Model S exception and round-to-even quantization.
kernel void upscale4(device const uchar *input, device const char4 *lut,
                     device uchar *out, constant uint4 &size,
                     uint id [[thread_position_in_grid]]) {
    int w = size.x, h = size.y, step = size.z, stride = w * step;
    int x = (id / step) % w, y = id / stride;
    int right = x+1 < w ? step : w > 1 ? -step : 0;
    int left = x ? -step : right;
    int down = y+1 < h ? stride : h > 1 ? -stride : 0;
    int up = y ? -stride : down;
    device const uchar *p = input + id;
    int neighbor[5] = {right, down, left, up, right};
    int4 sum[4] = {0,0,0,0};
    for (int turn = 0; turn < 4; ++turn) {
        int u = neighbor[turn], v = neighbor[turn+1];
        int a = p[0], b = p[u], c = p[v], d = p[u+v];
        int at = (((a >> 4) * 17 + (b >> 4)) * 17 + (c >> 4)) * 17 + (d >> 4);
        int i = ((a & 15) << 16) | 4913, j = ((b & 15) << 16) | 289;
        int k = ((c & 15) << 16) | 17, l = ((d & 15) << 16) | 1;
        order(i,j); order(k,l); order(i,k); order(j,l); order(j,k);
        if ((c&15) > (d&15) && (d&15) > (a&15) && (a&15) > (b&15)) {
            int t = j; j = k; k = t;
        }
        int q = at + (i&65535), r = q + (j&65535), s = r + (k&65535), t = s + (l&65535);
        i >>= 16; j >>= 16; k >>= 16; l >>= 16;
        for (int row = 0; row < 4; ++row) {
            int4 z = (16-i)*int4(lut[at*4+row]) + (i-j)*int4(lut[q*4+row])
                   + (j-k)*int4(lut[r*4+row]) + (k-l)*int4(lut[s*4+row])
                   + l*int4(lut[t*4+row]);
            if (turn == 0) sum[row] += z;
            if (turn == 2) sum[3-row] += z.wzyx;
            for (int col = 0; col < 4; ++col) {
                if (turn == 1) sum[col][3-row] += z[col];
                if (turn == 3) sum[3-col][row] += z[col];
            }
        }
    }
    int start = 16*y*stride + 4*x*step + id%step;
    for (int row = 0; row < 4; ++row) {
        int4 z = clamp(sum[row], 0, 255*16);
        z = (z + 7 + ((z >> 4) & 1)) >> 4;
        for (int col = 0; col < 4; ++col)
            out[start + row*4*stride + col*step] = uchar(z[col]);
    }
}

// A complete guide fits in one threadgroup. Each edge colour is disjoint,
// so the six sweeps preserve the CPU solver's projection order.
struct Motion {
    uint points, guides, frames, substeps, iterations;
    float dt, decay, restore;
    float4 sphere;
};
kernel void guides(device const float4 *rest, device const float4 *forces,
                   device packed_float3 *out, constant Motion &m,
                   uint guide [[threadgroup_position_in_grid]],
                   uint i [[thread_index_in_threadgroup]]) {
    threadgroup float3 pos[128];
    uint index = guide * m.points + i;
    float4 base = rest[index];
    float3 x = base.xyz, speed = 0;
    float target[2] = {0,0};
    for (uint step=1; step<=2; ++step)
        if (i+step < m.points) target[step-1] = distance(x, rest[index+step].xyz);
    for (uint f=0; f<m.frames; ++f) {
        for (uint sub=0; sub<m.substeps; ++sub) {
            float3 prev = x;
            if (i >= 2) {
                x += speed*m.dt + forces[f*m.substeps+sub].xyz;
                x += (base.xyz - x)*m.restore;
            }
            pos[i] = x;
            float lambda[2] = {0,0};
            for (uint iter=0; iter<m.iterations; ++iter) {
                for (uint step=1; step<=2; ++step) {
                    float alpha = (step == 1 ? 2e-10f : 1e-8f) / (m.dt*m.dt);
                    for (uint offset=0; offset<2*step; ++offset) {
                        threadgroup_barrier(mem_flags::mem_threadgroup);
                        uint j = i + step;
                        if (i % (2*step) == offset && j < m.points && j >= 2) {
                            float3 delta = pos[i] - pos[j];
                            float len = length(delta);
                            float amount = (target[step-1] - len - alpha*lambda[step-1])
                                           / ((i >= 2 ? 2.f : 1.f) + alpha);
                            lambda[step-1] += amount;
                            float3 corr = delta * (amount / max(len, 1e-12f));
                            if (i >= 2) pos[i] += corr;
                            pos[j] -= corr;
                        }
                    }
                }
                if (m.sphere.w > 0) {
                    threadgroup_barrier(mem_flags::mem_threadgroup);
                    if (i >= 2) {
                        float3 delta = pos[i] - m.sphere.xyz;
                        float len = length(delta);
                        float3 normal = len < 1e-12f ? float3(0,1,0) : delta/len;
                        pos[i] += normal * max(0.f, m.sphere.w + base.w - len);
                    }
                }
            }
            threadgroup_barrier(mem_flags::mem_threadgroup);
            x = pos[i];
            speed = (x-prev)*m.decay;
        }
        out[f*m.guides*m.points+index] = packed_float3(x);
    }
}

// Search successive square rings. Stop only once all unvisited pixels are
// at least as far away as the closest hit. A sentinel requests the full EDT.
kernel void nearest_edge(device const uchar *mask, device const uint *indices,
                         device ushort *out, constant uint2 &size,
                         uint id [[thread_position_in_grid]]) {
    int w = size.x, h = size.y;
    int x = indices[id] % size.x, y = indices[id] / size.x;
    int best = 65535;
    for (int r = 1; r <= 16; ++r) {
        for (int k = -r; k <= r; ++k) {
            int d = r*r + k*k;
            if (d >= best) continue;
            if (x+k >= 0 && x+k < w) {
                if ((y >= r && mask[(y-r)*w+x+k]) ||
                    (y+r < h && mask[(y+r)*w+x+k])) best = d;
            }
            if (y+k >= 0 && y+k < h) {
                if ((x >= r && mask[(y+k)*w+x-r]) ||
                    (x+r < w && mask[(y+k)*w+x+r])) best = d;
            }
        }
        if (best <= (r+1)*(r+1)) break;
    }
    out[id] = best <= 17*17 ? ushort(best) : ushort(65535);
}

// Certify only uniform 0 or 1 samples. A 3x3 neighbourhood includes the
// bilinear footprint even with half a pixel of projection error. The host
// recomputes all mixed footprints and near-boundary cases in double precision.
struct Camera {
    float4 horizontal, vertical;
    uint width, height, start, crop;
};
kernel void silhouette(device const uchar *mask, device const Camera *views,
                       device uchar *out, constant uint4 &job,
                       uint id [[thread_position_in_grid]]) {
    uint n = job.x;
    float4 cell = float4(id/(n*n)+1, id/n%n+1, id%n+1, 1);
    uchar result = 1;
    for (uint k = 0; k < job.y; ++k) {
        Camera v = views[k];
        int x = int(floor(dot(v.horizontal, cell)));
        int y = int(floor(dot(v.vertical, cell)));
        uchar value = uchar(v.crop);
        if (x >= -1 && y >= -1 && x <= int(v.width) && y <= int(v.height)) {
            value = 2;
            if (x >= 1 && y >= 1 && x+1 < int(v.width) && y+1 < int(v.height)) {
                uint middle = v.start + y*v.width + x;
                value = mask[middle];
                for (int j=-1; j<=1; ++j)
                    for (int i=-1; i<=1; ++i)
                        if (mask[middle + j*int(v.width) + i] != value) value = 2;
            }
        }
        if (value == 0 && job.z) { result = 0; break; }
        if (value == 2) result = 2;
        else if (result != 2) result = min(result, value);
    }
    out[id] = result;
}
