"""Stillwater Pass | procedural environment in metres. Run from this directory with Blender 5.3."""

import math
import random
from math import cos, pi, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene
D = bpy.data
S.render.engine = "CYCLES"
S.render.resolution_percentage = 100
S.render.resolution_x = 1600
S.render.resolution_y = 800
S.render.fps = 24
S.frame_start = 1
S.frame_end = 48
S.view_settings.view_transform = "AgX"
S.view_settings.look = "AgX - Medium High Contrast"
S.render.image_settings.file_format = "PNG"
S.render.image_settings.color_mode = "RGB"
S.unit_settings.system = "METRIC"
S.world = D.worlds.new("Luminous morning")
S.world.use_nodes = True
random.seed(553)
rng = np.random.default_rng(112)
R = random.uniform


def collection(name):
    global col
    col = D.collections.new(name)
    S.collection.children.link(col)


def obj(name, data=None, parent=None):
    o = D.objects.new(name, data)
    col.objects.link(o)
    o.parent = parent
    return o


collection("00 • Camera and motion")
root = obj("Travel • inverse camera dolly")
root.empty_display_size = 0.4
bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
for f, loc in [(1, (0, 0, 0)), (48, (-2.6, -4.8, 0.53))]:
    root.location = loc
    root.keyframe_insert(data_path="location", frame=f)
S.frame_set(1)


