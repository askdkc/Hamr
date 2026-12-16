// R10 uses a 141 x 80 point mesh with twelve extrapolated border cells.
struct Vertex {
    float x, y, z;
};
struct Triangle {
    float ax, ay, az, bz, cz, xx, yy, zz, tt, u, v, sign;
    int left, right, top, bottom;
};
constexpr int Cols = 141, Rows = 80, TileCount = N / 64;
constexpr int MaxTriangles = 2 * (Cols + 23) * (Rows + 23);

struct Layer {
    Buffer grid, art, mask;
    int stride;
    bool upload(const Vertex *points, const uint8_t *pixels, const uint8_t *alpha, int width) {
        if (!grid)
            grid = buffer(Rows * Cols * sizeof(Vertex));
        if (!art)
            art = buffer(1672 * 941 * 3);
        if (alpha && !mask)
            mask = buffer(1672 * 941);
        if (!grid || !art || (alpha && !mask))
            return false;
        stride = alpha ? -width : width;
        memcpy(grid.contents, points, grid.length);
        memcpy(art.contents, pixels, 3 * width * 941);
        if (alpha)
            memcpy(mask.contents, alpha, mask.length);
        return true;
    }
};
struct Geometry {
    Layer layers[3];
    Buffer slots;
    Buffer triangles = buffer(MaxTriangles * sizeof(Triangle));
    Buffer starts = buffer(TileCount * sizeof(unsigned));
    bool render(Batch &batch, int count, Buffer output) {
        if (count < 0 || count > 3)
            return false;
        if (count && !slots)
            slots = buffer(TileCount * 32 * sizeof(unsigned));
        if (count && (!slots || !triangles || !starts))
            return false;
        for (int i = 0; i < count; i++) {
            auto &layer = layers[i];
            if (!layer.grid)
                return false;
            batch.add(clearTiles, TileCount, {starts});
            batch.add(scatterGrid, MaxTriangles, {layer.grid, triangles, starts, slots});
            int stride = layer.stride;
            batch.add(project, N,
                      {triangles, starts, slots, layer.art,
                       layer.stride < 0 ? layer.mask : layer.art, output},
                      &stride);
        }
        return true;
    }
};
