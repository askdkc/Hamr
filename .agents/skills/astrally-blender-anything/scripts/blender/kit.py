"""Blender building blocks for scene reconstructions. Runs inside Blender (tested on 5.3).

    import sys; sys.path.insert(0, '<skill>/scripts/blender')
    from kit import *
    reset(); sol = load_json('solution.json'); shell(sol); add_cameras(sol, load_json('look.json'))

Everything is in metres. Scenes are plain scripts, so re-running one rebuilds the room from scratch.
"""
import bpy, bmesh, json, math, os, random
from mathutils import Vector as V, Matrix as M, noise

_col = ['Room']; MATS = {}


def load_json(p): return json.load(open(p)) if p and os.path.exists(p) else {}


def reset(samples=128, res=(1920, 1080)):
    bpy.ops.wm.read_homefile(use_empty=True); MATS.clear(); s = bpy.context.scene; s.unit_settings.system = 'METRIC'
    r = s.render; r.engine = 'CYCLES'; r.resolution_x, r.resolution_y = res; c = s.cycles
    c.samples = samples; c.use_denoising = True; c.max_bounces = 14; c.diffuse_bounces = 10; c.sample_clamp_indirect = 8; c.use_light_tree = True; c.caustics_reflective = c.caustics_refractive = False
    s.view_settings.view_transform = 'Standard'                       # closest to a phone's own rendering; exposure is fitted per view
    w = bpy.data.worlds.new('World'); s.world = w; w.use_nodes = True
    for n in w.node_tree.nodes:
        if n.type == 'BACKGROUND': n.inputs[1].default_value = 0      # sealed room at night; raise this for daylight
    return s


def use_gpu():
    p = bpy.context.preferences.addons['cycles'].preferences
    for kind in ('OPTIX', 'CUDA', 'HIP', 'METAL', 'ONEAPI'):
        try: p.compute_device_type = kind
        except TypeError: continue
        p.refresh_devices(); g = [d for d in p.devices if d.type == kind]
        if g:
            for d in p.devices: d.use = d.type == kind
            bpy.context.scene.cycles.device = 'GPU'; return kind
    return 'CPU'


# ---------------------------------------------------------------- collections, materials
def collection(name):
    _col[0] = name; c = bpy.data.collections.get(name)
    if not c: c = bpy.data.collections.new(name); bpy.context.scene.collection.children.link(c)
    return c


def link(o): collection(_col[0]).objects.link(o); return o


def srgb(r, g, b):
    f = lambda c: c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    return f(r / 255), f(g / 255), f(b / 255), 1


def mat(name, color=(.5, .5, .5, 1), rough=.6, metal=0, spec=.5, sheen=0, coat=0, emit=None, strength=0, trans=0, ior=1.45, tex=None, scale=(1, 1, 1), bump=0, bump_scale=40, var=0, var_scale=3):
    """Principled material, cached by name. tex = image path; emit = colour, or 'tex' for screens and keyboards."""
    if name in MATS: return MATS[name]
    m = bpy.data.materials.new(name); m.use_nodes = True; N, L = m.node_tree.nodes, m.node_tree.links; b = next(n for n in N if n.type == 'BSDF_PRINCIPLED'); I = b.inputs
    for k, v in (('Base Color', color), ('Roughness', rough), ('Metallic', metal), ('Specular IOR Level', spec), ('Sheen Weight', sheen), ('Coat Weight', coat), ('Transmission Weight', trans), ('IOR', ior)): I[k].default_value = v
    tc = N.new('ShaderNodeTexCoord'); out = None
    if tex:
        mp = N.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = scale; L.new(tc.outputs['UV'], mp.inputs[0]); t = N.new('ShaderNodeTexImage'); t.image = bpy.data.images.load(os.path.abspath(tex), check_existing=True); L.new(mp.outputs[0], t.inputs[0]); out = t.outputs[0]
    if var:
        n = N.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = var_scale; n.inputs['Detail'].default_value = 6; L.new(tc.outputs['Object'], n.inputs['Vector'])
        r = N.new('ShaderNodeMapRange'); r.inputs['From Min'].default_value, r.inputs['From Max'].default_value, r.inputs['To Min'].default_value, r.inputs['To Max'].default_value = .3, .7, 1 - var, 1 + var; L.new(n.outputs[0], r.inputs[0])
        x = N.new('ShaderNodeMix'); x.data_type = 'RGBA'; x.blend_type = 'MULTIPLY'; x.inputs[0].default_value = 1; c = [i for i in x.inputs if i.type == 'RGBA']
        if out: L.new(out, c[0])
        else: c[0].default_value = color
        L.new(r.outputs[0], c[1]); out = next(o for o in x.outputs if o.type == 'RGBA')
    if out: L.new(out, I['Base Color'])
    if emit is not None:
        I['Emission Strength'].default_value = strength
        if emit == 'tex': L.new(out, I['Emission Color'])
        else: I['Emission Color'].default_value = emit
    if bump:
        n = N.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = bump_scale; L.new(tc.outputs['Object'], n.inputs['Vector']); p = N.new('ShaderNodeBump'); p.inputs['Strength'].default_value = bump; p.inputs['Distance'].default_value = .002; L.new(n.outputs[0], p.inputs['Height']); L.new(p.outputs[0], I['Normal'])
    MATS[name] = m; return m


