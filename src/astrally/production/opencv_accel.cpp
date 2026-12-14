// Optional OpenCV 5 accelerator bridge. Keep exceptions inside the C ABI.
#include <opencv2/core/accel.hpp>
#include <opencv2/cvconfig.h>
#include <algorithm>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>

#ifndef HAVE_METAL
#error "Use an OpenCV build with the Metal accelerator backend"
#endif

namespace {
cv::accel::Device metal() {
    static const auto gpu = cv::accel::Device::find("metal");
    if (gpu.empty()) throw std::runtime_error("No OpenCV Metal device");
    return gpu;
}

cv::Mat readback(const cv::UMat &result) {
    if (cv::accel::getDevice(result) != metal())
        throw std::runtime_error("Unexpected OpenCV device");
    cv::accel::synchronize(metal());
    return result.getMat(cv::ACCESS_READ);
}
}

extern "C" const char *opencv_device() noexcept {
    try {
        static const std::string info = std::string(CV_VERSION) + " " +
            metal().name() + " " + metal().description();
        return info.c_str();
    } catch (...) { return nullptr; }
}

extern "C" int orient(const uint8_t *pixels, uint8_t *output, int w, int h,
                      int channels, int tag) noexcept {
    try {
        if (!pixels || !output || w < 1 || h < 1 || (channels != 1 && channels != 3)
            || tag < 2 || tag > 8) return 1;
        const int type = CV_MAKETYPE(CV_8U, channels);
        cv::Mat frame(h, w, type, const_cast<uint8_t *>(pixels));
        cv::UMat src = frame.upload(metal()), transposed, flipped;
        if (tag >= 5) cv::transpose(src, transposed);
        const cv::UMat &base = tag >= 5 ? transposed : src;
        if (tag != 5) {
            const int axis = tag == 2 || tag == 6 ? 1 : tag == 3 || tag == 7 ? -1 : 0;
            cv::flip(base, flipped, axis);
        }
        cv::Mat dst(base.rows, base.cols, type, output);
        readback(tag == 5 ? base : flipped).copyTo(dst);
        return 0;
    } catch (...) { return 2; }
}

// Transpose horizontal squared distances on Metal so each vertical search
// reads contiguous rows. The exact minimum can stop once dy^2 >= best.
extern "C" int edge_distances(const uint8_t *mask, int w, int h, const int *indices,
                              int count, int *output) noexcept {
    try {
        if (!mask || !indices || !output || w < 1 || h < 1 || w > 32767 || h > 32767
            || count < 1 || count > w*h) return 1;
        cv::Mat horizontal(h, w, CV_32S);
        cv::parallel_for_(cv::Range(0, h), [&](const cv::Range &rows) {
            for (int y = rows.start; y < rows.end; ++y) {
                int *row = horizontal.ptr<int>(y);
                const uint8_t *edge = mask + y*w;
                int gap = 32767;
                for (int x = 0; x < w; ++x)
                    row[x] = gap = edge[x] ? 0 : std::min(32767, gap+1);
                gap = 32767;
                for (int x = w-1; x >= 0; --x) {
                    gap = edge[x] ? 0 : std::min(32767, gap+1);
                    int distance = std::min(row[x], gap);
                    row[x] = distance == 32767 ? std::numeric_limits<int>::max()
                                               : distance*distance;
                }
            }
        });
        cv::UMat columns;
        cv::transpose(horizontal.upload(metal()), columns);
        const cv::Mat transposed = readback(columns);
        cv::parallel_for_(cv::Range(0, count), [&](const cv::Range &range) {
            for (int i = range.start; i < range.end; ++i) {
                int index = indices[i];
                if (index < 0 || index >= w*h) throw std::out_of_range("Invalid edge pixel");
                const int *col = transposed.ptr<int>(index % w);
                int y = index / w, best = col[y];
                for (int dy = 1; dy < h && dy*dy < best; ++dy) {
                    int dx2 = y >= dy ? col[y-dy] : best;
                    if (y+dy < h) dx2 = std::min(dx2, col[y+dy]);
                    if (dx2 < best - dy*dy) best = dx2 + dy*dy;
                }
                output[i] = best;
            }
        });
        return 0;
    } catch (...) { return 2; }
}
