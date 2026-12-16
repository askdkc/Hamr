// Frozen authoring coordinates and animation curves only. Neither the EXR
// passes nor the rendered master are used when preparing a motion clip.
struct CueHeader {
    uint32_t length;
    int shot, offset, count, changed, layer;
    float flash;
    animation::Params params;
};
static_assert(sizeof(CueHeader) == 48);
static_assert(sizeof(animation::Emitter) == 60);
extern "C" size_t exportKey(const Cue *c, int shot, int offset, void *dest) {
    auto &track = c->particles;
    size_t len = sizeof(CueHeader) + track.emitters.length + c->changed * sizeof(Delta);
    if (dest) {
        CueHeader header = {uint32_t(len), shot,           offset,   track.count,
                            c->changed,    c->sourceLayer, c->flash, track.params};
        auto p = (uint8_t *)dest;
        memcpy(p, &header, sizeof(header));
        memcpy(p + sizeof(header), track.emitters.contents, track.emitters.length);
        if (c->changed)
            memcpy(p + sizeof(header) + track.emitters.length, c->pose.contents,
                   c->changed * sizeof(Delta));
    }
    return len;
}
extern "C" Cue *importKey(const uint8_t *bytes, size_t size, int shot, int offset) {
    if (size < sizeof(CueHeader))
        return nullptr;
    CueHeader h;
    memcpy(&h, bytes, sizeof(h));
    if (h.length != size || h.shot != shot || h.offset != offset || h.params.shot != shot ||
        h.count < 1 || h.count > ParticleList::Limit || h.layer < 0 || h.layer > 1 ||
        h.params.marker >= Rows * Cols || h.changed < 0 || h.changed > 1672 * 941)
        return nullptr;
    size_t commands = h.count * sizeof(animation::Emitter);
    if (size != sizeof(h) + commands + h.changed * sizeof(Delta))
        return nullptr;
    auto points = bytes + sizeof(h) + commands;
    unsigned last = 0;
    for (int i = 0; i < h.changed; i++) {
        Delta key;
        memcpy(&key, points + i * sizeof(Delta), sizeof(Delta));
        if (key.index >= 1672 * 941 || (i && key.index <= last))
            return nullptr;
        last = key.index;
    }
    auto c = new Cue;
    c->changed = h.changed;
    c->sourceLayer = h.layer;
    c->flash = h.flash;
    c->particles.count = h.count;
    c->particles.params = h.params;
    c->particles.emitters = buffer(commands, bytes + sizeof(h));
    if (h.changed)
        c->pose = buffer(h.changed * sizeof(Delta), points);
    if (!c->particles.emitters || (h.changed && !c->pose)) {
        delete c;
        return nullptr;
    }
    return c;
}