def strip_light(name, color=(1, 1, 1, 1), strength=400, facing=(0, -1, 0), back=.05):
    """Emission that faces one way. A bare emissive tube near a wall burns a white patch onto the wall; a real
    LED strip sits on a backing and barely lights what is behind it. back = share that still leaks backwards."""
    m = mat(name, emit=color, strength=strength); N, L = m.node_tree.nodes, m.node_tree.links; b = next(n for n in N if n.type == 'BSDF_PRINCIPLED')
    g = N.new('ShaderNodeNewGeometry'); d = N.new('ShaderNodeVectorMath'); d.operation = 'DOT_PRODUCT'; d.inputs[1].default_value = V(facing).normalized(); L.new(g.outputs['Normal'], d.inputs[0])
    x = N.new('ShaderNodeMath'); x.operation = 'MAXIMUM'; x.inputs[1].default_value = back; L.new(d.outputs['Value'], x.inputs[0]); y = N.new('ShaderNodeMath'); y.operation = 'MULTIPLY'; y.inputs[1].default_value = strength; L.new(x.outputs[0], y.inputs[0]); L.new(y.outputs[0], b.inputs['Emission Strength']); return m


def tiles(name, pitch, origin=(0, 0), angle=0, color=(190, 180, 160), grout=(120, 108, 92), rough=.42, gap=.0027):
    """Square floor tiles lined up with the solved grid."""
    m = mat(name, rough=rough); N, L = m.node_tree.nodes, m.node_tree.links; b = next(n for n in N if n.type == 'BSDF_PRINCIPLED'); tc = N.new('ShaderNodeTexCoord')
    mp = N.new('ShaderNodeMapping'); mp.vector_type = 'TEXTURE'; mp.inputs['Location'].default_value = (*origin, 0); mp.inputs['Rotation'].default_value = (0, 0, angle); mp.inputs['Scale'].default_value = (pitch, pitch, 1); L.new(tc.outputs['Object'], mp.inputs[0])
    k = N.new('ShaderNodeTexBrick'); k.offset = 0
    for n_, v in (('Scale', 1), ('Brick Width', 1), ('Row Height', 1), ('Mortar Size', gap / pitch), ('Mortar Smooth', .2), ('Color1', srgb(*color)), ('Color2', srgb(*[c * .98 for c in color])), ('Mortar', srgb(*grout))): k.inputs[n_].default_value = v
    L.new(mp.outputs[0], k.inputs['Vector']); L.new(k.outputs['Color'], b.inputs['Base Color']); return m


# ---------------------------------------------------------------- geometry
def smooth(me): me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))


