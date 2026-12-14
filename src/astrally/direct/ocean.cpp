// Edit this block to direct the shot. Distances in metres, angles in degrees.
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace {
constexpr float wind = .78f;       // 0..1, increases short waves and foam
constexpr float waveScale = 1.f;   // 0..1.7
constexpr float heading = 154.f;   // propagation from +Z toward +X
constexpr float sunAzimuth = 16.f, sunElevation = 8.f;
constexpr float cameraHeight = 3.2f, depression = 10.f, verticalFov = 51.f;
constexpr float pi = std::numbers::pi_v<float>;
constexpr float rad = pi / 180;
}

void animate(float *u, int frame, int fps, int width, int height, bool plates) {
    if (plates) throw std::invalid_argument("ocean generates its own background");
    const double t = double(frame) / fps;
    u[0] = width; u[1] = height; u[2] = wind; u[3] = cameraHeight;
    u[4] = std::sin(rad*sunAzimuth)*std::cos(rad*sunElevation);
    u[5] = std::sin(rad*sunElevation);
    u[6] = std::cos(rad*sunAzimuth)*std::cos(rad*sunElevation);
    u[7] = std::tan(.5f*rad*verticalFov);
    u[8] = std::sin(rad*depression); u[9] = std::cos(rad*depression);
    // Fixed phases make isolated frames agree with a continuous take.
    for (int i=0; i<48; ++i) {
        float band = i/47.f;
        float k = (2*pi/36.f) * std::pow(1500.f,band);
        float angle = heading*rad + (.52f + 1.12f*band)*std::sin(i*2.39996f);
        float slope = (.065f-.035f*band) * (.32f+.68f*wind) * (.78f+.22f*std::cos(i*4.17f));
        double omega = std::sqrt(9.81*k + .000074*k*k*k);
        float *wave = u + 12 + 4*i;
        wave[0] = k*std::sin(angle); wave[1] = k*std::cos(angle);
        wave[2] = waveScale*slope/k;
        wave[3] = std::remainder(i*i*2.17 + .84 - omega*t, 2*std::numbers::pi);
    }
}
