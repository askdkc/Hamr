"""Fitted Mint hair with hand-directed fringe, for the Studio Head frame.

Run inside Blender. The two looks use distinct CC0 meshes. Imported indices,
UV seams and split normals survive the fit. Secondary channels are displacements
from the same rest state and can be keyed directly or baked from the turn.
"""

import hashlib
from array import array
from math import asin, cos, exp, log1p, pi, sin, tanh
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

_STUDIO_HEAD_TOPOLOGY = "9e4754e77018bebaf5a0b028029cd876d554a9149790e813ae0ee8f94b2d195e"
_EAR_INDICES = (3173, 1130)
_CUTS = {
    # CC0 source object, hair space to head scale, crown offset
    "bob": ("Bob Haircut", (1.61, 1.60, 1.39), 0.065),
    "long": ("Long Female Hairstyle", (2.17, 2.01, 2.10), -0.60),
    "crop": ("Low Poly Short Hairstyle", (1.24, 1.19, 1.20), 0.27),
    "tie": ("Ponytail Hairstyle", (2.25, 2.18, 2.66), -1.13),
}
# Hair color, base, alternate, part, length multiplier, wave amplitude.
_LOOKS = [
    ("a54c41", "bob", "crop", -0.24, 0.93, 0.028),
    ("302d47", "long", "bob", 0.06, 1.18, 0.003),
    ("d89464", "long", "tie", -0.36, 0.92, 0.065),
    ("492e46", "tie", "long", 0.23, 0.96, 0.01),
    ("cb7882", "bob", "long", 0.01, 1.38, 0.075),
    ("78412f", "long", "crop", 0.36, 0.62, 0.125),
    ("b88959", "tie", "long", -0.06, 0.80, 0.045),
    ("709793", "long", "tie", -0.12, 1.05, 0.036),
    ("285566", "tie", "bob", -0.20, 0.71, 0.03),
    ("423857", "crop", "bob", 0.30, 0.91, 0.025),
]
# Forelock cuts. Tip azimuth, height, half-width, arc bias.
_FRINGE = [
    [
        (-0.80, 0.09, 0.22, -0.14),
        (-0.42, 0.34, 0.21, -0.04),
        (-0.19, 0.23, 0.11, 0.06),
        (0.12, 0.27, 0.26, -0.12),
        (0.54, 0.34, 0.26, 0.06),
        (0.77, 0.12, 0.12, 0.12),
    ],
    [
        (-0.81, 0.02, 0.18, -0.06),
        (-0.54, 0.25, 0.18, -0.04),
        (-0.29, 0.29, 0.18, 0.02),
        (-0.05, 0.23, 0.14, 0.03),
        (0.15, 0.28, 0.13, 0.01),
        (0.36, 0.31, 0.16, 0.02),
        (0.62, 0.23, 0.22, -0.06),
        (0.83, 0.05, 0.09, -0.04),
    ],
    [
        (-0.82, 0.03, 0.18, -0.07),
        (-0.52, 0.42, 0.19, -0.05),
        (-0.12, 0.31, 0.08, -0.08),
        (0.25, 0.35, 0.23, -0.13),
        (0.63, 0.36, 0.31, -0.06),
        (0.83, 0.13, 0.10, 0.02),
    ],
    [
        (-0.87, 0.13, 0.23, 0.16),
        (-0.54, 0.36, 0.24, 0.18),
        (-0.30, 0.44, 0.08, 0.20),
        (0.64, 0.33, 0.25, -0.11),
        (0.81, 0.12, 0.17, -0.04),
    ],
    [
        (-0.76, 0.20, 0.30, -0.18),
        (-0.42, 0.30, 0.21, -0.08),
        (-0.16, 0.29, 0.14, -0.04),
        (0.02, 0.21, 0.15, 0.07),
        (0.33, 0.29, 0.25, 0.03),
        (0.71, 0.18, 0.27, 0.15),
    ],
    [
        (-0.87, 0.18, 0.17, 0.02),
        (-0.55, 0.24, 0.25, -0.07),
        (-0.28, 0.32, 0.25, -0.05),
        (0.02, 0.21, 0.09, -0.12),
        (0.66, 0.22, 0.22, 0.19),
        (0.87, 0.01, 0.11, 0.10),
    ],
    [
        (-0.88, 0.13, 0.14, -0.02),
        (-0.58, 0.27, 0.21, 0.09),
        (-0.29, 0.32, 0.11, 0.09),
        (0.01, 0.13, 0.19, 0.09),
        (0.41, 0.30, 0.19, -0.09),
        (0.62, 0.24, 0.21, -0.06),
        (0.82, 0.17, 0.12, 0.11),
    ],
    [
        (-0.80, 0.09, 0.22, -0.08),
        (-0.52, 0.36, 0.19, -0.03),
        (-0.12, 0.46, 0.06, -0.12),
        (0.25, 0.46, 0.14, -0.15),
        (0.57, 0.33, 0.22, -0.11),
        (0.84, 0.18, 0.19, -0.03),
    ],
    [
        (-0.76, 0.20, 0.24, -0.08),
        (-0.44, 0.30, 0.18, -0.03),
        (-0.25, 0.33, 0.10, 0.01),
        (0.06, 0.27, 0.22, -0.08),
        (0.39, 0.37, 0.19, -0.10),
        (0.61, 0.31, 0.19, 0.02),
        (0.79, 0.12, 0.12, 0.11),
    ],
    [
        (-0.85, 0.03, 0.17, -0.02),
        (-0.49, 0.24, 0.31, 0.19),
        (-0.24, 0.30, 0.12, 0.17),
        (-0.05, 0.09, 0.21, 0.17),
        (0.56, 0.36, 0.15, 0.02),
        (0.79, 0.14, 0.21, 0.03),
    ],
]