def mesh(name, vs, fs, m=None, uvs=None, shade=False, bevel=0, solid=0):
    me = bpy.data.meshes.new(name); me.from_pydata([tuple(v) for v in vs], [], fs); me.update()
    if uvs is not None:
        u = me.uv_layers.new(name='UVMap')
        for p in me.polygons:
            for li in p.loop_indices: u.data[li].uv = uvs[me.loops[li].vertex_index]
    if shade or bevel: smooth(me)
    if m: me.materials.append(m)
    o = link(bpy.data.objects.new(name, me))
    if solid: s = o.modifiers.new('Solid', 'SOLIDIFY'); s.thickness = solid; s.offset = 0
    if bevel: b = o.modifiers.new('Bevel', 'BEVEL'); b.width = bevel; b.segments = 2; b.limit_method = 'ANGLE'; o.modifiers.new('Normals', 'WEIGHTED_NORMAL')
    return o


def place(o, c, R=None, rz=0): o.matrix_world = M.Translation(c) @ (R.to_4x4() if R else M.Rotation(rz, 4, 'Z')); return o


def quad(name, p, m, uv=((0, 0), (1, 0), (1, 1), (0, 1))): return mesh(name, p, [(0, 1, 2, 3)], m, uv)


def box(name, c, size, m, rz=0, R=None, bevel=.003):
    x, y, z = [v / 2 for v in size]; vs = [(a, b, c_) for c_ in (-z, z) for a, b in ((-x, -y), (x, -y), (x, y), (-x, y))]
    o = mesh(name, vs, [(0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (3, 0, 4, 7), (4, 5, 6, 7), (3, 2, 1, 0)], m, bevel=bevel); u = o.data.uv_layers.new(name='UVMap'); d = [(size[0], size[2])] * 2 + [(size[1], size[2])] * 2 + [(size[0], size[1])] * 2
    for p, (a, b) in zip(o.data.polygons, d):
        for li, q in zip(p.loop_indices, ((0, 0), (a, 0), (a, b), (0, b))): u.data[li].uv = q
    return place(o, c, R, rz)


def tube(name, pts, r, m, closed=False, smooth_path=True):
    c = bpy.data.curves.new(name, 'CURVE'); c.dimensions = '3D'; c.bevel_depth = r; c.bevel_resolution = 3; c.use_fill_caps = True; c.resolution_u = 8
    if smooth_path:
        s = c.splines.new('BEZIER'); s.bezier_points.add(len(pts) - 1)
        for b, p in zip(s.bezier_points, pts): b.co = p; b.handle_left_type = b.handle_right_type = 'AUTO'
    else:
        s = c.splines.new('POLY'); s.points.add(len(pts) - 1)
        for b, p in zip(s.points, pts): b.co = (*p, 1)
    s.use_cyclic_u = closed; c.materials.append(m); return link(bpy.data.objects.new(name, c))


def lathe(name, profile, c, m, n=48, R=None):
    """Turn a (radius, height) profile: lamps, bowls, table legs, bottles."""
    vs = [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z) for r, z in profile for i in range(n)]; uv = [(i / n, j / max(1, len(profile) - 1)) for j in range(len(profile)) for i in range(n)]
    fs = [(j * n + i, j * n + (i + 1) % n, (j + 1) * n + (i + 1) % n, (j + 1) * n + i) for j in range(len(profile) - 1) for i in range(n)]
    if profile[0][0] > 1e-5: fs.append(tuple(range(n))[::-1])
    if profile[-1][0] > 1e-5: fs.append(tuple(range((len(profile) - 1) * n, len(profile) * n)))
    o = mesh(name, vs, fs, m, uv, True); e = o.modifiers.new('Edges', 'EDGE_SPLIT'); e.split_angle = math.radians(40); return place(o, c, R)


def grid(name, f, nu, nv, m, solid=0, uv=None):
    """Surface from f(u, v) -> xyz with u, v in 0..1: curtains, sheets, anything curved."""
    P = [(i / nu, j / nv) for j in range(nv + 1) for i in range(nu + 1)]; k = nu + 1
    return mesh(name, [f(*p) for p in P], [(j * k + i, j * k + i + 1, (j + 1) * k + i + 1, (j + 1) * k + i) for j in range(nv) for i in range(nu)], m, [uv(*p) if uv else p for p in P], True, solid=solid)


