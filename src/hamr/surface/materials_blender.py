"""Blender-hosted surface compiler. Run as a script with a validated JSON request."""

import json
import math
import sys
from pathlib import Path

import bpy


class Graph:
    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, name):
        node = self.tree.nodes.new(kind)
        node.name = node.label = name
        depth, row = divmod(len(self.tree.nodes), 7)
        node.location = (-1300 + 215 * depth, -210 * row)
        return node

    def put(self, endpoint, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, endpoint)
        else:
            endpoint.default_value = value

    def math(self, op, a, b=0.0):
        node = self.node("ShaderNodeMath", f"{op.title()} thread field")
        node.operation = op
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs[0]

    def mul(self, a, b):
        return self.math("MULTIPLY", a, b)

    def add(self, a, b):
        return self.math("ADD", a, b)

    def band(self, a):
        return self.add(0.5, self.mul(0.5, self.math("COSINE", self.mul(math.tau, a))))

    def noise(self, uv, scale, detail, label):
        node = self.node("ShaderNodeTexNoise", label)
        self.put(node.inputs["Vector"], uv)
        node.inputs["Scale"].default_value = scale
        node.inputs["Detail"].default_value = detail
        return node.outputs["Fac"]

    def bump(self, height, millimeters, label):
        node = self.node("ShaderNodeBump", label)
        node.inputs["Distance"].default_value = millimeters / 1000
        node.inputs["Strength"].default_value = 0.78
        self.put(node.inputs["Height"], height)
        return node.outputs["Normal"]

    def mix(self, a, b, amount, label):
        node = self.node("ShaderNodeMixShader", label)
        for socket, value in zip(node.inputs, (amount, a, b), strict=True):
            self.put(socket, value)
        return node.outputs[0]

    def tint(self, base, factor, label):
        node = self.node("ShaderNodeMixRGB", label)
        node.blend_type = "MULTIPLY"
        node.inputs[0].default_value = 1.0
        self.put(node.inputs[1], base)
        self.put(node.inputs[2], factor)
        return node.outputs[0]


