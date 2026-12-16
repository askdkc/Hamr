// Sample the R10 libm curves and deterministic random sequence once. The GPU
// evaluates positions against the current camera grid on every render.
namespace animation {
struct Color {
    float b, g, r;
};
struct Emitter {
    float x, y, vx, vy, sineX, sineY, scale, radius;
    float b, g, r, amount, dim;
    int kind, cross;
};
struct Params {
    int marker, shot;
    float time, wash, fade;
};
struct Film {
    vector<Emitter> commands;
    float vx = 0, vy = 0, sx = 0, sy = 0, scale = 0;
    int kind = 0;
    void glow(float x, float y, float radius, Color c, float amount, int cross = 0) {
        if (amount < .002f || radius < .4)
            return;
        commands.push_back(
            {x, y, vx, vy, sx, sy, scale, radius, c.b, c.g, c.r, amount, amount, kind, cross});
    }
    void star(float x, float y, float r, Color c, float a) {
        glow(x, y, r, c, a, 1);
        glow(x, y, r * .37, c, a * .55);
        glow(x, y, r * .11, {1, 1, 1}, a);
    }
    void ambient(float x0, float y0, float dx, float dy, float sineX, float sineY, float radius,
                 Color c, float alpha, bool sparkle) {
        kind = 1;
        vx = dx;
        vy = dy;
        sx = sineX;
        sy = sineY;
        auto start = commands.size();
        glow(x0, y0, radius * 2.1, c, alpha * .34);
        glow(x0, y0, radius * .63, {1, 1, 1}, alpha * .91);
        if (sparkle)
            star(x0, y0, 3 * radius, c, alpha);
        float dim = alpha * .26;
        float reduced[] = {float(dim * .34), float(dim * .91), dim, float(dim * .55), dim};
        // The cut mask is evaluated after motion, so keep the original
        // command index even when one of the low-opacity glows is culled.
        unsigned index = 0;
        for (double a : {alpha * .34, alpha * .91, double(alpha), alpha * .55, double(alpha)}) {
            if (start >= commands.size())
                break;
            if (float(a) >= .002f)
                commands[start++].dim = reduced[index];
            ++index;
        }
    }
};
float S(float x) { return soft(x); }
struct Track {
    Buffer emitters;
    int count = 0;
    Params params{};
    void prepare(int cut, int frame, float u, int marker) {
        Film f;
        int w = Width;
        float X = 0, Y = 0;
#include "choreography.inc"
        count = int(f.commands.size());
        params = {marker, cut, t, wash, fade};
        if (count)
            emitters = buffer(sizeof(Emitter) * count, f.commands.data());
    }
};
} // namespace animation
struct ParticleList {
    static constexpr int Tiles = 60 * 34, Limit = 2304;
    Buffer commands = buffer(Limit * 32), bits = buffer(Tiles * (Limit / 32) * 4);
    Buffer indices = buffer(Tiles * (Limit + 1) * 2);
};
struct Overlay {
    Pipeline morph, particles, caption, clear, emit, order;
    Buffer shade[3];
    template <class Compile> bool init(Compile pipeline) {
        morph = pipeline(@"morphCel");
        particles = pipeline(@"particles");
        caption = pipeline(@"caption");
        clear = pipeline(@"clearParticles");
        emit = pipeline(@"emit");
        order = pipeline(@"orderParticles");
        if (!morph || !particles || !caption || !clear || !emit || !order)
            return false;
        for (auto &b : shade)
            if (!(b = buffer(N * sizeof(float))))
                return false;
        // Static title backgrounds use double coefficients in fx.cpp.
        for (int y = 0; y < Height; y++)
            for (int x = 0; x < Width; x++) {
                float u = float(x) / Width, t = float(y) / Height;
                int n = y * Width + x;
                ((float *)shade[0].contents)[n] = .56 * soft((.643f - u) * 3.5f);
                ((float *)shade[1].contents)[n] = .41 * soft((.72f - u) * 3) * soft((t - .63f) * 4);
                ((float *)shade[2].contents)[n] = .34 * soft((u - .4f) * 4) * soft((t - .68f) * 4);
            }
        return true;
    }
} overlay;
struct Title {
    const void *pixels;
    float amount;
    int mode;
};