def lump(name, c, r, m, seed=0, amp=.12, freq=2, rz=0):
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=4, radius=1)
    for v in bm.verts: d = v.co.normalized(); k = 1 + (amp * noise.fractal(d * freq + V((seed * 7.3, seed, 0)), 1, 2, 4) if amp else 0); v.co = V((d.x * r[0] * k, d.y * r[1] * k, d.z * r[2] * k))
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); smooth(me); me.materials.append(m); return place(link(bpy.data.objects.new(name, me)), c, rz=rz)


def curtain(name, start, direction, normal, width, z0, z1, waves, m, depth=.035, seed=0, uv_per_m=1.0):
    rnd = random.Random(seed); ph = [rnd.uniform(-.25, .25) for _ in range(waves + 3)]; am = [rnd.uniform(.75, 1.2) for _ in range(waves + 3)]; d, n = V(direction).normalized(), V(normal).normalized()
    def f(u, v):
        x = u * waves; i = int(x); t = x - i; drop = 1 - v; p = ph[i] * (1 - t) + ph[i + 1] * t; a = am[i] * (1 - t) + am[i + 1] * t
        return V(start) + d * (u * width + .012 * noise.noise(V((u * 5, drop * 2, seed)))) + n * (depth * a * (math.cos(2 * math.pi * (x + p * drop)) + .18 * math.sin(6 * math.pi * x + seed) * drop)) + V((0, 0, z0 + (z1 - z0) * v))
    return grid(name, f, waves * 20, 50, m, .0012, lambda u, v: (u * width * 1.75 * uv_per_m, v * (z1 - z0) * uv_per_m))


class Surface:
    """Address a solved surface the way you measure it: metres along (u), up (v) and out from it."""
    def __init__(self, sol, name): q = sol['surfaces']['ground' if name == 'floor' else name]; self.o, self.u, self.v, self.n = (V(q[k]) for k in ('origin', 'u', 'v', 'normal')); self.R = M((self.u, self.v, self.u.cross(self.v))).transposed(); self.rz = math.atan2(self.u.y, self.u.x)
    def at(self, u, v=0, out=0): return self.o + self.u * u + self.v * v + self.n * out
    def uv(self, X): d = V(X) - self.o; return d.dot(self.u), d.dot(self.v)
    def panel(self, name, u0, u1, v0, v1, m, out=0): return quad(name, [self.at(u0, v0, out), self.at(u1, v0, out), self.at(u1, v1, out), self.at(u0, v1, out)], m, ((u0, v0), (u1, v0), (u1, v1), (u0, v1)))


def shell(sol, walls=None, floor=None, ceiling=None):
    """Walls, floor and ceiling of a solved room. walls = {name: material}; missing ones get plain paint."""
    collection('Shell'); r = sol['room']; C, H = r['corners'], r['height']; paint = mat('Wall paint', srgb(230, 224, 208), .65, bump=.15, bump_scale=55, var=.03, var_scale=1.3); g = next((g for g in sol['grids'] if g['surface'] in ('floor', 'ground')), None); out = []
    floor = floor or (tiles('Floor tiles', g['pitch'], g['origin'], g['angle']) if g else mat('Floor', srgb(170, 160, 145), .5))
    for k, n in enumerate(r['names']): a, b = C[k], C[(k + 1) % len(C)]; L = math.dist(a, b); out.append(quad(f'Wall {n}', [(*a, 0), (*b, 0), (*b, H), (*a, H)], (walls or {}).get(n, paint), ((0, 0), (L, 0), (L, H), (0, H))))
    out += [mesh('Floor', [(*c, 0) for c in C], [tuple(range(len(C)))], floor), mesh('Ceiling', [(*c, H) for c in C], [tuple(range(len(C)))[::-1]], ceiling or mat('Ceiling paint', srgb(228, 224, 212), .8))]
    for o in out: evidence(o, 'measured', 'solved with the cameras')
    return out


