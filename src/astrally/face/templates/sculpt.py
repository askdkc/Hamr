"""Cage and ring deformation for the Blender Studio Head - Stylized mesh."""

from dataclasses import dataclass

import bpy
import numpy as np
from look import contour, controls, iris, pigment, rgb, surface


@dataclass(frozen=True)
class Design:
    name: str
    cheek: float
    jaw: float
    tip: float
    length: float
    nose: float
    center: float
    width: float
    level: float
    opening: float
    slope: float
    roundness: float
    peak: float
    radius: float
    brow: float
    bow: float
    lash: float
    lips: float
    mouth: float
    tint: str


# Jaw and tip are independent deltas to the source half-width, in head units.
CAST = [
    Design(
        "Kohane",
        0.033,
        0.034,
        -0.001,
        0.925,
        0.57,
        0.391,
        0.418,
        -0.02,
        0.288,
        0.013,
        0.80,
        0.04,
        0.135,
        0.236,
        0.059,
        1,
        0.316,
        -0.565,
        "ce633c",
    ),
    Design(
        "Shino",
        -0.025,
        -0.054,
        -0.021,
        1.03,
        0.79,
        0.395,
        0.431,
        0.001,
        0.186,
        0.049,
        0.49,
        0.19,
        0.108,
        0.198,
        0.022,
        0.82,
        0.282,
        -0.582,
        "5c649e",
    ),
    Design(
        "Ririka",
        0.0,
        -0.017,
        0.001,
        0.976,
        0.66,
        0.412,
        0.462,
        0.018,
        0.241,
        0.078,
        0.60,
        0.41,
        0.127,
        0.253,
        0.066,
        1.28,
        0.396,
        -0.597,
        "b75178",
    ),
    Design(
        "Kiyora",
        -0.043,
        -0.04,
        -0.025,
        1.055,
        0.74,
        0.38,
        0.405,
        0.014,
        0.213,
        0.018,
        0.52,
        -0.28,
        0.112,
        0.24,
        0.041,
        1.05,
        0.238,
        -0.603,
        "9c434e",
    ),
    Design(
        "Mugi",
        0.047,
        0.089,
        0.048,
        0.902,
        0.45,
        0.405,
        0.394,
        -0.046,
        0.331,
        -0.009,
        0.92,
        -0.16,
        0.155,
        0.264,
        0.087,
        0.86,
        0.285,
        -0.564,
        "399ca8",
    ),
    Design(
        "Kanade",
        0.009,
        0.031,
        0.037,
        1.02,
        0.82,
        0.374,
        0.381,
        0.009,
        0.248,
        -0.044,
        1.15,
        0.06,
        0.106,
        0.249,
        0.094,
        0.76,
        0.33,
        -0.561,
        "966038",
    ),
    Design(
        "Saya",
        -0.018,
        -0.054,
        -0.019,
        1.088,
        1.02,
        0.39,
        0.423,
        0.016,
        0.196,
        -0.026,
        0.87,
        0.34,
        0.103,
        0.212,
        0.039,
        0.67,
        0.29,
        -0.583,
        "3188ae",
    ),
    Design(
        "Hisui",
        0.015,
        -0.039,
        -0.026,
        0.969,
        0.92,
        0.421,
        0.427,
        -0.027,
        0.177,
        0.066,
        0.83,
        -0.4,
        0.096,
        0.199,
        0.081,
        0.89,
        0.355,
        -0.59,
        "398c7a",
    ),
    Design(
        "Ritsu",
        -0.035,
        0.007,
        -0.022,
        0.95,
        0.51,
        0.376,
        0.449,
        -0.008,
        0.226,
        0.112,
        0.72,
        0.42,
        0.119,
        0.222,
        0.044,
        1.19,
        0.248,
        -0.585,
        "8667bb",
    ),
    Design(
        "Nao",
        0.021,
        0.043,
        0.07,
        0.937,
        0.64,
        0.411,
        0.382,
        -0.041,
        0.166,
        -0.016,
        0.32,
        -0.12,
        0.092,
        0.166,
        0.019,
        0.94,
        0.24,
        -0.611,
        "a78839",
    ),
]
IDENTITY = [
    "Cheek",
    "Jaw",
    "Chin",
    "Length",
    "Nose",
    "Spacing",
    "Aperture",
    "Tilt",
    "LidArc",
    "Iris",
    "BrowArc",
    "MouthWidth",
]
EXPRESSION = ["Smile", "Angry", "Sad", "Surprise", "Smirk"]
VOWELS = list("AIUEO")
EYES = ["Blink.L", "Blink.R", "Brow.L", "Brow.R", "GazeX", "GazeY"]


