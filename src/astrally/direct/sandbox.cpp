// Called once per frame. Keep per-pixel work in scene.metal.
#include <cmath>

void animate(float *u, int frame, int fps, int width, int height, bool plate) {
    const float t = float(frame) / fps;
    u[0] = width;
    u[1] = height;
    u[2] = t;
    u[3] = plate;
    u[4] = 0.35f * std::sin(t * 2.0f);
    u[5] = 0.16f * std::cos(t * 3.0f);
    u[6] = 0.7f; // bloom gain
}