def box_from(sol, name, m, corners='{}.{}'):
    """A box from its marked corners: name.0-3 round the bottom, name.4-7 above them. Missing corners are filled in from
    the rest, and corners the solver itself doubts are left out when better ones exist."""
    err = {i: math.hypot(*sol['stderr'][corners.format(name, i)]) for i in range(8) if corners.format(name, i) in sol['points']}; mid = sorted(err.values())[len(err) // 2] if err else 0; good = {i for i in err if err[i] <= max(.05, 3 * mid)}
    P = {i: V(sol['points'][corners.format(name, i)]) for i in good}; lo, hi = [P[i] for i in P if i < 4], [P[i] for i in P if i > 3]
    if not hi or len(P) < 4: raise ValueError(f'{name}: mark at least four corners, one of them on top')
    col = {}; [col.setdefault(i % 4, []).append(p) for i, p in P.items()]; c = {k: V((sum(p.x for p in v) / len(v), sum(p.y for p in v) / len(v))) for k, v in col.items()}
    for k in range(4):
        if k not in c and all((k + j) % 4 in c for j in (1, 2, 3)): c[k] = c[(k + 1) % 4] + c[(k + 3) % 4] - c[(k + 2) % 4]
    if len(c) < 4: raise ValueError(f'{name}: needs three of the four vertical edges')
    a, b = (c[1] - c[0] + c[2] - c[3]) / 2, (c[3] - c[0] + c[2] - c[1]) / 2; z1 = sum(p.z for p in hi) / len(hi); z0 = sum(p.z for p in lo) / len(lo) if lo else 0; mid = sum(c.values(), V((0, 0))) / 4
    o = box(name, (*mid, (z0 + z1) / 2), (a.length, b.length, z1 - z0), m, math.atan2(a.y, a.x)); e = max(err[i] for i in P); return evidence(o, 'measured' if e < .15 else 'estimated', f'{len(P)} corners solved' + (f', {len(err) - len(P)} doubtful left out' if len(err) > len(P) else ''), e)


# ---------------------------------------------------------------- evidence
def evidence(o, status, basis='', error=None):
    """Say how you know. measured = solved or triangulated; estimated = placed by one view or a typical size; guessed = not visible in the video."""
    assert status in ('measured', 'estimated', 'guessed'), status
    o['evidence'] = status; o['basis'] = basis
    if error is not None: o['stderr_m'] = round(float(error), 4)
    return o


def write_evidence(path):
    """Table of every tagged object. Untagged objects are listed too, so nothing invented hides."""
    rows = [(o.get('evidence', 'UNTAGGED'), o.name, o.get('basis', ''), o.get('stderr_m')) for o in bpy.data.objects if o.type in ('MESH', 'CURVE', 'LIGHT') and not o.name.startswith('_')]; order = ['measured', 'estimated', 'guessed', 'UNTAGGED']
    with open(path, 'w', encoding='utf-8') as f:
        f.write('# Evidence\n\n' + ', '.join(f'{sum(r[0] == k for r in rows)} {k}' for k in order) + '\n\n| object | status | how we know | error |\n|---|---|---|---|\n')
        for s, n, b, e in sorted(rows, key=lambda r: (order.index(r[0]), r[1])): f.write(f"| {n} | {s} | {b} | {'' if e is None else f'±{e * 100:.1f} cm'} |\n")
    print('evidence:', {k: sum(r[0] == k for r in rows) for k in order})


# ---------------------------------------------------------------- daylight
def daylight(elevation, azimuth, sun=4.0, sky=(.55, .72, 1.0), sky_strength=.6, size_deg=.53):
    """Sun and sky from measure.sun(): degrees above the horizon, and degrees from +x towards +y. Raise size_deg for haze."""
    collection('Daylight'); d = bpy.data.lights.new('Sun', 'SUN'); d.energy = sun; d.angle = math.radians(size_deg); d.color = (1, .95, .86); o = link(bpy.data.objects.new('Sun', d)); e, a = math.radians(elevation), math.radians(azimuth)
    o.rotation_euler = V((math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))).to_track_quat('Z', 'Y').to_euler()
    for n in bpy.context.scene.world.node_tree.nodes:
        if n.type == 'BACKGROUND': n.inputs[0].default_value = (*sky, 1); n.inputs[1].default_value = sky_strength
    return o