def _ramp(t):
    x = min(1.0, max(0.0, t))
    return x * x * (3.0 - 2.0 * x)


def _palette(code):
    rgb = tuple((int(code[i : i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4))
    mats = []
    for name, gain, light in (
        ("Silk", 1.0, 0.0),
        ("Deep", 0.53, 0.0),
        ("Ink", 0.26, 0.0),
        ("Satin", 1.18, 0.012),
        ("Gleam", 1.4, 0.092),
    ):
        mat = bpy.data.materials.new("Hair • " + name)
        color = tuple(min(1.0, v * gain + light) for v in rgb)
        mat.diffuse_color = (*color, 1.0)
        mat.use_nodes = True
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        nodes.clear()
        normal = nodes.new("ShaderNodeNewGeometry")
        dot = nodes.new("ShaderNodeVectorMath")
        dot.operation = "DOT_PRODUCT"
        dot.inputs[1].default_value = (-0.43, -0.54, 0.72)
        bands = nodes.new("ShaderNodeValToRGB")
        bands.color_ramp.interpolation = "EASE"
        for i, (position, scale) in enumerate(
            ((0.0, 0.46), (0.19, 0.60), (0.23, 0.96), (0.83, 1.17))
        ):
            element = (
                bands.color_ramp.elements[i] if i < 2 else bands.color_ramp.elements.new(position)
            )
            element.position = position
            element.color = (*[min(1.0, v * scale) for v in color], 1.0)
        emission = nodes.new("ShaderNodeEmission")
        out = nodes.new("ShaderNodeOutputMaterial")
        links.new(normal.outputs["Normal"], dot.inputs[0])
        links.new(dot.outputs["Value"], bands.inputs[0])
        links.new(bands.outputs[0], emission.inputs[0])
        links.new(emission.outputs[0], out.inputs[0])
        for i, node in enumerate((normal, dot, bands, emission, out)):
            node.location = (i * 280 - 740, 0)
        mats.append(mat)
    return mats


def _drape(point, cut, part, length, wave):
    _, scale, bias = _CUTS[cut]
    x, y, z = [a * b for a, b in zip(point, scale, strict=True)]
    z += bias
    y += 0.065
    if cut == "bob":
        # Compress the irregular lower edge into an inward nape curve.
        weight = _ramp((y + 0.10) / 0.38) * _ramp((-z - 0.44) / 0.41)
        z += (0.76 * weight) * (-0.95 - 0.13 * x * x - z)
    if cut == "tie":
        y += 0.20
        z += 0.44 * _ramp((-y - 0.21) / 0.53) * _ramp((1.13 - z) / 0.8)
    if cut == "crop":
        z += 0.34 * _ramp((-y - 0.15) / 0.48) * _ramp((0.61 - z) / 0.45)
    if cut == "long":
        y += 0.08 * min(0.0, z)
        opening = _ramp((-y - 0.07) / 0.84) * _ramp((0.96 - z) / 0.86) * _ramp((z + 1.1) / 0.78)
        x += 0.16 * tanh(4 * x) * opening
        y += 0.48 * opening
    # Shift the center part independently of the side silhouette.
    x += 0.56 * part * exp(-3 * x * x) * _ramp((0.23 - y) / 0.76) * _ramp((z - 0.16) / 0.54)
    if z < 0.0:
        x += wave * sin(5.2 * z + part) * _ramp(-z / 0.82) * tanh(5 * x)
        z *= length
    return Vector((x, y, z))


def _lock_mesh(index, part, length, wave, cut):
    """Closed tapered lock sections plus narrow, surface-following gleams."""
    points, faces, inks = [], [], []
    strands = list(_FRINGE[index])
    for s in (-1, 1):
        drop = (0.74 + s * part * 0.45) * length
        strands.extend(
            [
                (s * 1.14, -drop, 0.115, s * 0.065),
                (s * 1.01, -drop * 0.65, 0.039, s * 0.050),
            ]
        )
    rings, sides = 29, 12

    def lock(k, az, tip, width, bend, split=0):
        start = len(points)
        trailing = abs(az) > 1.5
        root = 0.90 * az + 0.24 * part if trailing else 0.79 * az + 0.57 * part
        a0 = (0.94 if trailing else 1.19) - 0.06 * cos(4 * k)
        a1 = asin((tip - 0.18) / 1.245) if tip > 0.18 else (tip - 0.18) / 1.245
        power = 0.44 if index in (1, 4, 8) else 0.75
        direction = 1 if az > part else -1
        turn = (0.068 + 0.069 * cos(2.4 * k)) * direction
        if split:
            turn += 0.043 * split
        depth = (0.016 + width * 0.173) if not split else (0.005 + width * 0.183)

        def surface(t, phase, offset=0.0):
            a = (1 - t) * a0 + t * a1
            z = 0.18 + 1.245 * (sin(a) if a > 0 else a)
            r = cos(max(a, 0.0))
            mid = root * (1.0 - t) + az * t + bend * sin(t * pi) - turn * sin(t * t * pi)
            if not trailing and tip < 0:
                # Open the eye silhouette before the temple lock turns back in.
                side = _ramp((abs(az) - 0.62) / 0.32)
                arc = _ramp((0.76 - z) / 0.62) * _ramp((z + 0.79) / 0.49)
                mid += direction * side * arc * (0.15 + 0.135 * _ramp((1.15 - abs(mid)) / 0.24))
            if z < 0:
                mid += wave * sin(6 * z + k) * _ramp(-z / 0.48) - direction * 0.082 * _ramp(
                    -z / 0.58
                )
            taper = 0.004 + 0.996 * max(0.0, sin(pi * t)) ** 0.40 * max(0.0, 1.0 - t**4) ** power
            lift = (0.092 + 0.022 * sin(k * 4.1)) * taper - 0.155 * _ramp((0.45 - t) / 0.43)
            lift -= 0.062 * _ramp((t - 0.69) / 0.35)
            if split:
                lift += 0.049 * taper
            theta = mid + width * taper * sin(phase)
            dist = r * (1.0 + lift) + depth * cos(phase) * taper + offset
            if trailing:
                dist += 0.006 * taper - 0.019 * _ramp((-z - 0.16) / 0.60)
                dist -= 0.17 * _ramp((z - 0.68) / 0.43)
                dist -= 0.093 * _ramp((abs(az) - 2.34) / 0.51)
                dist -= 0.082 * _ramp((t - 0.73) / 0.27)
            return (1.016 * sin(theta) * dist, 0.055 - 1.09 * cos(theta) * dist, z)

        for j in range(rings):
            t = j / (rings - 1)
            for side in range(sides):
                points.append(surface(t, side * 2 * pi / sides))
                if j == 0:
                    continue
                p = start + j * sides + side
                nxt = start + j * sides + (side + 1) % sides
                faces.append((p, nxt, nxt - sides, p - sides))
                base = 3 if k % 3 == 1 and not split else 0
                if 3 <= side < 9:
                    base = 1
                if side in (3, 8):
                    base = 2
                inks.append(base)
        end = start + (rings - 1) * sides
        faces.extend(
            [
                tuple(range(start + sides - 1, start - 1, -1)),
                tuple(range(end, end + sides)),
            ]
        )
        inks.extend([1, 2])

        if abs(az) < 0.74 and not split and width > 0.078 and k % 5 != 2:
            center = 0.725 - 0.078 * az**2 + 0.026 * cos(k * 2.3)
            t0 = (a0 - asin((center - 0.18) / 1.245)) / (a0 - a1)
            # The two pinched strokes are independent facets of one gleam.
            for m, half in ((0, 0.047), (1, 0.029), (2, 0.019)):
                if m == 2 and (k % 2 or width < 0.18):
                    continue
                h = (0.83 + 0.20 * cos(k + m)) * half / (a0 - a1)
                for j in range(8):
                    v = j / 7
                    t = t0 + (2 * v - 1) * h + m * 0.011 * cos(3 * k + m)
                    angle = -0.35 + 0.31 * m + 0.06 * sin(pi * v) + 0.09 * cos(3 * k) + 0.21 * v
                    spread = (0.131 - 0.027 * m) * (0.012 + sin(pi * v) ** 1.29)
                    points.extend(
                        [
                            surface(t, angle - spread, 0.004),
                            surface(t, angle + spread, 0.004),
                        ]
                    )
                    if j:
                        p = len(points) - 2
                        faces.append((p, p + 1, p - 1, p - 2))
                        inks.append(4)

    for k, (az, tip, width, bend) in enumerate(strands):
        sign = 1 if az > part else -1
        if tip > 0:
            tip -= (0.05, 0.078, 0.035, 0.025, 0.042, 0.052, 0.043, 0.03, 0.085, 0.055)[index]
        lock(k, az, tip, width * 0.98, bend)
        if width > 0.10:
            lock(
                k,
                az + sign * width * 0.53,
                tip + 0.075 * cos(4.6 * k),
                width * 0.24,
                bend * 0.81,
                sign,
            )
            if k % 3 == 1 or width > 0.205:
                lock(
                    k,
                    az - sign * width * 0.50,
                    tip - 0.023 + 0.04 * sin(2 * k),
                    width * 0.113,
                    bend * 0.85,
                    -sign,
                )
    if cut in ("bob", "long"):
        # Staggered, swept layers continue the Mint crown to the nape.
        drop = (0.965 if cut == "bob" else 2.29) * length
        for side in (-1, 1):
            for i, (angle, width, arc, fall) in enumerate(
                (
                    (1.57, 0.122, 0.095, 0.84),
                    (1.83, 0.198, -0.065, 0.99),
                    (2.13, 0.114, 0.047, 0.88),
                    (2.28, 0.052, 0.095, 1.02),
                    (2.56, 0.208, -0.057, 0.97),
                    (2.87, 0.14, 0.09, 0.89),
                    (3.06, 0.125, 0.023, 0.98),
                )
            ):
                tip = -drop * (fall + 0.035 * side * cos(4 * i + index))
                lock(17 + i, side * angle, tip, width, side * arc)
    mesh = bpy.data.meshes.new("Cut fringe")
    mesh.from_pydata(points, [], faces)
    mesh.update()
    return bpy.data.objects.new("Cut fringe", mesh), array("i", inks)


def _scalp_envelope(mesh):
    """Enclose the continuous head, ears and neck without following socket or lip walls."""
    if len(mesh.vertices) != 4118 or len(mesh.polygons) != 4134:
        raise ValueError("Expected Studio Head topology in head-local space")
    indices = array("i", [0]) * len(mesh.loops)
    mesh.loops.foreach_get("vertex_index", indices)
    if hashlib.sha256(indices).hexdigest() != _STUDIO_HEAD_TOPOLOGY:
        raise ValueError("Incompatible Studio Head corner ordering")
    crown = max(v.co.z for v in mesh.vertices)
    if not 1.0 < crown < 1.5:
        raise ValueError("Fit the Studio Head identity before attaching hair")
    hull = bmesh.new()
    try:
        vertices = [hull.verts.new(v.co) for v in mesh.vertices]
        bmesh.ops.convex_hull(hull, input=vertices)
        hull.verts.index_update()
        hull.normal_update()
        # Vertex correspondence fixes the outermost ear landmarks even if
        # a broad cheek or crown extends farther laterally on a given design.
        peaks = [mesh.vertices[i].co.copy() for i in _EAR_INDICES]
        return BVHTree.FromBMesh(hull), peaks
    finally:
        hull.free()


def _lag_channels(point):
    x, y, z = point
    gain = 0.055 * _ramp((0.76 - z) / 0.88) + 0.14 * _ramp((-0.12 - z) / 1.35)
    yaw = gain * Vector((0.04 - y, x, 0))
    pitch = gain * Vector((0, 0.16 - z, y - 0.04)) * 0.51
    return yaw, pitch


def _clearance(point, envelope):
    tree, ears = envelope
    _x, y, z = point
    # Radial projection preserves neighboring faces across the crown, where
    # a nearest-triangle choice inside the dome can switch across a ridge.
    center = Vector((0.0, 0.015, min(0.12, max(-0.95, z))))
    direction = (point - center).normalized()
    q, normal, _, _ = tree.ray_cast(center, direction)
    if q is None:
        raise ValueError("Studio Head envelope is not closed")
    front = _ramp((-y - 0.16) / 0.46) * _ramp((0.59 - abs(z)) / 0.32)
    shell = 0.035 + 0.092 * front
    # Reserve room for either sign of each displacement at the support plane.
    yaw, pitch = _lag_channels(point)
    shell += abs(yaw.dot(normal)) + abs(pitch.dot(normal))
    offset = shell - (point - q).dot(normal)
    if offset > -0.1:
        point += direction * (log1p(exp(42 * offset)) / 42) / max(0.48, normal.dot(direction))
    # Smooth the rim across the thin projecting helix. Individual nearest
    # planes switch abruptly at this edge and can fold an imported face.
    if abs(point.x) > 0.28:
        ear = ears[point.x > 0]
        bound = abs(ear.x) + 0.084 - 0.84 * (point.y - ear.y) ** 2 - 0.61 * (point.z - ear.z) ** 2
        strength = _ramp((abs(point.x) - 0.28) / 0.20)
        point.x += (
            (1 if point.x > 0 else -1) * strength * log1p(exp(34 * (bound - abs(point.x)))) / 34
        )
    return point


def _bind(obj, parent, scalp, tree, palette, slot):
    obj.parent = parent
    obj.location = (0, 0, 0)
    obj["cut"] = slot
    obj["scalp"] = scalp.name
    obj["space"] = "Studio Head, local Z up"
    bpy.context.scene.collection.objects.link(obj)
    mesh = obj.data
    mesh.materials.clear()
    for mat in palette:
        mesh.materials.append(mat)
    for p in mesh.polygons:
        p.use_smooth = True

    # Project the compressed interior of each lock out of the neutral head and
    # reserve clearance at the temples for brows, lids and the upper lash line.
    groups = {"Crown": [], "Fringe": [], "Side.L": [], "Side.R": [], "Back": []}
    for v in mesh.vertices:
        v.co = _clearance(v.co.copy(), tree)
        x, y, z = v.co
        key = (
            "Crown"
            if z > 0.76
            else "Back"
            if y > 0.22
            else "Fringe"
            if abs(x) < 0.68
            else "Side.L"
            if x > 0
            else "Side.R"
        )
        groups[key].append(v.index)
    for name, ids in groups.items():
        if ids:
            obj.vertex_groups.new(name=name).add(ids, 1.0, "REPLACE")
    mesh.update()
    obj.shape_key_add(name="Basis", from_mix=False)
    yaw = obj.shape_key_add(name="Lag.Yaw", from_mix=False)
    pitch = obj.shape_key_add(name="Lag.Pitch", from_mix=False)
    for key in (yaw, pitch):
        key.slider_min = -1.0
    for v in mesh.vertices:
        twist, sway = _lag_channels(v.co)
        yaw.data[v.index].co += twist
        pitch.data[v.index].co += sway


def fit(number, parent, scalp, source=None):
    """Fit two hair options to one neutral head, before keying the performance."""
    if not 1 <= number <= 10:
        raise ValueError("Unsupported head family")
    if source is None:
        source = Path(__file__).with_name("Mint-Hair.blend")
        if not source.exists():
            source = Path(__file__).resolve().parents[2] / "hair/data/Hair-Fur/CC0/Mint-Hair.blend"
    tree = _scalp_envelope(scalp.data)
    code, main, alt, part, length, wave = _LOOKS[number - 1]
    mats = _palette(code)
    with bpy.data.libraries.load(str(source), link=False) as (_, data):
        data.objects = [_CUTS[cut][0] for cut in (main, alt)]
    result = {
        "license": "CC0-1.0",
        "sha256": hashlib.sha256(Path(source).read_bytes()).hexdigest(),
        "hair_srgb": code,
        "scalp": scalp.name,
        "looks": {},
    }
    for slot, cut, base in zip("AB", (main, alt), data.objects, strict=True):
        name, scale, bias = _CUTS[cut]
        base.asset_clear()
        base.name = f"Hair.{slot}.{name}"
        for v in base.data.vertices:
            v.co = _drape(v.co, cut, part, length, wave)
        fringe, ink = _lock_mesh(number - 1, part, length, wave, cut)
        fringe.name = f"Hair.{slot}.Fringe"
        for obj in (base, fringe):
            _bind(obj, parent, scalp, tree, mats, slot)
        fringe.data.polygons.foreach_set("material_index", ink)
        result["looks"][slot] = {
            "source": name,
            "scale": scale,
            "crown_offset": bias,
            "part": part,
            "length": length,
            "wave": wave,
            "vertices": len(base.data.vertices),
        }
    select("A", parent)
    return result


def _objects(parent):
    objects = parent.children if parent else bpy.context.scene.objects
    return [o for o in objects if o.name.startswith("Hair.") and o.get("cut") in ("A", "B")]


def select(style, parent=None):
    if style not in ("A", "B", None):
        raise ValueError("Expected A, B or None")
    for obj in _objects(parent):
        obj.hide_render = obj.hide_viewport = obj["cut"] != style


def bake(parent, fps, frames):
    """Bake lag from continuous local Euler angles at a fixed 240 Hz solver rate."""
    if isinstance(frames, int):
        frames = range(1, frames + 1)
    if fps not in (24, 30, 60, 120):
        raise ValueError("Bake at 24, 30, 60 or 120 fps")
    scene = bpy.context.scene
    hold = scene.frame_current
    objects = _objects(parent)
    prev = None
    last = None
    for f in frames:
        if last is not None and f != last + 1:
            raise ValueError("Frames must be consecutive")
        last = f
        scene.frame_set(f)
        goal = Vector((parent.rotation_euler.z, parent.rotation_euler.x))
        if prev is None:
            prev = goal
            follower = goal.copy()
            speed = Vector((0.0, 0.0))
        steps = 240 // fps
        for n in range(1, steps + 1):
            target = prev.lerp(goal, n / steps)
            speed += ((target - follower) * 360.0 - speed * 23.0) / 240.0
            follower += speed / 240.0
        lag = follower - goal
        for obj in objects:
            keys = obj.data.shape_keys.key_blocks
            for name, value in zip(("Lag.Yaw", "Lag.Pitch"), lag, strict=True):
                key = keys[name]
                key.value = max(-1.0, min(1.0, value * 2.3))
                key.keyframe_insert(data_path="value", frame=f)
        prev = goal
    scene.frame_set(hold)


def above_shoulders(root):
    """Optional short style for the Studio torso. Preserve rest length in Basis."""
    for obj in _objects(root):
        keys = obj.data.shape_keys.key_blocks
        if "Above shoulders" in keys:
            raise ValueError("Short style already applied")
        short = obj.shape_key_add(name="Above shoulders", from_mix=False)
        for v in obj.data.vertices:
            length = max(0.0, -v.co.z - 0.76)
            if not length:
                continue
            short.data[v.index].co.z = -0.76 - 0.30 * length / (0.30 + length)
        short.value = 1.0
        for name in ("Lag.Yaw", "Lag.Pitch"):
            lag = keys[name]
            correction = obj.shape_key_add(name="Short " + name, from_mix=False)
            correction.slider_min = -1
            for v in obj.data.vertices:
                w = _ramp((-v.co.z - 0.76) / 0.5)
                correction.data[v.index].co -= w * (lag.data[v.index].co - v.co) * 0.85
            driver = correction.driver_add("value").driver
            for label, channel in (("s", short), ("v", lag)):
                variable = driver.variables.new()
                variable.name = label
                variable.type = "SINGLE_PROP"
                variable.targets[0].id_type = "KEY"
                variable.targets[0].id = obj.data.shape_keys
                variable.targets[0].data_path = channel.path_from_id("value")
            driver.expression = "s*v"