def attrs(root):
    for name in ["ID." + n for n in IDENTITY] + EXPRESSION + EYES + VOWELS:
        root[name] = 0.0
        low = -1.0 if name.startswith(("ID.", "Brow", "Gaze")) else 0.0
        root.id_properties_ui(name).update(min=low, max=1.0, default=0.0)


def key(ob, name, p, root, inputs=None, expression="v"):
    if not ob.data.shape_keys:
        ob.shape_key_add(name="Basis")
    k = ob.shape_key_add(name=name, from_mix=False)
    if ob.type == "MESH":
        k.data.foreach_set("co", np.asarray(p, dtype="f").ravel())
    else:
        for pt, pos in zip(k.data, p, strict=True):
            pt.co = pos
    k.slider_min = -1
    controls(k.driver_add("value").driver, root, inputs or dict(v=name), expression)


def gauss(t, w):
    return np.exp(-((t / w) ** 2))


def coordinates(mesh):
    vs = np.empty((len(mesh.vertices), 3), "f")
    mesh.vertices.foreach_get("co", vs.ravel())
    return vs.astype(float)


def paint(name, color, shade=False, layer=None):
    mat = bpy.data.materials.new(name)
    surface(mat, rgb(color), shade, layer)
    return mat


def original(scene):
    clay = paint("Source clay", "f7c9ad", True)
    white = paint("Source eyes", "fffdfa", True)
    dark = paint("Source iris", "393144", True)
    for ob in scene.objects:
        if ob.type != "MESH":
            continue
        ob.scale = (7.6, 7.6, 7.6)
        ob.location = (0, 0.25, -1.295)
        ob.data.materials.append(clay if ob.name == "Studio Head" else white)
        if ob.name != "Studio Head":
            ob.data.materials.append(dark)
            for face, region in zip(
                ob.data.polygons, ob.data.attributes[".sculpt_face_set"].data, strict=True
            ):
                face.material_index = int(region.value in (52, 53, 410, 411))
        ob.modifiers.new("Curvature", "SUBSURF").render_levels = 2


def groups(mesh):
    zones = {}
    for face, region in zip(mesh.polygons, mesh.attributes[".sculpt_face_set"].data, strict=True):
        zones.setdefault(region.value, set()).update(face.vertices)
    return zones


def rings(mesh, p, g, side):
    # Follow the nine concentric 36-point loops from Blender Studio face sets
    # 27 (orbit) and 28 (lid). Order by the actual edges, starting at canthus.
    adj = [set() for _ in p]
    for e in mesh.edges:
        a, b = e.vertices
        adj[a].add(b)
        adj[b].add(a)
    rim = {i for i in g[27] & g[28] if side * p[i, 0] > 0}
    start = min(rim, key=lambda i: abs(p[i, 2] - 0.1675) + abs(side * p[i, 0] - 0.022))
    line = [start, max(adj[start] & rim, key=lambda i: p[i, 2])]
    while len(line) < 36:
        line.append(next(iter(adj[line[-1]] & rim - set(line))))
    rows = {0: line}
    for direction, zone in [(1, 27), (-1, 28)]:
        prev = line
        seen = set(line)
        for j in range(1, 5):
            prev = [next(iter(adj[i] & g[zone] - seen)) for i in prev]
            seen.update(prev)
            rows[j * direction] = prev
    if len(set(i for row in rows.values() for i in row)) != 324:
        raise ValueError("Unexpected eyelid topology")
    return rows


