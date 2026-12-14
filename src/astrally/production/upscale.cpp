// 4x SR-LUT (Jo & Kim, CVPR 2021). Each thread owns complete output rows.
// Four orientations are sampled in place so no rotated images or tile halos are needed.
#include <algorithm>
#include <cstdint>
#if defined(__aarch64__) && !defined(ASTRALLY_SCALAR)
#include <arm_neon.h>
#define SR_NEON 1
#endif
#ifdef __APPLE__
#include <dispatch/dispatch.h>
#else
#include <thread>
#include <vector>
#endif

namespace {
struct Job {
    const uint8_t *pixels;
    const int8_t *table;
    uint8_t *result;
    int width, height, channels;
};

inline void order(int &a, int &b) {
    const int larger = std::max(a, b);
    b = std::min(a, b);
    a = larger;
}

#ifdef SR_NEON
template<int turn>
inline void add_block(const int8_t *block, int weight, int16x8_t &lo, int16x8_t &hi) {
    int8x16_t data = vld1q_s8(block);
    if constexpr (turn != 0) {
        constexpr uint8_t index[3][16] = {
            {12,8,4,0,13,9,5,1,14,10,6,2,15,11,7,3},
            {15,14,13,12,11,10,9,8,7,6,5,4,3,2,1,0},
            {3,7,11,15,2,6,10,14,1,5,9,13,0,4,8,12},
        };
        data = vqtbl1q_s8(data, vld1q_u8(index[turn-1]));
    }
    const auto factor = vdupq_n_s8(weight);
    lo = vmlal_s8(lo, vget_low_s8(data), vget_low_s8(factor));
    hi = vmlal_high_s8(hi, data, factor);
}
#endif

// Sort fractional coordinates along with their table strides. Five vertices of
// the surrounding 4D cell suffice. Integer weights sum to 16 per orientation.
template<int turn>
inline void accumulate(const int8_t *table, int a, int b, int c, int d, int16_t *sum) {
    int at = (((a >> 4) * 17 + (b >> 4)) * 17 + (c >> 4)) * 17 + (d >> 4);
    int i = ((a & 15) << 16) | 4913, j = ((b & 15) << 16) | 289;
    int k = ((c & 15) << 16) | 17, l = ((d & 15) << 16) | 1;
    order(i, j); order(k, l); order(i, k); order(j, l); order(j, k);
    // Model S's published Test_Model_S.py walks C,A,D,B when C>D>A>B.
    // Preserve its signed weight in this one case for pixel parity.
    if ((c & 15) > (d & 15) && (d & 15) > (a & 15) && (a & 15) > (b & 15))
        std::swap(j, k);
    const auto p = table + 16 * at;
    const auto q = p + 16 * (i & 65535);
    const auto r = q + 16 * (j & 65535);
    const auto s = r + 16 * (k & 65535);
    const auto t = s + 16 * (l & 65535);
    i >>= 16; j >>= 16; k >>= 16; l >>= 16;
#ifdef SR_NEON
    int16x8_t lo = vld1q_s16(sum), hi = vld1q_s16(sum+8);
    add_block<turn>(p, 16-i, lo, hi);
    add_block<turn>(q, i-j, lo, hi);
    add_block<turn>(r, j-k, lo, hi);
    add_block<turn>(s, k-l, lo, hi);
    add_block<turn>(t, l, lo, hi);
    vst1q_s16(sum, lo);
    vst1q_s16(sum+8, hi);
#else
    for (int n = 0; n < 16; ++n) {
        const int x = n % 4, y = n / 4;
        const int dest = turn == 0 ? n : turn == 1 ? 4*x + 3-y :
                         turn == 2 ? 15-n : 4*(3-x) + y;
        sum[dest] += (16-i)*p[n] + (i-j)*q[n] + (j-k)*r[n] + (k-l)*s[n] + l*t[n];
    }
#endif
}

void rows(void *context, size_t group) {
    const Job &job = *static_cast<Job *>(context);
    const int w = job.width, h = job.height, step = job.channels;
    const int stride = w * step;
    const int start = int(group) * 8;
    for (int y = start; y < std::min(start + 8, h); ++y) {
        const int down = y+1 < h ? stride : h > 1 ? -stride : 0;
        const int up = y ? -stride : h > 1 ? stride : 0;
        for (int x = 0; x < w; ++x) {
            const int right = x+1 < w ? step : w > 1 ? -step : 0;
            const int left = x ? -step : w > 1 ? step : 0;
            for (int channel = 0; channel < step; ++channel) {
                const auto p = job.pixels + y*stride + x*step + channel;
                int16_t sum[16] = {};
                accumulate<0>(job.table, *p, p[right], p[down], p[right+down], sum);
                accumulate<1>(job.table, *p, p[down], p[left], p[down+left], sum);
                accumulate<2>(job.table, *p, p[left], p[up], p[left+up], sum);
                accumulate<3>(job.table, *p, p[up], p[right], p[up+right], sum);
                auto out = job.result + 16*y*stride + 4*x*step + channel;
                for (int n = 0; n < 16; ++n) {
                    // Nearest even, including ties at 0.5 and 254.5.
                    const int v = std::clamp<int>(sum[n], 0, 255*16);
                    out[(n/4)*4*stride + (n%4)*step] = (v + 7 + ((v >> 4) & 1)) >> 4;
                }
            }
        }
    }
}
} // namespace

extern "C" int upscale4(const uint8_t *pixels, const int8_t *table, uint8_t *output,
                       int w, int h, int channels) {
    if (w < 1 || h < 1 || (channels != 1 && channels != 3) ||
        int64_t(w)*h > 16777216) return 1;
    Job job{pixels, table, output, w, h, channels};
    const unsigned groups = (h+7)/8;
#ifdef __APPLE__
    dispatch_apply_f(groups, DISPATCH_APPLY_AUTO, &job, rows);
#else
    const unsigned count = std::min(groups, std::max(1u, std::thread::hardware_concurrency()));
    try {
        std::vector<std::jthread> workers;
        for (unsigned n = 0; n < count; ++n)
            workers.emplace_back([&, n] {
                for (unsigned g = n; g < groups; g += count) rows(&job, g);
            });
    } catch (...) { return 2; }
#endif
    return 0;
}
