// Dense, row-major control channels. No video decoding, optical flow or pixel interpolation.
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>

// Tangents are channel units per exposure. A hold lasts up to, but excludes, the next key.
extern "C" int expose(const float *__restrict values, const float *__restrict tangents, const int32_t *times,
                      const uint8_t *hold, int keys, int channels, int frames, float *__restrict dst) {
    if (keys < 1 || channels < 1 || frames < 1 || times[0] != 0 || times[keys - 1] != frames - 1) return 1;
    const size_t stride = channels;
    for (int k = 0; k < keys; ++k) {
        const int start = times[k];
        if (start < 0 || start >= frames || (k && times[k - 1] >= start)) return 2;
    }
    for (int k = 0; k < keys; ++k) {
        const int start = times[k];
        const float *a = values + k * stride, *m = tangents + k * stride;
        std::memcpy(dst + start * stride, a, stride * sizeof(float));
        if (k + 1 == keys) break;
        const int span = times[k + 1] - start;
        for (int f = 1; f < span; ++f) {
            float *out = dst + (start + f) * stride;
            if (hold[k]) {
                std::memcpy(out, a, stride * sizeof(float));
                continue;
            }
            float t = float(f) / span, s = 1.f - t;
            float w = t*t*(3.f - 2.f*t), left = t*s*s*span, right = -s*t*t*span;
            for (int c = 0; c < channels; ++c)
                out[c] = a[c] + w*(a[c + stride]-a[c]) + left*m[c] + right*m[c + stride];
        }
    }
    return 0;
}