def shape(p, g, d):
    x, y, z = p.T
    a = np.abs(x)
    front = np.clip((-y - 0.05) / 0.06, 0, 1)
    xx = np.sign(x) * np.interp(
        a, [0, 0.035, 0.07, 0.095, 0.103, 0.14], [0, 0.292, 0.589, 0.762, 0.804, 0.936]
    )
    chin = np.clip((0.151 - z) / 0.123, 0, 1)
    xx *= 1 + front * (0.015 - 0.196 * chin**2)
    xx += (
        np.sign(x)
        * np.minimum(1, a / 0.07)
        * front
        * (
            d.cheek * gauss(z - 0.135, 0.034)
            + d.jaw * gauss(z - 0.077, 0.028)
            + d.tip * gauss(z - 0.04, 0.016)
        )
    )
    zz = np.interp(
        z,
        [-0.044, 0.0, 0.027, 0.06, 0.086, 0.13, 0.17, 0.22, 0.275, 0.333],
        [-1.61, -1.17, -0.918, -0.731, d.mouth, -0.277, 0, 0.349, 0.774, 1.202],
    )
    zz *= 1 + (d.length - 1) * np.clip((0.19 - z) / 0.07, 0, 1)
    yy = (y + 0.031) * 7.34
    xf = gauss(a, 0.043)
    # Reduce the muzzle, recess the lip fold and shorten the bridge.
    yy += (
        front
        * xf
        * (
            0.111 * gauss(z - 0.094, 0.026)
            + (0.2 - 0.113 * d.nose) * gauss(z - 0.131, 0.022)
            + 0.032 * gauss(z - 0.159, 0.03)
        )
    )
    yy += front * gauss(a, 0.055) * (0.01 + 0.046 * chin) - (
        d.lips - 0.3
    ) * 0.32 * xf * front * gauss(z - 0.088, 0.016)
    nose = np.array(list(g[45] - g[44]))
    xx[nose] *= 1 - 0.42 * gauss(z[nose] - 0.125, 0.016)
    # Compress the source lip loops and give the oral cavity a single seam.
    lip = np.clip((-y - 0.114) / 0.028, 0, 1) * gauss(z - 0.086, 0.023) * gauss(a, 0.039)
    compress = (
        np.clip((0.067 - a) / 0.036, 0, 1)
        * np.clip((-y - 0.105) / 0.03, 0, 1)
        * np.clip((0.033 - abs(z - 0.086)) / 0.023, 0, 1)
    )
    xx += (x * (0.5 * d.lips / 0.031) - xx) * compress
    zz += compress * gauss(z - 0.086, 0.005) * (d.mouth * d.length + (z - 0.086) * 4 - zz)
    yy += lip * np.clip((-y - 0.146) * 2, 0, 0.046)
    yy -= 0.068 * front * gauss(a, 0.021) * gauss(z - 0.108, 0.012)
    yy += 0.019 * front * gauss(a, 0.024) * gauss(z - 0.078, 0.009)
    # Keep native neck topology continuous below the jaw.
    neck = np.array(list((g[6] | g[359]) - g[46] - g[44]))
    w = np.clip((0.073 - z[neck]) / 0.058, 0, 1)
    xx[neck] *= 1 - 0.32 * w
    zz[neck] -= 0.44 * w
    xx[neck] *= 1 - 0.18 * w * np.clip((0.035 - z[neck]) / 0.032, 0, 1)
    yy[neck] = yy[neck] * (1 - 0.23 * w) - 0.096 * w
    ear = np.array(list(g[29] - g[44]))
    zz[ear] -= 0.054
    yy[ear] -= 0.1
    # Redirect the original lip rolls and taper the mentum, leaving the inner
    # oral surfaces at their original depth behind the commissure.
    outside = np.zeros(len(x), bool)
    outside[list(g[44] | g[45] | g[46])] = True
    w = (
        outside
        * np.clip((-y - 0.09) / 0.04, 0, 1)
        * np.clip((0.128 - z) / 0.026, 0, 1)
        * np.clip((z - 0.026) / 0.011, 0, 1)
    )
    roll = np.interp(
        z,
        [0.026, 0.043, 0.062, 0.068, 0.076, 0.085, 0.094, 0.106, 0.117, 0.128],
        [-0.708, -0.75, -0.768, -0.757, -0.785, -0.797, -0.817, -0.827, -0.85, -0.922],
    )
    yy += (roll + xx**2 * 0.57 - (d.lips - 0.30) * 0.26 - yy) * w * 0.77
    # Continue the jaw into a tapered neck, with the throat inside the chin.
    t = np.clip((0.082 - z[neck]) / 0.039, 0, 1)
    zz[neck] -= 0.29 * np.clip((0.032 - z[neck]) / 0.042, 0, 1)
    yy[neck] += t * np.clip(-yy[neck] - 0.23, 0, 1) * 0.91
    zz[neck] += 0.19 * t * np.clip((z[neck] - 0.018) / 0.019, 0, 1)
    # Stay away from the lateral edges of the orbital opening.
    yy -= 0.031 * gauss(a, 0.014) * gauss(z - 0.162, 0.028) * front
    return np.stack([xx, yy, zz], axis=1)


