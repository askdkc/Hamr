"""Compile the reciprocal neural RGB reflection function into editable Cycles math nodes."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np


def input_value(tree, socket, arg):
    if isinstance(arg, bpy.types.NodeSocket):
        tree.links.new(arg, socket)
    else:
        socket.default_value = arg


class Graph:
    def __init__(self, tree):
        self.tree = tree
        self.y = 0

    def node(self, kind, x, *args):
        n = self.tree.nodes.new(kind)
        n.location = (x, self.y)
        for socket, arg in zip(n.inputs, args, strict=False):
            input_value(self.tree, socket, arg)
        return n

    def vec(self, operation, x, a, b):
        n = self.node("ShaderNodeVectorMath", x)
        n.operation = operation
        input_value(self.tree, n.inputs[0], a)
        input_value(self.tree, n.inputs[3 if operation == "SCALE" else 1], b)
        return n.outputs["Value" if operation == "DOT_PRODUCT" else "Vector"]

    def calc(self, operation, x, *args):
        n = self.node("ShaderNodeMath", x, *args)
        n.operation = operation
        return n.outputs[0]

    def xyz(self, x, *args):
        return self.node("ShaderNodeCombineXYZ", x, *args).outputs[0]


def network(tree, model, wi, wo):
    if model["version"] != "astrally.fiber-reflection-net/1":
        raise ValueError("expected a fibre reflection network")
    weights = np.asarray(model["hidden"], float)
    readout = np.asarray(model["readout"], float)
    if (
        weights.shape != (64, 10)
        or readout.shape != (65, 3)
        or not np.isfinite(weights).all()
        or not np.isfinite(readout).all()
    ):
        raise ValueError("invalid network")
    group = bpy.data.node_groups.new("Silk · reciprocal BRDF (sr⁻¹)", "ShaderNodeTree")
    for name, side in (("Light", "INPUT"), ("View", "INPUT"), ("Reflectance", "OUTPUT")):
        group.interface.new_socket(name=name, in_out=side, socket_type="NodeSocketVector")
    g = Graph(group)
    inputs = g.node("NodeGroupInput", -1950).outputs
    a, b = inputs[0], inputs[1]
    total = g.vec("ADD", -1690, a, b)
    g.y = -300
    diff = g.vec("SUBTRACT", -1690, a, b)
    x, y, z = g.node("ShaderNodeSeparateXYZ", -1490, diff).outputs
    terms = []
    for i, (s, t) in enumerate(((x, x), (x, y), (x, z), (y, y), (y, z), (z, z))):
        g.y = -210 * i
        terms.append(g.calc("MULTIPLY", -1260, s, t))
    g.y = 0
    first = g.xyz(-1040, *terms[:3])
    g.y = -640
    second = g.xyz(-1040, *terms[3:])
    outputs = []
    for i, w in enumerate(weights):
        pieces = []
        for j, feature in enumerate((total, first, second)):
            g.y = -i * 880 - j * 260
            pieces.append(g.vec("DOT_PRODUCT", -800, feature, w[3 * j : 3 * j + 3].tolist()))
        g.y = -i * 880
        t = g.calc("ADD", -590, *pieces[:2])
        g.y -= 390
        s = g.calc("ADD", -590, pieces[2], float(w[9]))
        g.y += 210
        act = g.calc("TANH", -190, g.calc("ADD", -390, t, s))
        outputs.append(g.vec("SCALE", 30, readout[i + 1].tolist(), act))
    # Balanced reduction limits SVM stack pressure and cancellation error.
    for level in range(6):
        merged = []
        for i in range(0, len(outputs), 2):
            g.y = -((i + 1) * 2**level - 0.5) * 880
            merged.append(g.vec("ADD", 250 + level * 215, outputs[i], outputs[i + 1]))
        outputs = merged
    value = g.vec("ADD", 1570, outputs[0], readout[0].tolist())
    parts = g.node("ShaderNodeSeparateXYZ", 1780, value).outputs
    rgb = []
    for i, u in enumerate(parts):
        g.y = -26000 - i * 300
        v = g.calc("MAXIMUM", 1990, 0.0, u)
        v = g.calc("MINIMUM", 2200, math.log1p(10000), v)
        rgb.append(g.calc("SUBTRACT", 2620, g.calc("EXPONENT", 2410, v), 1.0))
    g.node("NodeGroupOutput", 3070, g.xyz(2840, *rgb))
    ref = tree.nodes.new("ShaderNodeGroup")
    ref.node_tree = group
    ref.location = (-210, 0)
    for s, q in zip(ref.inputs, [wi, wo], strict=True):
        input_value(tree, s, q)
    return ref.outputs[0]


def silk_response(tree, model, light, normal, uv):
    """Effective Lambert gain matching f(light, view) at the fixed studio key axis."""
    g = Graph(tree)
    g.y = 850
    yarn = g.node("ShaderNodeTangent", -1600)
    yarn.direction_type = "UV_MAP"
    yarn.uv_map = uv
    v = g.vec("CROSS_PRODUCT", -1360, normal, yarn.outputs[0])
    u = g.vec("CROSS_PRODUCT", -1150, v, normal)
    g.y = 500
    eye = g.node("ShaderNodeNewGeometry", -1600).outputs["Incoming"]
    local = []
    for i, ray in enumerate((light, eye)):
        components = []
        for j, axis in enumerate((u, v, normal)):
            g.y = 830 - 270 * (i * 3 + j)
            components.append(g.vec("DOT_PRODUCT", -900, axis, ray))
        local.append(g.xyz(-640, *components))
    out = network(tree, model, *local)
    g.y = 0
    return g.vec("SCALE", 30, out, math.pi)


def probe(root, out):
    """Render 64 calibrated angle pairs on a flat emission target to test SVM numerical fidelity."""
    from garment_mesher_blender import metal

    bpy.ops.wm.read_factory_settings(use_empty=True)
    model = json.loads((root / "network.json").read_bytes())
    rows = np.array(json.loads((root / "angles.json").read_bytes())["holdout"][:64])
    scene = bpy.context.scene
    devices = metal(scene)
    mat = bpy.data.materials.new("Angular probe")
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    fields = []
    for k in ["wi", "wo"]:
        a = tree.nodes.new("ShaderNodeAttribute")
        a.attribute_name = k
        fields.append(a.outputs["Vector"])
    result = network(tree, model, *fields)
    e = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(result, e.inputs[0])
    tree.links.new(e.outputs[0], tree.nodes.new("ShaderNodeOutputMaterial").inputs[0])
    m = bpy.data.meshes.new("Angle targets")
    m.from_pydata(
        [(x, y, 0) for y in range(9) for x in range(9)],
        [],
        [(i, i + 1, i + 10, i + 9) for i in range(72) if i % 9 < 8],
    )
    for i, k in enumerate(["wi", "wo"]):
        a = m.attributes.new(k, "FLOAT_VECTOR", "FACE")
        a.data.foreach_set(
            "vector", np.ascontiguousarray(rows[:, 3 * i : 3 * i + 3], np.float32).ravel()
        )
    m.materials.append(mat)
    scene.collection.objects.link(bpy.data.objects.new("Test grid", m))
    bpy.ops.object.camera_add(location=(4, 4, 6))
    camera = scene.camera = bpy.context.object
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 8
    scene.render.resolution_percentage = 100
    scene.render.resolution_x = scene.render.resolution_y = 128
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.filepath = str(out / "probe.exr")
    bpy.ops.render.render(write_still=True)
    pixels = np.array(bpy.data.images.load(scene.render.filepath).pixels[:]).reshape(128, 128, 4)
    observed = pixels[8::16, 8::16, :3].reshape(-1, 3)
    a, b = rows[:, :3], rows[:, 3:6]
    i, j = np.triu_indices(3)
    f = np.column_stack((a + b, (a - b)[:, i] * (a - b)[:, j]))
    w = np.array(model["hidden"])
    h = np.column_stack((np.ones(len(f)), np.tanh(f @ w[:, :-1].T + w[:, -1])))
    expected = np.expm1(np.clip(h @ model["readout"], 0, np.log1p(10000)))
    err = float(abs(observed - expected).max())
    report = dict(
        devices=devices,
        angles=len(rows),
        max_abs_error=err,
        model_sha256=hashlib.sha256((root / "network.json").read_bytes()).hexdigest(),
        observed=observed.tolist(),
        expected=expected.tolist(),
    )
    (out / "probe.json").write_text(json.dumps(report, indent=2))
    if not np.isfinite(err) or err > 0.0001:
        raise ValueError(f"Cycles network deviates from numerical reference by {err}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from cycles_device import script_args

    source, dest = script_args()
    out = Path(dest).resolve()
    out.mkdir(exist_ok=False)
    probe(Path(source).resolve(), out)
