// Shallow water and atmosphere study. World metres, seconds, +Y up, camera along +Z.
#include <algorithm>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace {
constexpr float clouds = .9f, mist = .55f, smoke = 0.f, shafts = 1.f;
constexpr float waves = 1.f, caustics = .85f, spray = .65f;
constexpr float bloom = .18f, glare = .12f, exposure = .68f;
constexpr float elevation = 12.f, azimuth = 12.f, verticalFov = 52.f;
constexpr float rad = std::numbers::pi_v<float> / 180;
}

void animate(float *u, int frame, int fps, int width, int height, bool plates) {
    if (plates) throw std::invalid_argument("vfx generates a background. Composite cels separately.");
    const double t = double(frame) / fps;
    u[0] = width; u[1] = height; u[2] = t; u[3] = std::tan(verticalFov*rad/2);
    u[4] = std::sin(azimuth*rad)*std::cos(elevation*rad);
    u[5] = std::sin(elevation*rad);
    u[6] = std::cos(azimuth*rad)*std::cos(elevation*rad);
    u[7] = 1.6f; // camera height
    u[8] = clouds; u[9] = mist; u[10] = smoke; u[11] = shafts;
    u[12] = waves; u[13] = caustics; u[14] = spray;
    u[16] = bloom; u[17] = glare; u[18] = exposure;

    // Fixed emitters. Project ballistic droplets once per frame, fade at impact.
    for (int i=0; i<48; ++i) {
        float age = std::fmod(t + .7937*i, 1.2);
        float speed = 2.5 + 2.1*std::sin(i*1.73)*std::sin(i*1.73);
        float y = age*(speed - 4.905f*age);
        float vx = 1.9f*std::sin(i*4.13), vz = 1.4f*std::cos(i*4.13);
        float x = -1.75f + age*vx;
        float z = 5.f + age*vz;
        float *p = u + 20 + 4*i;
        p[0] = x/z; p[1] = (y-u[7])/z;
        p[2] = (.009f + .002f*std::sin(i*9.17f))/z;
        float glint = .68f + .32f*std::cos(10*age+i*5.19f);
        p[3] = std::clamp(y*5, 0.f, 1.f)*glint;

        // Preserve the preceding impact across the emitter's cycle boundary.
        float hit = speed/4.905f;
        float after = age - hit;
        if (after < 0) after += 1.2f;
        float *ring = u + 212 + 4*i;
        ring[0] = -1.75f + hit*vx; ring[1] = 5.f + hit*vz;
        ring[2] = .72f*after;
        ring[3] = std::min(after*32,1.f)*std::max(1.f-after/.62f,0.f);
    }
}