def eye_depth(x, z, d):
    dx = abs(x) - d.center
    return -0.78 + 0.40 * dx + 1.18 * dx * dx + 0.88 * (z - d.level) ** 2


def lid(d, u, top, mode):
    arc = np.maximum(0, np.sin(np.pi * u))
    center = d.level + (d.slope + (0.029 if mode == "ID.Tilt" else 0)) * (u - 0.5)
    opening = d.opening + (0.023 if mode == "ID.Aperture" else 0)
    hi = center + 0.55 * opening * arc**d.roundness * (1 + d.peak * (u - 0.5))
    lo = center - 0.45 * opening * arc**0.79
    if mode == "Smile":
        lo += 0.051 * arc
    if mode == "Angry":
        hi -= 0.116 * (1 - u) * arc
    if mode == "Sad":
        hi -= 0.075 * u * arc
    if mode == "Surprise":
        hi += 0.071 * arc
        lo -= 0.028 * arc
    if mode == "ID.LidArc":
        hi += 0.03 * arc * (1 - 7 * (u - 0.5) ** 2)
    if mode in ("Blink", "Happy"):
        hi = lo = center + (0.058 if mode == "Happy" else -0.035) * arc
    return np.where(top, hi, lo)


def opening(d, side, rows, p, mode):
    # Map the whole eyelid fold, including the underside, onto the eye.
    angle = np.arange(36) * np.pi / 18
    u = (1 - np.cos(angle)) * 0.5
    top = angle <= np.pi
    direction = np.where(top, 1.0, -1.0)
    z = lid(d, u, top, mode)
    center = d.center + (0.019 if mode == "ID.Spacing" else 0)
    for k, ids in rows.items():
        if k == 4:
            continue
        i = k + 4
        expansion = [0.034, 0.012, 0, 0.005, 0.016, 0.029, 0.046, 0.071][i]
        x = side * (center + (u - 0.5) * (d.width + 2 * expansion))
        h = z + np.sin(angle) * expansion
        y = eye_depth(x, h, d) + [0.077, 0.027, -0.013, -0.024, -0.03, -0.034, -0.046, -0.062][i]
        if mode in ("Blink", "Happy"):
            h -= direction * 0.003 * (np.sin(angle) ** 2) * (k == -2)
        w = [0.58, 0.94, 1, 1, 1, 0.84, 0.58, 0.28][i]
        p[ids] = (1 - w) * p[ids] + w * np.stack([x, y, h], axis=1)