# ---------------------------------------------------------------- soft things (each call steps the timeline)
def drape(cloths, lumps=(), solids=(), steps=72):
    """Drop flat cloths over small hidden lumps so gravity makes the folds. This reads as fabric; mounds made of
    noise read as rock, and heavily crumpled starts read as coral.
    cloths: dicts name, size (w, h), at (x, y), z (start height, just above the lumps), rot, mat, squeeze (.8),
            ripple (.03), bend (.5), thick (.006). lumps: (x, y, z, rx, ry, rz, rot). solids: objects to land on."""
    tmp = mat('_tmp'); col = []; keep = _col[0]; collection('_sim')
    for i, l in enumerate(lumps): col.append(lump('_lump', l[:3], l[3:6], tmp, i, .12, 2, l[6] if len(l) > 6 else 0))
    for o in [*col, *solids]: o.modifiers.new('_hit', 'COLLISION'); o.collision.thickness_outer = .004; o.collision.cloth_friction = 10
    jobs = []
    for q, c in enumerate(cloths):
        w, h = c['size']; res = c.get('res', .012); sq = c.get('squeeze', .82); rip = c.get('ripple', .03); R = M.Rotation(c.get('rot', 0), 3, 'Z')
        o = grid('_' + c['name'], lambda u, v: ((u - .5) * w, (v - .5) * h, 0), int(w / res), int(h / res), c['mat']); o.shape_key_add(name='rest'); k = o.shape_key_add(name='start')
        for i, p in enumerate(o.data.vertices):
            x, y, _ = p.co; s = R @ V(((x + .03 * noise.noise(V((x * 5, y * 5, q + 1)))) * sq, (y + .03 * noise.noise(V((x * 5, y * 5, q + 9)))) * sq, 0)); k.data[i].co = V((c['at'][0] + s.x, c['at'][1] + s.y, c['z'] + max(0, rip * (noise.fractal(V((x * 3.2, y * 3.2, q * 1.7)), 1, 2, 4) + .6))))
        k.value = 1; md = o.modifiers.new('Cloth', 'CLOTH'); s = md.settings; s.quality = 7; s.mass = .3; s.tension_stiffness = s.compression_stiffness = 12; s.shear_stiffness = 4; s.bending_stiffness = c.get('bend', .5); s.air_damping = 6; s.rest_shape_key = o.data.shape_keys.key_blocks['rest']
        t = md.collision_settings; t.distance_min = .006; t.friction = 14; t.use_self_collision = True; t.self_distance_min = .006; t.self_friction = 12; jobs.append((o, c))
    out = []
    for me, c in _run(jobs, steps):
        n = len(me.vertices); dx = c['at'][0] - sum(v.co.x for v in me.vertices) / n; dy = c['at'][1] - sum(v.co.y for v in me.vertices) / n
        for v in me.vertices: v.co.x += dx; v.co.y += dy            # the drop slides cloth sideways; put it back where it was measured
        o = link(bpy.data.objects.new(c['name'], me)); s = o.modifiers.new('Solid', 'SOLIDIFY'); s.thickness = c.get('thick', .006); s.offset = 1; b = o.modifiers.new('Sub', 'SUBSURF'); b.levels = b.render_levels = 1; out.append((keep, o))
    for o in col: bpy.data.objects.remove(o, do_unlink=True)
    for o in solids: o.modifiers.remove(o.modifiers['_hit'])
    return _rehome(out)