def camera(name, pos, at, focal):
    c = obj(name, D.cameras.new(name))
    c.location = pos
    c.rotation_euler = (Vector(at) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
    c.data.lens = focal
    c.data.clip_end = 6000
    c.data.clip_start = 0.05
    c.data.passepartout_alpha = 1
    return c


cams = [
    camera("01 • Crossing", (0, -28, 3.1), (0, 12, 2.25), 39),
    camera("02 • Waterline", (1, -15, 1.12), (5, 12, 2.25), 43),
    camera("03 • Lantern", (8.7, -3.8, 2.92), (7.85, 10.2, 2.8), 37),
    camera("04 • Approach", (-12, -31, 12), (3.7, 12, -1.1), 42),
]
S.camera = cams[0]


def graph(mat):
    global nodes, link
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    link = mat.node_tree.links.new


def node(kind, x, y, **kwargs):
    n = nodes.new("ShaderNode" + kind)
    n.location = x, y
    for k, v in kwargs.items():
        setattr(n, k, v)
    return n


def inp(n, i, value):
    if isinstance(value, bpy.types.NodeSocket):
        link(value, n.inputs[i])
    else:
        n.inputs[i].default_value = value


def op(mode, a, b, x, y):
    n = node("Math", x, y, operation=mode)
    inp(n, 0, a)
    inp(n, 1, b)
    return n.outputs[0]


def ramp(a, keys, x, y):
    n = node("ValToRGB", x, y)
    inp(n, 0, a)
    e = n.color_ramp.elements
    e.remove(e[1])
    for i, (t, c) in enumerate(keys):
        q = e.new(t) if i else e[0]
        q.position = t
        q.color = (*c, 1)
    return n.outputs[0]


def add(a, b, x, y, fac=1, mode="ADD"):
    n = node("MixRGB", x, y, blend_type=mode)
    inp(n, 0, fac)
    inp(n, 1, a)
    inp(n, 2, b)
    return n.outputs[0]


def emission(color, x=0, y=0):
    n = node("Emission", x, y)
    inp(n, 0, color)
    return n.outputs[0]


def surface(a, x=300, y=0):
    inp(node("OutputMaterial", x, y), 0, a)


def mat(name, c, emit=0, rough=0.7):
    m = D.materials.new(name)
    m.diffuse_color = (*[min(1, v) for v in c], 1)
    graph(m)
    if emit:
        surface(emission((*[v * emit for v in c], 1)))
    else:
        n = node("BsdfPrincipled", 0, 0)
        inp(n, 0, (*c, 1))
        inp(n, "Roughness", rough)
        surface(n.outputs[0])
    return m


def mesh(name, vs, fs, m=None, parent=root):
    me = D.meshes.new(name)
    me.from_pydata(vs, [], fs)
    me.update()
    o = obj(name, me, parent)
    if m:
        me.materials.append(m)
    return o


def poly(name, vs, fs, mats, ids, parent=root):
    o = mesh(name, vs, fs, None, parent)
    for m in mats:
        o.data.materials.append(m)
    o.data.polygons.foreach_set("material_index", np.array(ids, "i"))
    return o


def land(x, y):
    return (
        1.5 * np.exp(-((x - 11) ** 2 / 72 + (y - 17) ** 2 / 60))
        + 3.8 * np.exp(-((x - 25) ** 2 / 194 + (y - 22) ** 2 / 170))
        + 0.45 * np.sin(x * 0.73 + y * 0.42) * np.cos(y * 0.83) * 0.52
        + 0.09 * np.sin(x * 3 + y * 0.56) * np.cos(y * 3)
        - 0.70
    )


S.cycles.max_bounces = 4
S.cycles.diffuse_bounces = 1
S.cycles.glossy_bounces = 2
S.render.use_persistent_data = True
S.cycles.use_adaptive_sampling = False
S.cycles.sample_clamp_indirect = 4.0
S.cycles.use_animated_seed = False


def area(name, p, at, energy, c, size):
    o = obj(name, D.lights.new(name, "AREA"), root)
    o.data.energy = energy
    o.data.color = c
    o.data.shape = "DISK"
    o.data.size = size
    o.location = p
    o.rotation_euler = (Vector(at) - Vector(p)).to_track_quat("-Z", "Y").to_euler()


def sun(name, vec, power, rgb, ang):
    lamp = obj(name, D.lights.new(name, "SUN"))
    lamp.data.energy = power
    lamp.data.angle = ang
    lamp.data.color = rgb
    lamp.rotation_euler = Vector(vec).to_track_quat("Z", "Y").to_euler()
    return lamp


def vec(mode, a, b, x, y):
    m = node("VectorMath", x, y, operation=mode)
    inp(m, 0, a)
    inp(m, 1, b)
    return m.outputs[0]


def noise3(p, scale, detail, rough, x, y, warp=0):
    n = node("TexNoise", x, y)
    inp(n, 0, p)
    inp(n, "Scale", scale)
    inp(n, "Detail", detail)
    inp(n, "Roughness", rough)
    inp(n, "Distortion", warp)
    return n.outputs[0]


def bumpmap(h, strength, d, x, y, norm=None):
    n = node("Bump", x, y)
    inp(n, "Height", h)
    inp(n, "Strength", strength)
    inp(n, "Distance", d)
    if norm is not None:
        inp(n, "Normal", norm)
    return n.outputs[0]


def tex(x=-1350, y=100):
    return node("TexCoord", x, y).outputs["Object"]


def axis(p, i, x, y):
    a = node("SeparateXYZ", x, y)
    inp(a, 0, p)
    return a.outputs[i]


def mul(a, b, x, y):
    return op("MULTIPLY", a, b, x, y)


def interpolate_color(a, b, f, x, y):
    return add(a, b, x, y, f, "MIX")


def fresh(name):
    m = D.materials.new(name)
    graph(m)
    return m


def matte(c, norm=None):
    b = node("BsdfDiffuse", 240, 0)
    inp(b, 0, c)
    if norm is not None:
        inp(b, "Normal", norm)
    surface(b.outputs[0], 510)


def noemit(m):
    if hasattr(m.cycles, "emission_sampling"):
        m.cycles.emission_sampling = "NONE"


# Separate the solar disk above the notch from broad sky irradiance.
collection("01 • Moraine dawn")
graph(S.world)
v = node("NewGeometry", -1920, 100).outputs["Incoming"]
z = mul(axis(v, 2, -1740, 200), -3.75, -1540, 500)
air = ramp(
    z,
    [
        (0, (3.6, 1.35, 0.48)),
        (0.23, (2.8, 1.15, 0.51)),
        (0.41, (1.19, 0.83, 0.73)),
        (0.61, (0.32, 0.52, 0.84)),
        (0.83, (0.103, 0.285, 0.611)),
        (1, (0.061, 0.186, 0.362)),
    ],
    -1160,
    600,
)
sunpos = Vector((-0.172, 1, 0.087)).normalized()
d = node("VectorMath", -1400, 10, operation="DISTANCE")
inp(d, 0, v)
inp(d, 1, -sunpos)
h = d.outputs["Value"]
glow = ramp(
    h,
    [
        (0, (140, 100, 52)),
        (0.005, (117, 82, 39)),
        (0.006, (22, 11, 3.3)),
        (0.017, (10.1, 4.4, 1.35)),
        (0.045, (2.2, 0.73, 0.12)),
        (0.12, (0.683, 0.205, 0.06)),
        (0.35, (0, 0, 0)),
    ],
    -1090,
    175,
)
u = vec("MULTIPLY", v, (1.4, 1.7, 4.6), -1620, -350)
c1 = noise3(u, 4.4, 8, 0.59, -1350, -390, 0.5)
c2 = noise3(u, 15, 6, 0.6, -1350, -760, 0.16)
cc = op("ADD", mul(c2, 0.28, -1070, -725), c1, -880, -460)
height = op("MINIMUM", op("MAXIMUM", z, 0, -1170, 960), 0.57, -907, 950)
clouds = op("ADD", cc, mul(height, 0.13, -690, 930), -530, -420)
cover = ramp(
    clouds, [(0.66, (0, 0, 0)), (0.717, (0.69, 0.69, 0.69)), (0.746, (1, 1, 1))], -290, -520
)
cl = ramp(
    clouds,
    [
        (0.635, (2.86, 1.43, 0.91)),
        (0.72, (2.14, 1.06, 0.65)),
        (0.75, (0.87, 0.58, 0.5)),
        (0.813, (0.235, 0.235, 0.289)),
        (0.9, (0.102, 0.144, 0.201)),
    ],
    -320,
    -150,
)
sky = add(interpolate_color(air, cl, cover, 60, 430), glow, 305, 380)
bg = node("Background", 820, 180)
# Indirect diffuse lighting uses the blue hemisphere. Reflected rays keep the solar disk.
path = node("LightPath", 220, -180)
inp(bg, 0, interpolate_color(sky, (0.39, 0.49, 0.655, 1), path.outputs["Is Diffuse Ray"], 560, 180))
inp(node("OutputWorld", 1070, 180), 0, bg.outputs[0])
S.world.cycles.sampling_method = "NONE"
key = sun("Alpenglow", (-0.172, 1, 0.087), 7.1, (1, 0.565, 0.258), 0.016)
key.visible_glossy = False
glance = sun("Valley bounce", (-0.89, 0.08, 0.31), 3.01, (1, 0.668, 0.34), 0.176)
glance.visible_glossy = False
sun("Sky dome • fill", (-0.44, -0.68, 1), 0.88, (0.72, 0.84, 1), 0.85)


# Ridge synthesis. Integer lattice values and continuous, warped multi-scale drainage fields.
def noise(x, y, n, m=None):
    if m is None:
        m = n
    x = x * n
    y = y * m
    i = np.floor(x).astype("i")
    j = np.floor(y).astype("i")
    u = x - i
    v = y - j
    i -= i.min()
    j -= j.min()
    a = rng.uniform(-1, 1, (j.max() + 2, i.max() + 2))
    u = u * u * (3 - 2 * u)
    v = v * v * (3 - 2 * v)
    return (1 - u) * ((1 - v) * a[j, i] + v * a[j + 1, i]) + u * (
        (1 - v) * a[j, i + 1] + v * a[j + 1, i + 1]
    )


def sat(x):
    return np.clip(x, 0, 1)


def grid(name, x, y, z, material, attr=None):
    ny, nx = x.shape
    i = np.arange(nx * ny, dtype="i").reshape(ny, nx)[:-1, :-1].ravel()
    xyz = np.stack([x, y, z], -1).astype("f").reshape(-1, 3)
    ids = np.stack((i, i + 1, i + nx + 1, i + nx), 1)
    me = D.meshes.new(name)
    me.vertices.add(len(xyz))
    me.loops.add(ids.size)
    me.polygons.add(len(i))
    me.vertices.foreach_set("co", xyz.ravel())
    me.loops.foreach_set("vertex_index", ids.ravel())
    me.polygons.foreach_set("loop_start", np.arange(0, ids.size, 4, dtype="i"))
    me.update()
    me.materials.append(material)
    if attr is not None:
        a = me.color_attributes.new(name="Geology", type="FLOAT_COLOR", domain="POINT")
        a.data.foreach_set(
            "color", np.column_stack((attr.reshape(-1, 3), np.ones(len(xyz)))).astype("f").ravel()
        )
    return obj(name, me, root)


def blurred(z, s):
    return sum(np.roll(z, delta, axis=ax) for delta in (-s, s) for ax in (0, 1)) * 0.25


collection("02 • Gneiss, ice and hanging valleys")
rocklight = fresh("Alpine geology • snow and fissures")
noemit(rocklight)
a = node("VertexColor", -620, 310, layer_name="Geology").outputs[0]
p = tex()
grit = noise3(vec("MULTIPLY", p, (1, 0.67, 0.47), -1060, -100), 0.57, 4, 0.62, -820, -160, 0.18)
vein = ramp(
    grit,
    [
        (0.21, (0.56, 0.56, 0.59)),
        (0.42, (0.87, 0.85, 0.84)),
        (0.57, (1.03, 1.04, 1.04)),
        (0.67, (1.22, 1.19, 1.13)),
    ],
    -560,
    -150,
)
surface(emission(add(a, vein, -250, 110, 1, "MULTIPLY")))


def massif(k, depth, nx, ny, profile, span):
    x, y = np.meshgrid(np.linspace(-0.69, 1.04, nx), np.linspace(-span, 0.086, ny))
    # Multiple intersecting spurs with a common summit. The large silhouette stays directed.
    warp = (
        0.018 * noise(x, y, 18, 11) + 0.005 * noise(x, y, 63, 32) + 0.0017 * noise(x, y, 150, 110)
    )
    a = x + 0.165 * y + warp * 0.61
    v = y + 0.035 * noise(x, y, 8, 5) + 0.009 * noise(x, y, 45, 20)
    base = np.interp(a, *zip(*profile, strict=True))
    detail = 0
    gain = 1
    for n in [24, 48, 96, 192, 384, 768]:
        r = noise(a + 0.07 * v, v, n, n * 0.46)
        ridge = 0.56 - abs(r)
        detail += gain * ridge * 0.023 * (0.38 + 0.62 * sat(1 - abs(v) * 4))
        gain *= 0.56
    prom = sat(base / 0.126)
    scarp = np.maximum(0, -v) * (0.84 + noise(a, y, 12, 6) * 0.17) + np.maximum(0, v) * 1.32
    z = base + detail * (0.23 + 0.85 * prom) - scarp * (0.54 + 0.46 * prom)
    z += noise(x, y, 700, 470) * 0.00086
    z = np.where(z > 0, z, -0.004)
    z[:1] = -0.009
    z[-1:] = -0.008
    # Approximate long-range direct visibility and sky occlusion along the height field.
    sy, sx = y[1, 0] - y[0, 0], x[0, 1] - x[0, 0]
    dy, dx = np.gradient(z, sy, sx)
    inv = 1 / np.sqrt(1 + dx * dx + dy * dy)
    direct = sat((0.89 * dx - 0.21 * dy + 0.36) * inv)
    shade = np.zeros_like(z)
    for r in [1, 2, 3, 5, 7, 10, 14, 19, 25, 32, 41, 54, 73, 100, 143]:
        other = np.roll(z, (-round(0.22 * r * sx / sy), r), axis=(0, 1))
        shade = np.maximum(shade, (other - z) / (r * sx))
    ao = sat(0.84 + sum((z - blurred(z, r)) / (r * sx) * 0.21 for r in [1, 3, 7, 15]))
    direct *= 0.07 + 0.93 * sat((0.54 - shade) * 5.35)
    gully = (blurred(z, 5) - z) / (5 * sx)
    ice = sat(
        (
            z
            - 0.117
            + inv * 0.048
            + 0.023 * gully
            + noise(x, y, 140) * 0.008
            + noise(x, y, 460) * 0.005
        )
        * 85
    )
    snow = ice * sat((inv - 0.42 + 0.14 * noise(x, y, 340) + 0.15 * sat(gully)) * 5)
    if k >= 2:
        snow *= 0
    # Jointed strata follow sloping bedding planes instead of a uniform face texture.
    bedding = np.sin((x - 0.31 * z + 0.63 * y + warp * 0.75) * 480 + 0.63 * noise(x, y, 136))
    direct *= 0.93 + 0.14 * bedding
    stain = (
        0.46
        + 0.25 * noise(x + z * 0.24, y + z, 102, 46)
        + 0.13 * noise(x, y + z, 400)
        + 0.15 * noise(x + z, y, 24)
    )
    band = sat(0.5 + 0.5 * np.sin(z * 1500 + x * 410 + warp * 310 + noise(x, y, 230) * 2))
    albedo = (stain + 0.25 * band)[..., None] * [0.162, 0.155, 0.147]
    forest = sat((0.074 - z) * 65) * sat((inv - 0.26) * 3.5) * (0.82 + 0.18 * noise(x, y, 83))
    albedo = albedo * (1 - forest[..., None]) + forest[..., None] * [0.023, 0.05, 0.032]
    albedo = albedo * (1 - snow[..., None]) + snow[..., None] * [0.86, 0.92, 0.98]
    illum = (0.125 + 0.875 * ao)[..., None] * [0.385, 0.548, 0.85] + direct[..., None] * [
        5.23,
        2.37,
        0.91,
    ]
    rgb = illum * albedo
    fogscale = [0.64, 0.095, 0.097, 0.02][k]
    cloud = 1 + 0.36 * noise(x, y, 15) + 0.26 * noise(x + z, y, 67) + 0.15 * noise(x, y, 220)
    amount = fogscale + (1.12 if k < 2 else 0.27) * np.exp(-np.maximum(z, 0) * 27) * cloud
    haze = 1 - np.exp(-amount)
    amber = np.exp(-(((x + 0.172) / 0.24) ** 2 + ((z - 0.08) / 0.21) ** 2))
    air = np.array([0.206, 0.289, 0.431]) + amber[..., None] * [1.27, 0.515, 0.133]
    if k == 0:
        rgb = 0.45 * rgb + 0.55 * blurred(rgb, 1)
    rgb = rgb * (1 - haze[..., None]) + air * haze[..., None]
    rgb += np.exp(-((x + 0.172) ** 2 + (z - 0.087) ** 2) / 0.006)[..., None] * [1.21, 0.52, 0.13]
    # Local horizontal displacement breaks vertical walls into projecting buttresses.
    xx = x + 0.0009 * noise(x, y, 120) + 0.00037 * noise(x, y, 250)
    yy = 1 + y + 0.0016 * noise(x, y, 89) + 0.00052 * noise(x, y, 242)
    o = grid(
        f"Glacial divide {k}",
        xx * depth,
        yy * depth - 28,
        z * depth,
        rocklight,
        np.maximum(rgb, 0),
    )
    o.visible_shadow = False


massif(
    0,
    2380,
    1430,
    201,
    [
        (-0.7, 0.13),
        (-0.47, 0.115),
        (-0.39, 0.142),
        (-0.29, 0.101),
        (-0.25, 0.118),
        (-0.175, 0.042),
        (-0.117, 0.081),
        (-0.086, 0.079),
        (0.042, 0.155),
        (0.12, 0.093),
        (0.21, 0.126),
        (0.25, 0.125),
        (0.32, 0.129),
        (0.43, 0.105),
        (0.62, 0.134),
        (0.86, 0.175),
        (1.1, 0.123),
    ],
    0.31,
)
massif(
    1,
    1210,
    2520,
    381,
    [
        (-0.7, 0.18),
        (-0.49, 0.106),
        (-0.435, 0.138),
        (-0.371, 0.072),
        (-0.343, 0.097),
        (-0.282, 0.045),
        (-0.215, 0.032),
        (-0.178, 0.017),
        (-0.115, 0.047),
        (-0.088, 0.071),
        (-0.047, 0.083),
        (-0.033, 0.123),
        (-0.021, 0.114),
        (0.014, 0.143),
        (0.027, 0.166),
        (0.039, 0.151),
        (0.066, 0.18),
        (0.082, 0.159),
        (0.104, 0.155),
        (0.131, 0.101),
        (0.165, 0.091),
        (0.24, 0.127),
        (0.276, 0.111),
        (0.32, 0.151),
        (0.43, 0.108),
        (0.63, 0.114),
        (0.89, 0.18),
        (1.1, 0.1),
    ],
    0.287,
)
massif(
    2,
    548,
    1240,
    171,
    [
        (-0.7, 0.14),
        (-0.475, 0.086),
        (-0.34, 0.049),
        (-0.21, 0.018),
        (-0.142, 0.032),
        (-0.085, 0.031),
        (-0.023, 0.052),
        (0.05, 0.065),
        (0.148, 0.025),
        (0.243, 0.04),
        (0.35, 0.071),
        (0.453, 0.09),
        (0.54, 0.15),
        (0.63, 0.095),
        (0.89, 0.086),
        (1.1, 0.078),
    ],
    0.168,
)


def airlight(a):
    # Perspective in the bank across the lake, with a low band of wind-streaked mist.
    pos = node("NewGeometry", -1520, -750).outputs["Position"]
    h = axis(pos, 2, -1260, -1100)
    wind = noise3(
        vec("MULTIPLY", pos, (0.063, 0.059, 0.46), -1250, -780), 1.34, 5, 0.58, -930, -840, 0.37
    )
    t = op("ADD", mul(h, 0.096, -710, -1300), mul(wind, 0.62, -620, -885), -368, -872)
    fog = ramp(
        t,
        [
            (0, (0.32, 0.32, 0.32)),
            (0.32, (0.112, 0.112, 0.112)),
            (0.62, (0.052, 0.052, 0.052)),
            (0.98, (0.025, 0.025, 0.025)),
        ],
        10,
        -735,
    )
    direction = node("VectorMath", -510, -1630, operation="NORMALIZE")
    inp(direction, 0, vec("ADD", pos, (0, 28, 0), -880, -1620))
    dst = node("VectorMath", -206, -1600, operation="DISTANCE")
    inp(dst, 0, direction.outputs[0])
    inp(dst, 1, sunpos)
    tone = ramp(
        dst.outputs["Value"],
        [
            (0, (4.8, 2.21, 0.74)),
            (0.12, (1.26, 0.714, 0.41)),
            (0.28, (0.42, 0.43, 0.58)),
            (0.51, (0.24, 0.32, 0.48)),
        ],
        120,
        -1400,
    )
    mist = emission(add(tone, fog, 491, -750, 1, "MULTIPLY"), 822, -575)
    total = node("AddShader", 1301, 0)
    inp(total, 0, a)
    inp(total, 1, mist)
    return total.outputs[0]


collection("03 • Rock pools and tarn")


def ground(name, c1, c2):
    m = fresh(name)
    p = tex()
    coarse = noise3(p, 1.53, 6, 0.59, -860, 180, 0.26)
    h = noise3(p, 30, 3, 0.52, -860, -320)
    c = ramp(coarse, [(0.27, c1), (0.73, c2)], -540, 260)
    if name == "Fir duff":
        d = node("BsdfDiffuse", 120, 32)
        inp(d, 0, c)
        surface(airlight(d.outputs[0]), 1530)
        noemit(m)
    else:
        matte(c, bumpmap(h, 0.56, 0.008, -230, -100))
    return m


earth = ground("Peat and moss", (0.014, 0.012, 0.007), (0.125, 0.126, 0.037))
xx, yy = np.meshgrid(np.linspace(-20, 42, 382), np.linspace(-26, 49, 432))
zz = land(xx, yy) + noise(xx, yy, 4) * 0.044
# The visible bank flattens to a continuous eroded apron below the datum.
mud = land(xx, yy)
zz -= sat((-mud - 0.035) * 1.68) * (
    0.38 + sat(((xx - 11) / 19) ** 2 + ((yy - 17) / 21) ** 2 - 0.32) * 2.41
)
zz += 0.076 * noise(xx, yy, 1.3) * sat(-mud * 4)

peninsula = grid("Cove • scree and moss", xx, yy, zz, earth)


def farz(x, y):
    h = abs(x + 13) / 97
    coast = 105 + sin(x * 0.13) * 8 + cos(x * 0.28) * 1.8 + sin(x * 1.23) * 0.4 - 7 * h
    d = y - coast
    return max(-1, min(1, d * 0.19)) * (
        0.48
        + min(max(0, 90 - abs(d - 42)), max(0, d), 54)
        * (0.009 + 0.034 * h)
        * (1 + 0.51 * sin(x * 0.098 + y * 0.053) + 0.25 * sin(y * 0.24 + x * 0.19))
        + 0.21 * sin(x * 0.5 + y * 0.56)
        + 0.11 * cos(x * 0.86)
    )


xx, yy = np.meshgrid(np.linspace(-245, 345, 920), np.linspace(60, 318, 166))
zz = np.vectorize(farz, otypes=[float])(xx, yy)
grid("Opposite bank", xx, yy, zz, ground("Fir duff", (0.008, 0.019, 0.011), (0.04, 0.06, 0.025)))
# Tree meshes use whorls of branches, branching side shoots and overlapping needle sprays.
collection("04 • Subalpine forest")


def foliage(name, c, extra=0):
    m = fresh(name)
    noemit(m)
    fac = node("ObjectInfo", -610, 70).outputs["Random"]
    clr = ramp(fac, [(0, tuple(v * 0.66 for v in c)), (1, tuple(v * 1.42 for v in c))], -370, 120)
    leaf = node("BsdfDiffuse", 0, 350)
    inp(leaf, 0, clr)
    end = leaf.outputs[0]
    if extra:
        addglow = node("AddShader", 310, 210)
        inp(addglow, 0, end)
        inp(addglow, 1, emission((*[extra * v for v in c], 1), 0, -50))
        end = addglow.outputs[0]
    if name == "Distant firs" or name == "Fir duff":
        end = airlight(end)
    surface(end, 1890)
    return m


bark = foliage("Scaly bark", (0.123, 0.059, 0.023))
fir = [bark] + [
    foliage(f"Fir • {i}", c, 0.20)
    for i, c in enumerate(
        [(0.019, 0.049, 0.023), (0.043, 0.085, 0.031), (0.079, 0.124, 0.046), (0.128, 0.175, 0.044)]
    )
]
gold = [bark] + [
    foliage(f"Larch • {i}", c, 0.24)
    for i, c in enumerate(
        [(0.12, 0.057, 0.009), (0.26, 0.107, 0.01), (0.37, 0.202, 0.013), (0.46, 0.258, 0.017)]
    )
]
distant = [foliage("Distant firs", (0.037, 0.058, 0.049), 0.71)] * 5


def tree_model(tree_id, detail, amber=False):
    # Model on a ten metre scale. Branch lengths depend on the local light gap.
    vs = []
    fs = []
    ids = []

    def tri(a, b, c, k):
        j = len(vs)
        vs.extend((a, b, c))
        fs.append((j, j + 1, j + 2))
        ids.append(k)

    lean = R(-0.28, 0.28)
    sweep = R(-0.12, 0.12)

    def main(h):
        return Vector(
            (lean * h * h * 0.01 + 0.029 * sin(h * 1.1), sweep * h * 0.1 + 0.035 * cos(h * 0.86), h)
        )

    def tube(a, b, r, end, k, num=5):
        d = (b - a).normalized()
        p = d.orthogonal().normalized()
        q = d.cross(p)
        i = len(vs)
        for j in range(num):
            v = p * cos(j * 2 * pi / num) + q * sin(j * 2 * pi / num)
            vs.extend([a + v * r, b + v * end])
        for j in range(num):
            u = i + 2 * j
            v = i + 2 * ((j + 1) % num)
            fs.append((u, v, v + 1, u + 1))
            ids.append(k)

    depth = 13 if detail == 2 else 4
    for i in range(depth):
        f = i / depth
        tube(
            main(i * 10 / depth - 0.12),
            main((i + 1) * 10 / depth),
            0.132 * (1 - f) ** 1.1,
            0.132 * (1 - (i + 1) / depth) ** 1.1 + 0.003,
            0,
            8 if detail == 2 else 4,
        )
    low = R(1.1, 2.65) if detail else 0.48
    width = R(1.12, 1.93) if detail else 1.69
    a = R(0, 6.28)
    n = [28, 66, 131][detail]
    for j in range(n):
        a += R(2.12, 2.78)
        u = (j + R(-0.42, 0.42)) / n
        z = low + u * (10 - low)
        if random.random() < 0.09 * (1 - u):
            continue
        d = Vector((cos(a), sin(a), 0))
        w = Vector((-sin(a), cos(a), 0))
        v = Vector((0, 0, 1))
        base = main(z)
        length = width * (1 - u) ** 0.73 * R(0.58, 1.25) + 0.05
        bend = R(-0.6, 0.15) * (1 - u) + 0.12 * u

        def point(t, base=base, length=length, d=d, v=v, bend=bend):
            return base + length * (d * t + v * (bend * t + 0.22 * t**3))

        tint = random.choice([1, 1, 2, 2, 2, 3])
        if detail == 0:
            tip = point(1)
            b = point(0.6) - v * 0.51
            for side in (-1, 1):
                tri(base + v * 0.41, b + w * 0.43 * side, tip, tint)
                tri(base + v * 0.36, b + w * 0.43 * side, base - v * 0.46, tint)
            continue
        if detail > 1:
            tube(base, point(0.55), 0.029 * (1 - u) + 0.008, 0.012, 0, 3)
            tube(point(0.55), point(1), 0.014, 0.003, 0, 3)
        else:
            tri(base + v * 0.13, point(1), base - v * 0.18, 1)
        n2 = int(6 + length * 4) if detail == 2 else 4
        for side in [-1, 1]:
            for j2 in range(n2):
                t = (j2 + R(0.15, 0.9)) / n2
                attach = point(t)
                size = length * (0.136 + 0.26 * (1 - t)) * R(0.62, 1.25)
                vec2 = w * side * R(0.54, 1.1) + d * R(0.25, 0.95) - v * R(0.08, 0.72)
                tip = attach + size * vec2
                k = min(4, tint + int(t > 0.8 and random.random() < 0.61))
                if detail == 1:
                    tri(attach + v * 0.11, tip, point(t + 0.24) - v * size * 0.41, k)
                    tri(attach, tip, tip - v * 0.23, k)
                    continue
                tri(attach, tip, attach + 0.105 * d + v * 0.022, k)
                for h in range(6):
                    f = (h + 0.1) / 6
                    origin = attach + size * vec2 * f
                    blade_length = (size * 0.48 + 0.079) * R(0.59, 1.22) * (1 - 0.46 * f)
                    end = origin + blade_length * (
                        d * (0.68 if h % 2 else -0.23)
                        + side * w * R(0.41, 0.71)
                        - v * R(0.19, 1.36)
                    )
                    if amber:
                        end.z += 0.09
                    r = blade_length * R(0.122, 0.28)
                    m = (end + origin) * 0.5
                    tri(origin, m + d * r, end, k)
                    tri(origin, m - d * r, end, k)
                    tri(origin, m + v * r, end, k)
                    tri(m, end + 0.036 * w * side, end - v * 0.059, max(1, k - 1))
    o = poly(
        f"Crown {tree_id:02d}", vs, fs, distant if not detail else (gold if amber else fir), ids
    )
    data = o.data
    bpy.data.objects.remove(o, do_unlink=True)
    return data


lib = [tree_model(i, 2 if i < 8 else (1 if i < 14 else 0), i in [6, 7, 13]) for i in range(18)]


def plant(i, x, y, z, h):
    tree = obj("Larch" if i in [6, 7, 13] else "Fir", lib[i], root)
    tree.location = (x, y, z - 0.07)
    tree.rotation_euler = (R(-0.045, 0.045), R(-0.05, 0.05), R(-pi, pi))
    a = h * 0.1 * R(0.76, 1.24)
    tree.scale = (a, a, h * 0.1)
    return tree


near = [
    (3.48, 16, 5.24, 0),
    (4.7, 16.45, 7.63, 3),
    (5.64, 17, 4.12, 7),
    (11, 13.44, 4.21, 6),
    (12.51, 14, 7.45, 1),
    (14.45, 12, 8.73, 2),
    (15.76, 13, 7.21, 7),
    (17, 10, 10.1, 4),
    (6.6, 18.5, 5.6, 5),
    (12.94, 10.61, 3.11, 3),
    (15.15, 9.2, 5.41, 5),
    (19.4, 9.7, 9.45, 2),
]
for x, y, h, i in near:
    plant(i, x, y, float(land(x, y)), h)
for _ in range(510):
    x, y = R(1, 35), R(8, 36)
    z = float(land(x, y))
    if (
        z < 0.06
        or (x < 12 and y < 18)
        or any(math.hypot(x - a, y - b) < 0.92 for a, b, h, i in near)
    ):
        continue
    i = random.randint(8, 12) if random.random() > 0.079 else 13
    plant(i, x, y, z, R(1.22, 7.1) * (0.85 + 0.29 * math.sin(x * 0.61 + y * 0.3)))
for _ in range(4270):
    x = R(-130, 188)
    y = R(86, 185)
    z = farz(x, y)
    if z < 0.045:
        continue
    ht = (
        (0.87 + R(0.48, 2.3))
        * (0.69 + 0.42 * abs(x + 6) / 40)
        * (0.95 + 0.36 * sin(x * 0.173 + y * 0.086) + 0.16 * cos(x * 0.46))
    )
    plant(random.randint(14, 17), x, y, z, ht)
# Shore geology, pore texture and seams. Local Z equals height above water for this grouped mesh.
s0 = random.getstate()
random.seed(2771)
for x, y, h, i in [
    (11.93, 10.4, 3.4, 7),
    (16, 8.6, 5.53, 6),
    (5.88, 14, 3.34, 7),
    (4.33, 13.6, 1.75, 5),
    (13.06, 9.25, 2.62, 1),
    (17.7, 10.3, 4.44, 7),
    (15, 9.53, 2.31, 0),
    (3.3, 14, 1.25, 1),
]:
    z = float(land(x, y))
    if z > 0.06:
        plant(i, x, y, z, h)
random.setstate(s0)
collection("05 • Basalt shoal")


def basalt(name, g):
    m = fresh(name)
    p = tex(-1540)
    q = vec("MULTIPLY", p, (1.7, 1, 4), -1280, 400)
    a = noise3(q, 3, 6, 0.65, -1060, 400, 0.37)
    b = noise3(p, 68, 3, 0.63, -1060, -90)
    z = axis(p, 2, -1000, -530)
    level = op("ADD", z, mul(b, 0.064, -755, -376), -505, -426)
    wet = ramp(level, [(0.068, (0.19, 0.26, 0.31)), (0.154, (1, 0.94, 0.84))], -255, -465)
    base = ramp(
        a,
        [
            (0.23, (0.032, 0.033, 0.027)),
            (0.44, (0.076, 0.081, 0.083)),
            (0.507, (0.135, 0.127, 0.11)),
            (0.524, (0.231, 0.219, 0.185)),
            (0.54, (0.16, 0.144, 0.14)),
            (0.71, (0.061, 0.069, 0.071)),
        ],
        -640,
        360,
    )
    colormix = add(base, wet, -208, 380, 1, "MULTIPLY")
    blk = add(colormix, (g, g, g, 1), 23, 347, 1, "MULTIPLY")
    n = node("BsdfPrincipled", 537, 220)
    inp(n, 0, blk)
    normal = bumpmap(b, 0.47, 0.004, 80, -225, bumpmap(a, 0.56, 0.018, -400, 30))
    inp(n, "Normal", normal)
    inp(n, "Roughness", mul(wet, 0.76, 190, -526))
    surface(n.outputs[0], 814)
    return m


stone = [basalt("Glacial granite " + str(i), v) for i, v in enumerate([0.46, 0.74, 1, 1.29, 1.73])]
# Use the original shore distribution and refine the geometry after placement.
random.seed(553)


def boulders(name, places):
    vs = []
    fs = []
    ids = []
    for x, y, z, r in places:
        b = len(vs)
        h = r * R(0.45, 1.08)
        a = R(0, 6.28)
        base = random.randrange(5)
        for j, (sz, el) in enumerate([(0.8, -0.76), (1, 0.04), (0.69, 0.68), (0.36, 1)]):
            for i in range(7):
                t = a + i * pi * 2 / 7
                rad = r * sz * R(0.77, 1.28)
                vs.append(
                    (
                        x + rad * cos(t) + el * r * 0.18,
                        y + rad * 0.78 * sin(t),
                        z + h * (el + R(-0.12, 0.12)),
                    )
                )
                if j:
                    p = b + 7 * (j - 1) + i
                    q = b + 7 * (j - 1) + (i + 1) % 7
                    fs.append([p, q, q + 7, p + 7])
                    ids.append(base)
        fs.append(list(range(b + 21, b + 28)))
        ids.append(base)
    return poly(name, vs, fs, stone, ids)


rocks = []
for i in range(4700):
    x, y = R(-1, 26), R(2, 27)
    z = land(x, y)
    if -0.22 < z < 0.26:
        rocks.append((x, y, z - 0.065, R(0.038, 0.25) if i % 5 else R(0.24, 0.71)))
for X, Y, sz in [
    (-9, -4, 1),
    (-7, -6, 0.48),
    (-11, -7, 1.4),
    (14, -2, 1.3),
    (2, 10, 0.48),
    (12, 6, 0.5),
    (-21, 19, 1.3),
]:
    for _ in range(22):
        r = sz * R(0.15, 0.98)
        rocks.append((X + R(-1.8, 1.8) * sz, Y + R(-1, 1) * sz, -0.23 * r, r))
bank = boulders("Waterline • fractured basalt", rocks)
for face in bank.data.polygons:
    face.use_smooth = True
rs = random.getstate()
random.seed(503)
pebbles = []
for _ in range(4600):
    X, Y = R(-3, 24), R(0, 22)
    base = float(land(X, Y))
    if -0.67 < base < -0.12:
        r = R(0.036, 0.248) * R(0.57, 1.37)
        pebbles.append((X, Y, base - 0.24 - r * 0.44, r))
for _ in range(180):
    X, Y = R(-14, -6), R(-8, -2)
    pebbles.append((X, Y, -0.42 - R(0, 0.41), R(0.07, 0.38)))
scree = boulders("Underwater cobbles", pebbles)
for face in scree.data.polygons:
    face.use_smooth = True
for i, mat0 in enumerate(stone):
    m = mat0.copy()
    m.name = "Submerged cobbles " + str(i)
    scree.data.materials[i] = m
    nodes = m.node_tree.nodes
    link = m.node_tree.links.new
    noemit(m)
    out = next(q for q in nodes if q.type == "OUTPUT_MATERIAL")
    base = out.inputs[0].links[0].from_socket
    z = axis(tex(-635, -922), 2, -427, -834)
    undercolour = ramp(
        mul(z, -0.73, -181, -824),
        [(0, (0.003, 0.008, 0.009)), (0.46, (0.009, 0.048, 0.049)), (1, (0.013, 0.096, 0.098))],
        122,
        -978,
    )
    e = emission(undercolour, 642, -695)
    n = node("AddShader", 980, 20)
    inp(n, 0, base)
    inp(n, 1, e)
    out.location = 1200, 0
    inp(out, 0, n.outputs[0])
random.setstate(rs)
for kind, t in [("Soft mineral edges", "SUBSURF"), ("Faults", "DISPLACE"), ("Scree", "DISPLACE")]:
    mod = bank.modifiers.new(kind, t)
    if t == "SUBSURF":
        mod.levels = 2
        mod.render_levels = 2
    else:
        fine = kind == "Scree"
        noise_tex = D.textures.new(kind, "CLOUDS")
        noise_tex.noise_scale = 0.081 if fine else 0.32
        noise_tex.noise_depth = 2
        mod.strength = 0.066 if fine else 0.254
        mod.texture = noise_tex
# Close grass and waterside sedges. Roots use the same height field as the peninsula.
gr = [
    foliage("Bentgrass " + str(i), c, 0.19)
    for i, c in enumerate(
        [(0.104, 0.139, 0.039), (0.215, 0.181, 0.053), (0.206, 0.129, 0.044), (0.075, 0.104, 0.024)]
    )
]
vs = []
fs = []
ids = []
for _ in range(6080):
    x = R(1, 26)
    y = R(5, 22)
    z = float(land(x, y))
    if z < -0.018 or (5 < x < 10 and 9 < y < 14):
        continue
    h = R(0.08, 0.34) * (2.1 if z < 0.21 else 1)
    for _ in range(13):
        a = R(0, 6.28)
        blade_length = h * R(0.35, 1.32)
        X = x + R(-0.12, 0.12)
        Y = y + R(-0.12, 0.12)
        Z = float(land(X, Y)) - 0.052
        dx, dy = blade_length * cos(a) * 0.4, blade_length * sin(a) * 0.4
        b = len(vs)
        r = 0.009
        vs.extend(
            [
                (X - r, Y, Z),
                (X + r, Y, Z),
                (X + 0.22 * dx + r * 0.6, Y + 0.22 * dy, Z + blade_length * 0.65),
                (X + 0.22 * dx - r * 0.6, Y + 0.22 * dy, Z + blade_length * 0.65),
                (X + dx + 0.064, Y + dy, Z + blade_length),
            ]
        )
        fs.extend([(b, b + 1, b + 2, b + 3), (b + 3, b + 2, b + 4)])
        ids.extend([random.choice([0, 3]), random.randrange(4)])
poly("Sedge and moor grass", vs, fs, gr, ids)
collection("05 • Pilings and refuge")
wood = mat("Larch • heartwood", (0.26, 0.079, 0.024))
brown = mat("Beams", (0.083, 0.027, 0.013))
dark = mat("Iron", (0.019, 0.021, 0.026))
red = mat("Vermilion roof", (0.62, 0.049, 0.014))
trim = mat("Sun-facing copper", (0.93, 0.19, 0.043))
lit = D.materials.new("Embers • shaded glass")
graph(lit)
tc = node("TexCoord", -980, 0)
sep = node("SeparateXYZ", -735, 0)
inp(sep, 0, tc.outputs["Generated"])
warm = ramp(
    sep.outputs[2],
    [
        (0, (0.85, 0.176, 0.02)),
        (0.29, (4.95, 1.83, 0.33)),
        (0.56, (2.62, 0.69, 0.14)),
        (1, (0.64, 0.12, 0.04)),
    ],
    -485,
    0,
)
glass = node("BsdfAnisotropic", -20, -160)
inp(glass, "Roughness", 0.085)
mix = node("MixShader", 197, 20)
inp(mix, 0, 0.25)
inp(mix, 1, emission(warm))
inp(mix, 2, glass.outputs[0])
surface(mix.outputs[0], 440)
glint = mat("Upper glass", (1, 0.55, 0.15), 3)
cabin = obj("A-frame • master", parent=root)
cabin.location = (7.6, 11.5, 1.14)
cabin.rotation_euler.z = 0.23


def box(name, p, size, m, parent=cabin, rot=(0, 0, 0)):
    v = [
        (i * size[0] / 2, j * size[1] / 2, k * size[2] / 2)
        for k in (-1, 1)
        for j in (-1, 1)
        for i in (-1, 1)
    ]
    o = mesh(
        name,
        v,
        [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (1, 3, 7, 5), (3, 2, 6, 7), (2, 0, 4, 6)],
        m,
        parent,
    )
    o.location = p
    o.rotation_euler = rot
    return o


for i in range(39):
    box(
        "Deck • plank",
        (-4.75 + 0.25 * i, -0.6, -0.086),
        (0.241, 5.7, 0.16),
        wood if i % 3 else brown,
    )
for i in range(9):
    x = -4.65 + 1.16 * i
    for y in (-3.2, -0.6, 1.9):
        box("Pier foot", (x, y, -0.82), (0.21, 0.21, 1.42), brown)
    box("Cross brace", (x, -0.6, -0.22), (0.18, 5.5, 0.3), dark)
for i in range(16):
    box("Walkway", (-4.25, -3.49 - i * 0.21, -0.11), (1.5, 0.2, 0.15), wood)
for x in (-4.87, -3.64):
    for y in (-3.9, -5.2, -6.56):
        box("Mooring", (x, y, -0.61), (0.13, 0.13, 1.77), brown)
for side in (-1, 1):
    angle = side * math.atan2(4.1, 2.37)
    box("Folded steel", (1.185 * side, 0, 2.05), (4.91, 5.47, 0.15), red, rot=(0, angle, 0))
    for j in range(17):
        box(
            "Raised seam",
            (1.255 * side, -2.72 + 0.34 * j, 2.1),
            (4.91, 0.044, 0.055),
            trim if j == 0 else red,
            rot=(0, angle, 0),
        )
    box("Barge board", (1.185 * side, -2.8, 2.05), (5, 0.18, 0.23), trim, rot=(0, angle, 0))
    box("Rafter", (1.12 * side, -2.55, 1.99), (4.6, 0.22, 0.18), brown, rot=(0, angle, 0))
for y, m in [(-2.42, lit), (2.42, wood)]:
    mesh("Gable", [(-2.29, y, 0), (2.29, y, 0), (0, y, 4.05)], [(0, 1, 2)], m, cabin)
for i in range(-10, 11):
    x = i * 0.205
    h = 3.99 - abs(x) * 1.76
    if abs(i) > 5:
        box("Cladding", (x, -2.45, h * 0.5), (0.194, 0.11, h), wood)
for x in (-1.12, -0.56, 0, 0.56, 1.12):
    h = 3.98 - abs(x) * 1.73
    box("Window mullion", (x, -2.51, h / 2), (0.084, 0.125, h), brown)
for h in (0.14, 1, 2.03, 2.21, 2.91):
    box("Transom", (0, -2.53, h), (max(0.1, 4.52 - h * 1.1), 0.14, 0.103), brown)
box("Stove pipe", (1.23, 0.65, 3.16), (0.24, 0.25, 2.47), dark)
box("Cowl", (1.23, 0.65, 4.38), (0.4, 0.43, 0.1), dark)
for x in (-3.1, 3.1):
    for y in (-3.27, 1.8):
        box("Deck lamp", (x, y, 0.33), (0.11, 0.11, 0.65), brown)
        box("Frosted glass", (x, y, 0.73), (0.14, 0.14, 0.22), glint)
        box("Cap", (x, y, 0.86), (0.22, 0.22, 0.04), dark)
for x in (-3.14, 3.14):
    for h in (0.47, 0.83):
        box("Hand rail", (x, -0.75, h), (0.06, 5.1, 0.069), wood)
# A hinged central door and a place to sit facing the last snow
for x in (-0.55, 0.55):
    box("Door jamb", (x, -2.596, 0.99), (0.085, 0.091, 1.97), wood)
box("Kick board", (0, -2.55, 0.25), (1.1, 0.07, 0.42), brown)
box("Latch plate", (0.41, -2.6, 1.1), (0.063, 0.04, 0.34), dark)
box("Handle", (0.4, -2.66, 1.1), (0.035, 0.06, 0.23), trim)
for t in (-0.69, 0.69):
    for y in (-0.47, 0.02):
        box("Bench foot", (-3.87, y + t * 1.03, 0.208), (0.48, 0.075, 0.38), brown)
for i in range(4):
    box("Bench slat", (-4.105 + 0.15 * i, -0.22, 0.43), (0.137, 2.33, 0.061), wood)
for i in range(2):
    box("Bench backrest", (-3.61, -0.22, 0.63 + i * 0.16), (0.065, 2.33, 0.134), wood)
for y in (-1.14, 0.7):
    box("Bench back support", (-3.55, y, 0.59), (0.07, 0.07, 0.65), brown)
for x in (-2.73, 2.73):
    box("Step lantern", (x, -3.25, 0.25), (0.24, 0.24, 0.4), glint)
    for i in (-1, 1):
        for j in (-1, 1):
            box("Brass casing", (x + 0.12 * i, -3.25 + 0.12 * j, 0.25), (0.028, 0.028, 0.42), dark)
    box("Brass casing", (x, -3.25, 0.48), (0.3, 0.3, 0.08), dark)
    box("Brass casing", (x, -3.25, 0.04), (0.3, 0.3, 0.08), dark)
for j in range(3):
    box("Ridge flashing", (0, -1.82 + j * 1.82, 4.13), (0.19, 1.82, 0.086), red)

# Window recess. A little warm reflected light on the ceiling, cedar lining and curtains.
for y in (-2.36, -0.2, 1.5):
    box("Collar tie", (0, y, 2.125), (2.23, 0.16, 0.16), brown)
for side in (-1, 1):
    box(
        "Pine lining",
        (1.13 * side, -0.04, 1.99),
        (4.55, 4.81, 0.05),
        wood,
        rot=(0, side * math.atan2(4.1, 2.37), 0),
    )
box("Hearth surround", (0.42, 0.49, 1.06), (0.52, 0.45, 2.12), dark)
for z in (0.45, 1.04, 1.58):
    box("Bookshelf", (-0.65, 0.25, z), (0.99, 0.36, 0.04), wood)
for j in range(11):
    h = 0.18 + 0.16 * abs(sin(j * 3.48))
    box(
        "Volumes",
        (-1.045 + 0.065 * j, 0.135, 0.47 + 0.5 * h),
        (0.053, 0.17, h),
        wood if j % 2 else brown,
    )
# Layered drapes at the edges let the sunset show in the glazing.
linen = mat("Amber linen", (0.91, 0.38, 0.123), 1.65)
for side in (-1, 1):
    vs = []
    fs = []
    for j in range(45):
        x = side * (0.686 + 0.42 * j / 44)
        y = -2.275 + 0.038 * sin(j * 1.047)
        vs.extend([(x, y, 0.19 + 0.024 * cos(j * 0.47)), (x, y, 1.99)])
        if j:
            fs.append((2 * j - 2, 2 * j - 1, 2 * j + 1, 2 * j))
    mesh("Folded linen", vs, fs, linen, cabin)
shade = mat("Pendant shade", (1, 0.52, 0.163), 6)
box("Pendant flex", (-0.314, -0.95, 1.914), (0.018, 0.018, 0.49), dark)
box("Reading lamp", (-0.314, -0.95, 1.641), (0.35, 0.263, 0.167), shade)
graph(lit)
noemit(lit)
n = node("BsdfTransparent", 0, 140)
inp(n, 0, (0.98, 0.938, 0.85, 1))
g = node("BsdfAnisotropic", 0, -122)
inp(g, 0, (0.87, 0.88, 0.81, 1))
inp(g, "Roughness", 0.034)
mix = node("MixShader", 280, 188)
inp(mix, 0, 0.17)
inp(mix, 1, n.outputs[0])
inp(mix, 2, g.outputs[0])
surface(mix.outputs[0], 516)
for i, (pos, energy) in enumerate([((-0.44, -1.28, 1.42), 56), ((0.31, -0.1, 2.79), 103)]):
    o = obj("Tungsten " + str(i), D.lights.new("Cabin warmth", "POINT"), cabin)
    o.location = pos
    o.data.energy = energy
    o.data.color = (1, 0.368, 0.087)
    o.data.shadow_soft_size = 0.53
for o in col.objects:
    if o.type == "MESH" and len(o.data.polygons) == 6:
        mod = o.modifiers.new("Mill edges", "BEVEL")
        mod.width = 0.009
        mod.segments = 2
for m, c1, c2, s in [
    (wood, (0.041, 0.009, 0.003), (0.36, 0.135, 0.042), (11, 1, 8)),
    (brown, (0.018, 0.006, 0.002), (0.112, 0.04, 0.01), (8, 9, 1)),
    (red, (0.087, 0.013, 0.009), (0.344, 0.052, 0.027), (0.48, 0.65, 1.1)),
    (trim, (0.103, 0.032, 0.019), (0.46, 0.105, 0.031), (1, 7, 1)),
]:
    graph(m)
    p = tex()
    base = noise3(vec("MULTIPLY", p, s, -1090, 100), 2.5, 6, 0.65, -855, 90, 0.42)
    pat = ramp(base, [(0.27, c1), (0.665, c2)], -592, 150)
    fine = noise3(p, 122, 2, 0.53, -830, -362, 0.10)
    n = node("BsdfPrincipled", 100, 178)
    inp(n, 0, pat)
    roof = m in (red, trim)
    inp(n, "Roughness", 0.43 if roof else 0.68)
    inp(n, "Metallic", 0.29 if roof else 0)
    inp(
        n,
        "Normal",
        bumpmap(
            fine, 0.2, 0.00078, -170, -245, bumpmap(base, 0.31, 0.0012 if roof else 0.003, -342, 15)
        ),
    )
    surface(n.outputs[0], 399)
for q in [-1, 1]:
    area(
        "Lantern spill",
        (7.6 + q * 2.6 + 0.74, 8.3 + q * 0.65, 1.72),
        (7.6 + q * 2.6, 8.4 + q * 0.65, 1.1),
        6,
        (1, 0.326, 0.07),
        0.42,
    )
area("Window spill", (8.23, 8.81, 2.63), (8.3, 7.65, 1.06), 57, (1, 0.327, 0.089), 1.84)
# Low angles show the sky. Downward views reveal the glacial shelf and submerged rocks.
collection("06 • Tarn and shallows")
bedmat = fresh("Glacial silt • depth and mineral bloom")
noemit(bedmat)
p = tex()
z = axis(p, 2, -1120, 320)
r = noise3(p, 3.4, 6, 0.66, -1130, -75, 0.46)
sediment = ramp(r, [(0.22, (0.21, 0.25, 0.26)), (0.71, (1.31, 1.09, 1.24))], -490, -220)
c = ramp(
    mul(z, -0.32, -887, 340),
    [
        (0, (0.109, 0.218, 0.144)),
        (0.14, (0.047, 0.228, 0.178)),
        (0.36, (0.015, 0.124, 0.129)),
        (0.91, (0.005, 0.041, 0.059)),
    ],
    -561,
    380,
)
surface(emission(add(c, sediment, -227, 174, 1, "MULTIPLY")))
x, y = np.meshgrid(np.linspace(-180, 240, 512), np.linspace(-48, 230, 422))
z = -3.48 + noise(x, y, 0.27) * 0.096
z = np.maximum(
    z,
    -0.38
    - np.clip(((x + 9.8) / 6) ** 2 + ((y + 5) / 5) ** 2, 0, 1) * 3.1
    + noise(x, y, 0.67) * 0.17,
)


# Fade the mineral colour into aquamarine where light penetrates the shelf.
def immerse(m):
    global nodes, link
    nodes = m.node_tree.nodes
    link = m.node_tree.links.new
    out = next(n for n in nodes if n.type == "OUTPUT_MATERIAL")
    base = out.inputs[0].links[0].from_socket
    p = tex(-480, -1120)
    depth = mul(axis(p, 2, -80, -1100), -1, 118, -1030)
    pebble = noise3(p, 4.3, 5, 0.68, 50, -1530, 0.29)
    zcolor = ramp(
        mul(depth, 0.32, 308, -1260),
        [
            (0, (0.043, 0.082, 0.049)),
            (0.15, (0.046, 0.119, 0.096)),
            (0.34, (0.021, 0.13, 0.124)),
            (0.73, (0.007, 0.084, 0.094)),
            (0.98, (0.005, 0.041, 0.059)),
        ],
        557,
        -1210,
    )
    f = ramp(depth, [(0, (0, 0, 0)), (0.37, (0.86, 0.86, 0.86)), (0.9, (1, 1, 1))], 506, -684)
    peb = ramp(pebble, [(0.24, (0.21, 0.24, 0.28)), (0.71, (1.41, 1.25, 1.09))], 396, -1660)
    mult = mul(depth, 0.34, 687, -1850)
    strength = op("MINIMUM", mult, 1, 963, -1700)
    texture = add(peb, (1, 1, 1, 1), 1095, -1490, strength, "MIX")
    floor = emission(add(zcolor, texture, 1337, -1093, 1, "MULTIPLY"), 1547, -675)
    mix_node = node("MixShader", 1736, 36)
    inp(mix_node, 0, f)
    inp(mix_node, 1, base)
    inp(mix_node, 2, floor)
    out.location = 2018, 24
    inp(out, 0, mix_node.outputs[0])
    noemit(m)


immerse(earth)
immerse(D.materials["Fir duff"])
grid("Glacier flour", x, y, z, bedmat)
m = fresh("Clear water • wave packet")
p = tex(-1760, 420)
norm = None
for i, (scale, vel, amp, warp) in enumerate(
    [
        ((0.37, 0.98, 0.03), (0.004, 0.008), 0.034, 0.24),
        ((1.65, 5.72, 0.1), (0.007, 0.018), 0.005, 0.24),
        ((6.6, 19, 0.2), (-0.014, 0.037), 0.00086, 0.41),
    ]
):
    Y = 680 - 440 * i
    pos = vec("MULTIPLY", p, scale, -1490, Y)
    mov = node("VectorMath", -1275, Y, operation="ADD")
    inp(mov, 0, pos)
    for frame in [1, 48]:
        mov.inputs[1].default_value = (vel[0] * frame, vel[1] * frame, 0)
        mov.inputs[1].keyframe_insert("default_value", frame=frame)
    w = noise3(mov.outputs[0], 1, 2.2, 0.47, -1050, Y, warp)
    norm = bumpmap(w, 0.53, amp, -731 + 215 * i, Y, norm)
f = node("Fresnel", 8, 418)
inp(f, 0, 1.333)
inp(f, "Normal", norm)
g = node("BsdfAnisotropic", -23, 73)
inp(g, 0, (0.79, 0.913, 0.96, 1))
inp(g, "Roughness", 0.018)
inp(g, "Normal", norm)
b = node("BsdfRefraction", -23, -288)
inp(b, 0, (0.71, 0.94, 0.94, 1))
inp(b, "IOR", 1.333)
inp(b, "Roughness", 0.006)
inp(b, "Normal", norm)
mixnode = node("MixShader", 388, 230)
inp(mixnode, 0, f.outputs[0])
inp(mixnode, 1, b.outputs[0])
inp(mixnode, 2, g.outputs[0])
surface(mixnode.outputs[0], 610)
lake = mesh(
    "Water • datum 0 m",
    [(-420, -87, 0), (420, -87, 0), (420, 370, 0), (-420, 370, 0)],
    [(0, 1, 2, 3)],
    m,
)
lake.visible_shadow = False
S.frame_set(1)

S.frame_set(1)
S.render.resolution_x = 1920
S.render.resolution_y = 960
S.cycles.use_denoising = True
S.cycles.samples = 64
S.render.filepath = "//Crossing_"
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type == "VIEW_3D":
            a = area.spaces.active
            a.clip_end = 6000
            a.region_3d.view_perspective = "CAMERA"
            a.overlay.show_overlays = False
bpy.ops.wm.save_as_mainfile(filepath=str(Path("Stillwater.blend").resolve()), compress=True)