def eyeball(ob, d, side, root, im):
    # Two native shells (cornea / sclera), UVs and sculpt faces remain paired.
    a = coordinates(ob.data)
    x = (a[:, 0] - side * 0.044) * 8.03 + side * d.center
    z = (a[:, 2] - 0.1726) * 7.55 + d.level
    depth = (a[:, 1] + 0.0932) / 0.0385
    y = eye_depth(x, z, d) + np.maximum(0, depth + 0.76) ** 2 * 0.178 + 0.009 * (depth + 0.82)
    # The eye must return behind the temple, beneath the lower lid and at the bridge.
    u = (side * x - d.center) / d.width + 0.5
    arc = np.clip(u, 0, 1)
    edge = np.maximum(lid(d, arc, False, "Surprise") - z, z - lid(d, arc, True, "Surprise"))
    rim = np.maximum(edge, np.maximum(-u, u - 1) * d.width)
    y += 0.21 * np.clip((rim + 0.009) / 0.072, 0, 1)
    co = np.stack([x, y, z], axis=1)
    ob.data.vertices.foreach_set("co", co.astype("f").ravel())
    ob.data.update()
    ob.modifiers.new("Curvature", "SUBSURF").render_levels = 2
    mat = bpy.data.materials.new("Iris " + ob.name[-1])
    ob.data.materials.append(mat)
    iris(mat, root, side, d.center - 0.013, d.level + 0.008, d.radius * 0.93, d.radius * 1.08, im)
    q = co.copy()
    q[:, 0] += 0.019 * side
    q[:, 1] += eye_depth(q[:, 0], q[:, 2], d) - eye_depth(x, z, d)
    key(ob, "ID.Spacing", q, root)
    closed_smile(ob, root)


def closed_smile(ob, root):
    # The lower cornea can breach the cheek as the closed smile arches upward.
    # Retreat that region only during the overlap, independently on each side.
    q = coordinates(ob.data)
    q[:, 1] += 0.119 * np.clip((0.06 - q[:, 2]) / 0.134, 0, 1)
    key(ob, "Closed smile", q, root, dict(b="Blink." + ob.name[-1], s="Smile"), "b*s")


def brush(name, points, radii, mat, root):
    data = bpy.data.curves.new(name, "CURVE")
    data.dimensions = "3D"
    data.bevel_depth = 1
    data.bevel_resolution = 2
    data.use_fill_caps = True
    path = data.splines.new("POLY")
    path.points.add(len(points) - 1)
    for pt, co, r in zip(path.points, points, radii, strict=True):
        pt.co = (*co, 1)
        pt.radius = max(0.00014, float(r))
    ob = bpy.data.objects.new(name, data)
    ob.parent = root
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


def eye_keys(ob, root, pose, label):
    source = pose("")
    blink = "Blink." + label
    key(ob, blink, pose("Blink"), root)
    for mode in [
        "ID.Spacing",
        "ID.Aperture",
        "ID.Tilt",
        "ID.LidArc",
        "Smile",
        "Angry",
        "Sad",
        "Surprise",
    ]:
        if mode in ("ID.Spacing", "ID.Tilt"):
            key(ob, mode, pose(mode), root)
        else:
            key(ob, mode, pose(mode), root, dict(v=mode, b=blink), "v*(1-b)")
    key(
        ob,
        "Happy." + label,
        source + pose("Happy") - pose("Blink"),
        root,
        dict(b=blink, s="Smile"),
        "b*s",
    )