def inflate(cushions, steps=40):
    """Sew two flat sheets and inflate them. cushions: dicts name, size (w, h), thick, at (x, y, z), R (3x3), mat,
    pressure (~1.2; above ~3 the corners pinch into star points)."""
    keep = _col[0]; collection('_sim'); jobs = []
    for q, c in enumerate(cushions):
        w, h = c['size']; n = 56; nx, ny = max(10, int(n * w / max(w, h))), max(10, int(n * h / max(w, h))); vs, uv, fs, ix = [], [], [], {}
        for s in (1, -1):
            for j in range(ny + 1):
                for i in range(nx + 1):
                    e = i in (0, nx) or j in (0, ny)
                    if e and s < 0: ix[s, i, j] = ix[1, i, j]; continue
                    x, y = (i / nx - .5) * w, (j / ny - .5) * h; ix[s, i, j] = len(vs); uv.append((i / nx, j / ny)); vs.append((x + 60 + q * 2.5, y, 0 if e else s * .009 + .004 * noise.noise(V((x * 14 + q, y * 14, s * 3)))))
            for j in range(ny):
                for i in range(nx): f = (ix[s, i, j], ix[s, i + 1, j], ix[s, i + 1, j + 1], ix[s, i, j + 1]); fs.append(f if s > 0 else f[::-1])
        o = mesh('_' + c['name'], vs, fs, c['mat'], uv, True); md = o.modifiers.new('Cloth', 'CLOTH'); s = md.settings; s.quality = 8; s.mass = .2; s.tension_stiffness = s.compression_stiffness = 14; s.bending_stiffness = c.get('bend', .12); s.air_damping = 3; s.use_pressure = True; s.uniform_pressure_force = c.get('pressure', 1.2); s.effector_weights.gravity = 0; md.collision_settings.use_collision = False; jobs.append((o, c))
    out = []
    for me, c in _run(jobs, steps):
        A = [[v.co[k] for v in me.vertices] for k in range(3)]; m = [(max(a) + min(a)) / 2 for a in A]; k = min(1.6, max(.5, c['thick'] / max(1e-4, max(A[2]) - min(A[2]))))
        for v in me.vertices: v.co = V((v.co.x - m[0], v.co.y - m[1], (v.co.z - m[2]) * k))
        o = place(link(bpy.data.objects.new(c['name'], me)), c['at'], c.get('R')); b = o.modifiers.new('Sub', 'SUBSURF'); b.levels = 1; b.render_levels = 2; out.append((keep, o))
    return _rehome(out)


def _run(jobs, steps):
    s = bpy.context.scene; s.frame_start, s.frame_end = 1, steps + 5
    for o, _ in jobs: pc = next(m for m in o.modifiers if m.type == 'CLOTH').point_cache; pc.frame_start, pc.frame_end = 1, steps + 5
    for f in range(1, steps + 1): s.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get(); r = []
    for o, c in jobs: me = bpy.data.meshes.new_from_object(o.evaluated_get(dg)); smooth(me); r.append((me, c))
    for o, _ in jobs: bpy.data.objects.remove(o, do_unlink=True)
    s.frame_set(1); return r


def _rehome(pairs):
    t = bpy.data.collections['_sim']
    for k, o in pairs: t.objects.unlink(o); collection(k).objects.link(o)
    bpy.data.collections.remove(t); return [o for _, o in pairs]


def standing(normal, tilt=.2):
    """Rotation for a cushion that faces `normal` and leans back by `tilt` radians."""
    n = V(normal).normalized(); up = V((0, 0, 1)) * math.cos(tilt) - n * math.sin(tilt); x = up.cross(n).normalized(); return M((x, up, x.cross(up))).transposed()


def fur(o, count, length, m, children=0, radius=.0011):
    """Real strands. Keep them short: 4 to 12 mm reads as fleece or pile, 20 mm already reads as a pelt."""
    o.data.materials.append(m); s = o.modifiers.new('Fur', 'PARTICLE_SYSTEM').particle_system.settings
    s.type = 'HAIR'; s.count = count; s.hair_length = length; s.hair_step = 3; s.use_advanced_hair = True; s.brownian_factor = .008; s.factor_random = length * .16; s.normal_factor = length * .25; s.radius_scale = radius; s.root_radius = 1; s.tip_radius = .2; s.material = len(o.data.materials); s.display_percentage = 4
    if children: s.child_type = 'SIMPLE'; s.rendered_child_count = children; s.child_percent = 1; s.child_radius = .012; s.clump_factor = .25