def surface_group(record):
    """Return a reusable shader node group and its measured construction features."""
    ident, p = record["id"], record["parameters"]
    group = bpy.data.node_groups.new(f"Astrally::{ident}::Surface v1", "ShaderNodeTree")
    group.interface.new_socket(name="Base Color", in_out="INPUT", socket_type="NodeSocketColor")
    group.interface.new_socket(name="Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    group.use_fake_user = True
    g = Graph(group)
    group_in = g.node("NodeGroupInput", "Editable linear pigment")
    group_out = g.node("NodeGroupOutput", "Optical layers")
    group_out.location = (950, 0)
    main = g.node("ShaderNodeBsdfPrincipled", "Surface substrate")
    main.location = (360, 160)
    base = group_in.outputs["Base Color"]
    pairs = {
        "Roughness": "roughness",
        "Metallic": "metallic",
        "Anisotropic IOR Level": "anisotropy",
        "Sheen Weight": "sheen_weight",
        "Sheen Roughness": "sheen_roughness",
        "Coat Weight": "coat_weight",
        "Coat Roughness": "coat_roughness",
    }
    for name, key in pairs.items():
        # Do not silently drop a required socket or degrade to a specular-only substrate.
        socket = main.inputs.get(name)
        if socket is None and key == "anisotropy":
            socket = main.inputs.get("Anisotropic")
        if socket is None:
            raise RuntimeError(f"Unsupported Blender Principled socket {name!r}")
        socket.default_value = p[key]
    if p["ior"] is not None:
        main.inputs["IOR"].default_value = p["ior"]
    base_color, normal, mask = base, None, None
    features = [p["weave"]]
    weave = p["weave"]
    uv = None
    if weave != "smooth" or p["anisotropy"] >= 0.07:
        uv_node = g.node("ShaderNodeUVMap", "Authored weave UV")
        uv_node.uv_map = record["uv_map"]
        uv = uv_node.outputs["UV"]
    if p["anisotropy"] >= 0.07 or weave == "brocade":
        tangent = g.node("ShaderNodeTangent", "Warp-aligned reflection")
        tangent.direction_type = "UV_MAP"
        tangent.uv_map = record["uv_map"]
        g.put(main.inputs["Tangent"], tangent.outputs[0])
        features.append("uv_tangent")
    if weave != "smooth":
        sep = g.node("ShaderNodeSeparateXYZ", "Warp / weft")
        g.put(sep.inputs["Vector"], uv)
        phase_u, phase_v = (
            g.mul(sep.outputs[key], span / (p["weave_pitch_mm"] * (1 + strain)))
            for key, span, strain in zip(
                ("X", "Y"), record["uv_span_mm"], record["strain"], strict=True
            )
        )
        u, v = g.band(phase_u), g.band(phase_v)
        if weave in ("plain", "brocade"):
            checker = g.math(
                "FLOORED_MODULO", g.add(g.math("FLOOR", phase_u), g.math("FLOOR", phase_v)), 2.0
            )
            height = g.add(g.mul(u, checker), g.mul(v, g.math("SUBTRACT", 1.0, checker)))
            features.append("warp_weft")
            if weave == "brocade":
                # Stylised repeat: raised directional metal thread, not simply orange pigment.
                cu, cv = g.band(g.mul(phase_u, 1 / 32)), g.band(g.mul(phase_v, 1 / 27))
                mask = g.math("GREATER_THAN", g.mul(cu, cv), 0.56)
                height = g.add(g.mul(height, 0.38), g.mul(mask, g.add(0.20, g.mul(u, 0.42))))
                features.append("metal_thread_mask")
        elif weave == "twill":
            height = g.add(g.mul(g.band(g.add(phase_u, g.mul(phase_v, 0.5))), 0.78), g.mul(v, 0.22))
            features.append("twill_diagonal")
        elif weave == "satin":
            height = g.add(g.mul(u, 0.91), g.mul(g.band(g.mul(phase_v, 0.2)), 0.09))
            features.append("satin_float")
        elif weave == "knit":
            loop = g.band(g.add(phase_v, g.mul(u, 0.44)))
            height = g.mul(loop, g.add(0.60, g.mul(u, 0.40)))
            features.append("knit_loop")
        elif weave == "brush":
            height = g.add(g.mul(v, 0.70), g.mul(g.band(g.mul(phase_v, 1.414)), 0.30))
            features.append("directional_microgroove")
        else:
            scale = sum(record["uv_span_mm"]) / (2 * p["weave_pitch_mm"])
            if weave == "pile":
                height = g.add(
                    g.mul(g.noise(uv, scale * 0.23, 2.0, "Pile clumps"), 0.52),
                    g.mul(g.noise(uv, scale, 1.0, "Pile microfuzz"), 0.48),
                )
                features.append("pile_sheen")
            elif weave == "grain":
                height = g.noise(uv, scale, 2.0, "Leather grain")
            else:  # irregular crepe yarn twist
                height = g.add(g.mul(g.noise(uv, scale, 2.0, "Crepe yarn"), 0.82), g.mul(v, 0.18))
        normal = g.bump(height, p["bump_height_mm"], "Millimetre microrelief")
        contrast = 0.12 if weave not in {"brocade", "twill", "pile"} else 0.22
        if weave == "brush":
            contrast = 0.05
        t = g.add(1 - contrast, g.mul(contrast, height))
        base_color = g.tint(base, t, "Colour at thread scale")
        g.put(main.inputs["Normal"], normal)
        g.put(main.inputs["Coat Normal"], normal)
        features.append("microrelief")
    g.put(main.inputs["Base Color"], base_color)
    result = main.outputs["BSDF"]
    if mask is not None:
        yarn = g.node("ShaderNodeBsdfPrincipled", "Raised brocade metallic thread")
        yarn.inputs["Base Color"].default_value = (0.67, 0.40, 0.10, 1.0)
        yarn.inputs["Metallic"].default_value = 0.88
        yarn.inputs["Roughness"].default_value = 0.27
        g.put(yarn.inputs["Normal"], normal)
        g.put(yarn.inputs["Tangent"], main.inputs["Tangent"].links[0].from_socket)
        aniso = yarn.inputs.get("Anisotropic IOR Level") or yarn.inputs.get("Anisotropic")
        if aniso is None:
            raise RuntimeError("Brocade requires Blender's anisotropic input")
        aniso.default_value = 0.45
        result = g.mix(result, yarn.outputs[0], mask, "Pattern-controlled backing / thread")
    if p["thin_translucency_artist"] > 0:
        thin = g.node("ShaderNodeBsdfTranslucent", "Thin fabric forward diffusion")
        g.put(thin.inputs["Color"], base_color)
        if normal is not None:
            g.put(thin.inputs["Normal"], normal)
        result = g.mix(
            result,
            thin.outputs[0],
            p["thin_translucency_artist"],
            "Thin substrate transmission mix",
        )
        features.append("thin_diffuse_transmission")
    if p["sheen_weight"] > 0:
        features.append("grazing_sheen")
    if p["coat_weight"] > 0:
        features.append("dielectric_coat")
    if p["metallic"] > 0:
        features.append("conductive_substrate")
    g.put(group_out.inputs["Shader"], result)
    group["astrally_version"] = record["version"]
    group["astrally_source_sha256"] = record["source_sha256"]
    group["astrally_features"] = features
    return group, features


def make_material(record):
    """Author a material and preserve the group's editable pigment input."""
    ident, p = record["id"], record["parameters"]
    name = f"Astrally::{ident}"
    existing = bpy.data.materials.get(name)
    if existing is not None:
        previous = json.loads(existing.get("astrally_recipe", "{}"))
        node = (
            existing.node_tree.nodes.get("Astrally optical stack") if existing.node_tree else None
        )
        if previous != record or node is None or node.node_tree is None:
            raise ValueError(f"Material name {name!r} already exists with a different graph recipe")
        group = node.node_tree
        return existing, dict(
            id=ident,
            material=existing.name,
            group=group.name,
            features=list(group.get("astrally_features", ())),
            nodes=len(group.nodes),
            links=len(group.links),
        )
    material = bpy.data.materials.new(name)
    material.use_nodes = material.use_fake_user = True
    material.diffuse_color = (*p["base_color_linear"], 1)
    material.node_tree.nodes.clear()
    g = Graph(material.node_tree)
    group, features = surface_group(record)
    instance = g.node("ShaderNodeGroup", "Astrally optical stack")
    instance.node_tree = group
    instance.location = (-270, 0)
    instance.inputs["Base Color"].default_value = material.diffuse_color
    terminal = g.node("ShaderNodeOutputMaterial", "Material output")
    terminal.location = (30, 0)
    g.put(terminal.inputs["Surface"], instance.outputs[0])
    material["astrally_recipe"] = json.dumps(record, sort_keys=True, separators=(",", ":"))
    if "finish" in record:
        material["finish"] = record["finish"]
    if p["weave_pitch_mm"] > 0:
        material["repeat_mm"] = p["weave_pitch_mm"]
    return material, dict(
        id=ident,
        material=material.name,
        group=group.name,
        features=features,
        nodes=len(group.nodes),
        links=len(group.links),
    )


def attach(material, record, name, slot):
    target = bpy.data.objects.get(name)
    if target is None or target.type != "MESH" or target.library or target.data.library:
        raise ValueError("Select one existing editable mesh object")
    requires_uv = (
        record["parameters"]["weave"] != "smooth" or record["parameters"]["anisotropy"] >= 0.07
    )
    uv_map = record["uv_map"]
    if requires_uv and (
        (uv_map and target.data.uv_layers.get(uv_map) is None)
        or (not uv_map and not any(layer.active_render for layer in target.data.uv_layers))
    ):
        raise ValueError("Material needs a valid authored UV map on the selected mesh")
    if target.data.users > 1:
        target.data = target.data.copy()
    slots = target.data.materials
    if slot > len(slots):
        raise ValueError("Select an existing slot or the next sequential slot")
    if slot == len(slots):
        slots.append(material)
    else:
        target.material_slots[slot].material = material
    if not any(p.material_index == slot for p in target.data.polygons):
        raise ValueError("The selected slot is not assigned to any faces")
    return dict(object=target.name, material=target.material_slots[slot].material.name, slot=slot)


def swatch_mesh(name, x, y, material, uv_map, y_scale):
    # Identical smoothly curved quadrilateral panels, so material changes cannot hide behind shape.
    width = 1.16
    height = 0.88
    n = 36
    xyz = []
    for j in range(n):
        v = j / (n - 1)
        for i in range(n):
            u = i / (n - 1)
            ripple = 0.106 * math.cos(math.tau * (u + 0.11 * math.sin(math.pi * v)))
            curl = 0.081 * (2 * v - 1) ** 2
            xyz.append((x + width * (u - 0.5), y + height * y_scale * (v - 0.5), ripple + curl))
    faces = [
        (j * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i)
        for j in range(n - 1)
        for i in range(n - 1)
    ]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(xyz, [], faces)
    mesh.update()
    mapping = mesh.uv_layers.new(name=uv_map or "MaterialUV")
    mapping.active_render = True
    for loop in mesh.loops:
        j, i = divmod(loop.vertex_index, n)
        mapping.uv[loop.index].vector = (i / (n - 1), j / (n - 1))
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    mesh.materials.append(material)


def label_material():
    m = bpy.data.materials.new("Legends")
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.72, 0.78, 0.86, 1.0)
    bsdf.inputs["Emission Color"].default_value = (0.72, 0.78, 0.86, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 0.7
    return m


def label_for(ident, x, y, material):
    data = bpy.data.curves.new(f"Label::{ident}", "FONT")
    data.body = ident.replace("_", " ")
    data.size = 0.122
    data.align_x = "CENTER"
    obj = bpy.data.objects.new(data.name, data)
    obj.location = (x, y - 0.63, 0.02)
    bpy.context.scene.collection.objects.link(obj)
    data.materials.append(material)


def arrange(records, materials, config):
    scene = bpy.context.scene
    for obj in tuple(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    cols = min(6, len(records))
    rows = (len(records) + cols - 1) // cols
    tile = 1.55
    uspan, vspan = records[0]["uv_span_mm"]
    metre = uspan / 1160
    ratio_y = 1.16 * vspan / (0.88 * uspan)
    y_step = max(tile, 0.88 * ratio_y + 0.55)
    legend = label_material()
    for i, (record, mat) in enumerate(zip(records, materials, strict=True)):
        col, row = i % cols, i // cols
        x, y = (col - (cols - 1) / 2) * tile, ((rows - 1) / 2 - row) * y_step
        swatch_mesh(f"Swatch::{record['id']}", x, y + 0.055, mat, record["uv_map"], ratio_y)
        label_for(record["id"], x, y - max(0.0, 0.44 * (ratio_y - 1)), legend)
    camera = bpy.data.cameras.new("Matched ortho camera")
    camera.type = "ORTHO"
    camera.ortho_scale = max(cols * tile, rows * y_step) * metre
    camera.clip_start = max(0.000001, 0.003 * metre)
    camera.clip_end = 110 * metre
    obj = bpy.data.objects.new(camera.name, camera)
    obj.location = (0.0, 0.0, 14.0 * metre)
    scene.collection.objects.link(obj)
    scene.camera = obj
    scene.world = bpy.data.worlds.new("Neutral studio")
    scene.world.use_nodes = True
    sky = scene.world.node_tree.nodes.get("Background")
    sky.inputs[0].default_value = (0.26, 0.28, 0.33, 1.0)
    sky.inputs[1].default_value = 0.25
    scene.view_settings.exposure = -0.65
    for i, (loc, energy, size, tint, yaw) in enumerate(
        (
            ((0.0, 1.6, 4.0), 1750 * rows / 2, 6.0, (1.0, 0.91, 0.79), -0.3),
            ((-0.9, -1.3, 3.5), 920 * rows / 2, 5.0, (0.72, 0.86, 1.0), 0.4),
            ((0.7, -0.6, -2.8), 320 * rows / 2, 4.2, (0.92, 0.91, 1.0), 0.1),
        )
    ):
        lamp = bpy.data.lights.new(f"Tilted softbox {i}", "AREA")
        lamp.energy, lamp.size, lamp.color = energy * metre**2 * 0.68, size * metre, tint
        light = bpy.data.objects.new(lamp.name, lamp)
        scene.collection.objects.link(light)
        light.location = [p * metre for p in loc]
        light.rotation_euler = ((math.pi if i == 2 else 0.0) + yaw, 0.17, 0.15)
    for o in scene.objects:
        if o.type in {"MESH", "FONT"}:
            o.location *= metre
            o.scale *= metre
    scene.render.engine = "CYCLES"
    scene.cycles.samples = config["samples"]
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.seed = 8011
    scene.cycles.device = "CPU"
    scene.render.resolution_x = cols * config["resolution"]
    scene.render.resolution_y = rows * config["resolution"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    return scene


def run(request_path):
    config = json.loads(request_path.read_bytes())
    root = request_path.parent
    records = config["records"]
    if config["source"]:
        bpy.ops.wm.open_mainfile(filepath=config["source"], load_ui=False, use_scripts=False)
    materials, graphs = zip(*(make_material(r) for r in records), strict=True)
    binding = None
    if config["source"]:
        binding = attach(materials[0], records[0], config["object_name"], config["slot"])
        scene = bpy.context.scene
    else:
        scene = arrange(records, materials, config)
    devices = []
    if config["render"] and config["backend"] == "metal":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "METAL"
        prefs.refresh_devices()
        for dev in prefs.devices:
            dev.use = dev.type == "METAL"
            if dev.use:
                devices.append(dev.name)
        if not devices:
            raise RuntimeError("No Cycles Metal device; no silent CPU fallback")
        scene.cycles.device = "GPU"
    if not config["source"]:
        if config["backend"] == "metal":
            scene.cycles.device = "GPU"
        scene.render.filepath = "//swatches.png"
    blend_path = root / "materials.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True, relative_remap=False)
    if config["render"]:
        scene.render.filepath = str(root / "swatches.png")
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError("Blender did not finish the material contact sheet")
    # Reopen now, not only check the in-memory scene.
    bpy.ops.wm.open_mainfile(filepath=str(blend_path), load_ui=False, use_scripts=False)
    for graph in graphs:
        mat = bpy.data.materials.get(graph["material"])
        if mat is None:
            raise RuntimeError(f"Material lost on save: {graph['id']}")
        node = mat.node_tree.nodes.get("Astrally optical stack")
        group = node.node_tree if node else None
        if group is None or group.name != graph["group"] or len(group.links) != graph["links"]:
            raise RuntimeError(f"Material graph did not reopen: {graph['id']}")
    if binding:
        obj = bpy.data.objects[binding["object"]]
        if obj.material_slots[binding["slot"]].material.name != binding["material"]:
            raise RuntimeError("Material binding did not survive scene reopen")
    manifest = dict(
        version="astrally.surface-material-evidence/1",
        blender=bpy.app.version_string,
        backend=config["backend"] if config["render"] else None,
        devices=devices if devices else ["CPU"] if config["render"] else [],
        render=bool(config["render"]),
        graphs=graphs,
        applied=binding,
        reopened=True,
    )
    with (root / "manifest.json").open("x", encoding="utf-8") as out:
        json.dump(manifest, out, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    run(Path(sys.argv[sys.argv.index("--") + 1]))