def ink_eye(d, side, root, label, ink, brown, fold, tree):
    def trace(u, top, mode):
        x = side * (d.center + (0.019 if mode == "ID.Spacing" else 0) + (u - 0.5) * d.width)
        z = lid(d, u, top, mode)
        return np.stack([x, eye_depth(x, z, d) - 0.04, z], axis=1)

    for top in (True, False):
        t = np.linspace(0, 1, 61)

        def path(mode, t=t, top=top):
            p = trace(np.minimum(t / 0.9, 1) if top else t, top, mode)
            if top:
                tail = np.maximum(0, t - 0.9) * 10
                p[:, 0] += tail * side * 0.064 * d.lash
                p[:, 2] += tail * (0.028 + d.slope * 0.3)
                p[:, 1] += tail * 0.023
            return p

        radius = np.sin(t * np.pi) ** 0.58 * ((0.008 + 0.019 * t) * d.lash if top else 0.004)
        obj = brush(
            ("Lid." if top else "Lower.") + label, path(""), radius, ink if top else fold, root
        )
        eye_keys(obj, root, path, label)

    def crease(mode):
        us = np.linspace(0.21, 0.93, 28)
        p = trace(us, True, mode)
        p[:, 2] += 0.061
        p[:, 1] -= 0.037
        return p

    ob = brush(
        "Fold." + label, crease(""), np.sin(np.linspace(0, np.pi, 28)) ** 0.55 * 0.0037, fold, root
    )
    eye_keys(ob, root, crease, label)
    count = [2, 1, 3, 2, 1, 1, 3, 2, 2, 0][CAST.index(d)]
    for i in range(count + int(d.lash > 1)):
        t = np.linspace(0, 1, 12)

        def lash(mode, i=i, t=t, count=count):
            up = i < count
            p = trace(np.full_like(t, 0.94 - 0.077 * i), up, mode)
            p[:, 0] += side * 0.042 * t
            p[:, 1] += 0.017 * t
            p[:, 2] += (0.043 if up else -0.03) * t**1.45
            return p

        ob = brush(
            "Fan." + label, lash(""), (0.011 if i < count else 0.005) * (1 - t) ** 0.86, ink, root
        )
        eye_keys(ob, root, lash, label)
    t = np.linspace(0, 1, 29)

    def arch(mode):
        x = side * (
            d.center + (0.019 if mode == "ID.Spacing" else 0) + (t - 0.5) * (0.011 + d.width)
        )
        z = d.brow + (0.042 * (mode == "ID.BrowArc") + d.bow) * np.sin(np.pi * t) - 0.01 * t
        if mode == "Angry":
            z += 0.172 * (t - 0.59)
        if mode == "Sad":
            z += 0.18 * (0.59 - t)
        if mode == "Surprise":
            z += 0.081
        if mode == "Smile":
            z += 0.032
        if mode == "Brow." + label:
            z += 0.072
        depth = np.array(
            [tree.ray_cast((a, -2, b), (0, 1, 0))[0].y for a, b in zip(x, z, strict=True)]
        )
        return np.stack([x, depth - 0.023, z], axis=1)

    ob = brush(
        "Arch." + label,
        arch(""),
        0.017 * np.sin(np.pi * t) ** 0.49 * (1.38 - 0.85 * t),
        brown,
        root,
    )
    for mode in ["ID.Spacing", "ID.BrowArc", "Brow." + label, *EXPRESSION[:-1]]:
        key(ob, mode, arch(mode), root)


def mouth(points, p, g, d, mode):
    x, y, z = p.T
    lower = np.zeros(len(x), bool)
    lower[list(g[46] | g[48])] = True
    shapes = {
        "A": (0.40, 0.164),
        "I": (0.436, 0.042),
        "U": (0.17, 0.079),
        "E": (0.405, 0.103),
        "O": (0.207, 0.149),
        "Surprise": (0.18, 0.132),
    }
    width, gap = shapes.get(mode, (d.lips, 0))
    if mode in shapes:
        width *= 0.7 + d.lips
        gap *= 0.79 + d.opening
    if mode == "ID.MouthWidth":
        width += 0.049
    if mode == "Smile":
        width += 0.04
    t = np.clip(x / 0.031, -1, 1)
    strength = (
        np.clip((-y - 0.106) / 0.027, 0, 1)
        * gauss(z - 0.0858, 0.018)
        * np.clip((0.054 - abs(x)) / 0.023, 0, 1)
    )
    corner = {
        "Angry": -0.085,
        "Sad": -0.044,
        "Smile": 0.078,
        "Smirk": 0.064 * t,
        "E": 0.014,
        "I": 0.025,
    }.get(mode, 0)
    delta = gap * np.maximum(0, 1 - t * t) ** 0.62 * np.where(lower, -0.72, 0.28)
    q = points.copy()
    q[:, 0] += strength * (width - d.lips) * 0.5 * t
    q[:, 2] += strength * (delta + corner * t * t)
    q[:, 1] -= strength * gap * 0.051
    q[:, 2] -= gap * 0.32 * np.clip((0.071 - z) / 0.042, 0, 1) * np.clip((-y - 0.054) / 0.045, 0, 1)
    return q