# ---------------------------------------------------------------- cameras and phone look
def add_cameras(sol, look=None):
    """One camera per solved frame, plus Cam_walkthrough that replays the phone's path and exposure."""
    collection('Cameras (solved from video)'); S = bpy.context.scene; look = look or {}; ex = look.get('exposure', {}); w, h = sol['image_size']; fps = sol.get('extract_fps') or 4; S.render.fps = 30; out = {}; pq = None
    def cam(name): d = bpy.data.cameras.new(name); d.sensor_fit = 'VERTICAL'; d.sensor_height = 24; d.lens = sol['f'] / h * 24; d.clip_start = .02; d.display_size = .12; return link(bpy.data.objects.new(name, d))
    wc = cam('Cam_walkthrough'); wc.rotation_mode = 'QUATERNION'
    for k in sorted(sol['cameras'], key=int):
        c = sol['cameras'][k]; R = c['R']; mw = M.Translation(V(c['pos'])) @ M((R[0], [-v for v in R[1]], [-v for v in R[2]])).transposed().to_4x4(); t = (int(k) - 1) / fps
        o = cam(f'Cam_video_{int(k):03d}'); o.matrix_world = mw; o['frame'] = int(k); o['exposure'] = ex.get(k, 0.0); o['res_x'], o['res_y'] = w, h; out[int(k)] = o
        q = mw.to_quaternion(); q = -q if pq and pq.dot(q) < 0 else q; pq = q; f = round(t * 30) + 1; wc.location = mw.translation; wc.rotation_quaternion = q; wc.keyframe_insert('location', frame=f); wc.keyframe_insert('rotation_quaternion', frame=f)
        if ex: S.view_settings.exposure = ex.get(k, 0.0); S.view_settings.keyframe_insert('exposure', frame=f); S.frame_end = f
    S.camera = wc; S.frame_start = 1; S.frame_set(1); return out


def scan_reference(folder):
    """The scan, laid on the solve by scan.py, to model against. Never rendered and not listed in the evidence table."""
    keep = _col[0]; bpy.ops.wm.ply_import(filepath=os.path.abspath(os.path.join(folder, 'aligned.ply'))); o = bpy.context.object
    for c in list(o.users_collection): c.objects.unlink(o)
    collection('Scan (reference, not rendered)').objects.link(o); _col[0] = keep; o.name = '_scan'; o.hide_render = True; return o


def add_haze(look):
    """Lens haze fitted by fit_look.py, as a compositor group. Widths follow the render height (see render_views.py)."""
    hz = [h for h in look.get('haze', []) if max(h['rgb']) > 1e-4]
    if not hz: return
    S = bpy.context.scene; g = bpy.data.node_groups.new('Phone lens look', 'CompositorNodeTree'); g.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor'); N, L = g.nodes, g.links
    rl = N.new('CompositorNodeRLayers'); gl = N.new('CompositorNodeGlare'); I = gl.inputs; I['Type'].default_value = 'Bloom'; I['Quality'].default_value = 'High'; I['Threshold'].default_value = look['threshold']; I['Strength'].default_value = 0; I['Clamp'].default_value = True; I['Maximum'].default_value = look['clamp']
    L.new(rl.outputs['Image'], I['Image']); prev = rl.outputs['Image']
    def mix(a, b, kind):
        m = N.new('ShaderNodeMix'); m.data_type = 'RGBA'; m.blend_type = kind; m.clamp_result = False; m.inputs[0].default_value = 1; c = [i for i in m.inputs if i.type == 'RGBA']; L.new(a, c[0])
        if isinstance(b, tuple): c[1].default_value = b
        else: L.new(b, c[1])
        return next(o for o in m.outputs if o.type == 'RGBA')
    for h in hz:
        b = N.new('CompositorNodeBlur'); b.name = f"Haze {h['sigma']:.3f}"; b['size_frac'] = h['sigma'] * 2.12; b.inputs['Type'].default_value = 'Gaussian'; L.new(gl.outputs['Highlights'], b.inputs['Image']); prev = mix(prev, mix(b.outputs[0], (*h['rgb'], 1), 'MULTIPLY'), 'ADD')
    o = N.new('NodeGroupOutput'); L.new(prev, o.inputs[0]); S.compositing_node_group = g; scale_haze(S.render.resolution_y)


def scale_haze(height):
    g = getattr(bpy.context.scene, 'compositing_node_group', None)
    for n in (g.nodes if g else ()):
        if 'size_frac' in n.keys(): n.inputs['Size'].default_value = (n['size_frac'] * height,) * 2


def save(path): bpy.ops.file.pack_all(); bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(path)); print('saved', path, len(bpy.data.objects), 'objects')
