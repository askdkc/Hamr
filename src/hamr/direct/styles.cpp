// The edit chooses the lens and look. Motion uses the absolute clock.
#include <algorithm>
#include <cmath>
#include <fstream>
#include <numbers>
#include <stdexcept>
#include <vector>

namespace {
struct Shot {
    int frames, look;
    float yaw, sweep, elevation, distance, fov;
};
std::vector<Shot> readShots() {
    std::ifstream file("camera.txt");
    std::vector<Shot> shots;
    Shot s;
    while (file >> s.frames >> s.look >> s.yaw >> s.sweep >> s.elevation >> s.distance >> s.fov)
        shots.push_back(s);
    return shots;
}
}

void animate(float* u, int frame, int fps, int width, int height, bool) {
    static const auto shots = readShots();
    constexpr float rad = std::numbers::pi_v<float>/180;
    int local = frame;
    for (const Shot& s : shots) {
        if (local >= s.frames) { local -= s.frames; continue; }
        float t = float(local)/std::max(1,s.frames-1);
        float yaw = rad*(s.yaw+s.sweep*t*t*(3-2*t));
        float el = rad*s.elevation;
        u[0]=width; u[1]=height; u[2]=s.look; u[3]=std::tan(.5f*rad*s.fov);
        u[4]=s.distance*std::cos(el)*std::sin(yaw);
        u[5]=s.distance*std::sin(el);
        u[6]=s.distance*std::cos(el)*std::cos(yaw);
        float phase = 360*rad*(frame%(2*fps))/(2*fps);
        u[8]=std::cos(phase); u[9]=std::sin(phase);
        u[10]=std::cos(phase+.7f); u[11]=std::sin(phase+.7f);
        return;
    }
    throw std::runtime_error("frame outside edit");
}