def fit(root, d):
    attrs(root)
    head = bpy.data.objects["Studio Head"]
    mesh = head.data
    p = coordinates(mesh)
    g = groups(mesh)
    q = shape(p, g, d)
    ink = paint("Plum ink", "271626")
    brown = paint("Brow", "49303a")
    fold = paint("Lid crease", "79444a")
    image = pigment(d.tint)
    head.parent = root
    eyes = {}
    for side, label in [(-1, "R"), (1, "L")]:
        rows = rings(mesh, p, g, side)
        eyes[label] = (side, rows)
        opening(d, side, rows, q, "")
        ob = bpy.data.objects["Studio Head.eye." + label]
        ob.parent = root
        eyeball(ob, d, side, root, image)
    from mathutils.bvhtree import BVHTree

    tree = BVHTree.FromPolygons(q.tolist(), [f.vertices[:] for f in mesh.polygons])
    for label, (side, _) in eyes.items():
        ink_eye(d, side, root, label, ink, brown, fold, tree)
    mesh.vertices.foreach_set("co", q.astype("f").ravel())
    mesh.update()
    sub = head.modifiers.new("Curvature", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 2
    # Face sets for skin, lips and inner mouth share the original UV layout.
    skin = paint("Apricot", "ffe3cc", True, "Flush")
    mesh.materials.append(skin)
    mesh.materials.append(paint("Mouth shadow", "75324b"))
    mesh.materials.append(paint("Lower lip", "e38680"))
    for f, r in zip(mesh.polygons, mesh.attributes[".sculpt_face_set"].data, strict=True):
        if r.value in (47, 48):
            f.material_index = 1 if r.value == 47 else 2

    x, y, z = q.T
    flush = (
        gauss(abs(x) - 0.448, 0.214) * gauss(z + 0.207, 0.128) * 0.44
        + gauss(x, 0.12) * gauss(z + 0.302, 0.089) * 0.26
    )
    flush += 0.25 * gauss(x, 0.138) * gauss(z - d.mouth * d.length, 0.053)
    colors = (
        rgb("ffe4ce") + (rgb("ff8e82") - rgb("ffe4ce")) * (flush * np.clip(-y * 2, 0, 1))[:, None]
    )
    layer = mesh.color_attributes.new(name="Flush", type="FLOAT_COLOR", domain="POINT")
    layer.data.foreach_set("color", np.column_stack((colors, np.ones(len(x)))).astype("f").ravel())
    normal = np.array([v.normal[:] for v in mesh.vertices])
    smooth = np.stack([x * 1.05, y - 0.18, z - 0.055], axis=1)
    smooth /= np.linalg.norm(smooth, axis=1, keepdims=True).clip(0.001)
    w = (0.86 * np.clip((-y - 0.28) * 3, 0, 1))[:, None]
    normal = normal * (1 - w) + smooth * w
    normal /= np.linalg.norm(normal, axis=1, keepdims=True).clip(0.001)
    mesh.normals_split_custom_set_from_vertices(normal.tolist())
    sub.use_custom_normals = True
    for label, (side, rows) in eyes.items():

        def pose(mode, side=side, rows=rows):
            v = q.copy()
            opening(d, side, rows, v, mode)
            return v

        # Paired modes below are combined once for both eyes.
        key(head, "Blink." + label, pose("Blink"), root)
        key(
            head,
            "Happy." + label,
            q + pose("Happy") - pose("Blink"),
            root,
            dict(b="Blink." + label, s="Smile"),
            "b*s",
        )
        for mode in ["ID.Spacing", "ID.Tilt", "ID.Aperture", "ID.LidArc", *EXPRESSION[:-1]]:
            data = pose(mode)
            if mode in ("ID.Spacing", "ID.Tilt"):
                key(head, mode + "." + label, data, root, dict(v=mode))
            else:
                key(
                    head,
                    mode + "." + label,
                    data,
                    root,
                    dict(v=mode, b="Blink." + label),
                    "v*(1-b)",
                )
    for name, field, scale in [
        ("Cheek", "cheek", 0.028),
        ("Jaw", "jaw", 0.035),
        ("Chin", "tip", 0.027),
        ("Length", "length", 0.033),
        ("Nose", "nose", 0.14),
    ]:
        from dataclasses import replace

        changes = shape(p, g, replace(d, **{field: getattr(d, field) + scale})) - shape(p, g, d)
        changes[list(g[27] | g[28] | g[37])] = 0
        key(head, "ID." + name, q + changes, root)
    for mode in ["ID.MouthWidth", *VOWELS, *EXPRESSION]:
        v = mouth(q, p, g, d, mode)
        if mode in VOWELS + ["Surprise"]:
            variables = dict(zip("aiueoh", [*VOWELS, "Surprise"], strict=True))
            var = next(k for k, b in variables.items() if mode == b)
            key(head, mode, v, root, variables, var + "/max(1,a+i+u+e+o+h)")
        else:
            key(head, mode, v, root)
    # The ink follows the source lip edge (centre to both corners) and all its keys.
    half = [767, 230, 289, 231, 233, 310, 232, 238]
    mirror = [int(np.argmin(((p - p[i] * [-1, 1, 1]) ** 2).sum(1))) for i in half[:0:-1]]
    lip_ids = mirror + half

    def seam(v):
        edge = v[lip_ids].copy()
        edge[:, 1] -= 0.023 * (1 - np.linspace(-1, 1, len(edge)) ** 2) + 0.016
        edge[:, 1] = np.minimum(
            edge[:, 1], -0.831 + 0.43 * edge[:, 0] ** 2 - (d.lips - 0.30) * 0.23
        )
        return edge

    lip = brush(
        "Lip seam",
        seam(q),
        np.sin(np.linspace(0, np.pi, len(lip_ids))) ** 0.44 * 0.007,
        paint("Rouge", "954348"),
        root,
    )
    for target in mesh.shape_keys.key_blocks:
        mode = target.name
        if mode in [
            "ID.MouthWidth",
            "ID.Length",
            "ID.Nose",
            "ID.Jaw",
            "ID.Chin",
            "ID.Cheek",
            *VOWELS,
            *EXPRESSION,
        ]:
            edge = seam(np.array([item.co[:] for item in target.data]))
            if mode in VOWELS + ["Surprise"]:
                var = next(k for k, b in variables.items() if mode == b)
                key(lip, mode, edge, root, variables, var + "/max(1,a+i+u+e+o+h)")
            else:
                key(lip, mode, edge, root)
    contour(head, 0.005)
    # Apply ink to the silhouette, suppress contour lines in the nostrils and throat.
    weight = head.vertex_groups.new(name="Outline")
    weight.add(list(range(len(p))), 1.0, "REPLACE")
    weight.add(list(g[45]), 0.2, "REPLACE")
    weight.add(list(g[47] | g[48] | g[49]), 0.01, "REPLACE")
    head.modifiers["Contour"].vertex_group = weight.name
    return head


def profile(root, camera):
    """Side-view corrective in camera space. Zero below 55 degrees for level shots."""
    for name in ("Studio Head", "Lip seam"):
        ob = bpy.data.objects[name]
        k = ob.shape_key_add(name="Profile", from_mix=False)
        if ob.type == "MESH":
            q = coordinates(ob.data)
            x, y, z = q.T
            # Narrow the bridge, preserve a projecting tip and shape the break below.
            front = np.clip((-y - 0.54) / 0.18, 0, 1)
            mask = front * gauss(x, 0.167)
            y += mask * (
                0.067 * gauss(z + 0.19, 0.096)
                - 0.04 * gauss(z + 0.309, 0.048)
                - 0.026 * gauss(z + 0.535, 0.085)
                + 0.019 * gauss(z + 0.65, 0.044)
            )
            x *= 1 - 0.25 * mask * gauss(z + 0.3, 0.101)
            k.data.foreach_set("co", q.astype("f").ravel())
        else:
            for pt, basis in zip(k.data, ob.data.shape_keys.key_blocks[0].data, strict=True):
                pt.co = basis.co
                pt.co.y += 0.008
        driver = k.driver_add("value").driver
        for target, axis, letters in [(root, 1, "abc"), (camera, 2, "uvw")]:
            for i, letter in enumerate(letters):
                v = driver.variables.new()
                v.type = "SINGLE_PROP"
                v.name = letter
                v.targets[0].id = target
                v.targets[0].data_path = f"matrix_world[{axis}][{i}]"
        driver.expression = "min(1,max(0,(.57-abs(a*u+b*v+c*w))/.45))"
