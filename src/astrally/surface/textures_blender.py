"""Trusted Blender worker for the surface texture-set consumer."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from materials_blender import Graph, attach, make_material  # noqa: E402


def pin(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def texture_branch(mat, job):
    instance = mat.node_tree.nodes.get("Astrally optical stack")
    instance.node_tree = instance.node_tree.copy()
    group = instance.node_tree
    g = Graph(group)
    substrate = group.nodes["Surface substrate"]
    uv = g.node("ShaderNodeUVMap", "Pinned texture UV")
    uv.uv_map = job["recipe"]["uv_map"]
    maps = {}
    for kind, ref in job["textures"]["maps"].items():
        if pin(ref["path"]) != ref["sha256"]:
            raise ValueError(f"stale {kind} texture")
        image = bpy.data.images.load(ref["path"], check_existing=False)
        image.name = f"Astrally UV {kind} [{ref['sha256'][:12]}]"
        image.colorspace_settings.name = ref["intent"]
        image.pack()
        image["astrally_sha256"] = ref["sha256"]
        node = g.node("ShaderNodeTexImage", f"Astrally map: {kind}")
        node.image = image
        node.interpolation = "Linear"
        node.extension = "REPEAT"
        g.put(node.inputs["Vector"], uv.outputs["UV"])
        maps[kind] = node.outputs["Color"]
    if "base_color" in maps:
        pigment = group.nodes["Editable linear pigment"].outputs["Base Color"]
        for link in list(pigment.links):
            socket = link.to_socket
            group.links.remove(link)
            g.put(socket, maps["base_color"])
    for kind, socket in (
        ("roughness", "Roughness"),
        ("metallic", "Metallic"),
        ("sheen", "Sheen Weight"),
        ("opacity", "Alpha"),
        ("transmission", "Transmission Weight"),
    ):
        if kind in maps:
            g.put(substrate.inputs[socket], maps[kind])

    def modulate(name, signal, amount):
        socket = substrate.inputs[name]
        initial = socket.links[0].from_socket if socket.is_linked else socket.default_value
        g.put(socket, g.math("MINIMUM", g.add(initial, g.mul(signal, amount)), 1.0))

    if "direction" in maps:
        # Single-channel orientation in turns, measured relative to the UV tangent.
        tangent = substrate.inputs["Tangent"]
        if not tangent.is_linked:
            direction = g.node("ShaderNodeTangent", "Pattern grain")
            direction.direction_type = "UV_MAP"
            direction.uv_map = uv.uv_map
            g.put(tangent, direction.outputs[0])
        g.put(substrate.inputs["Anisotropic Rotation"], maps["direction"])
    if "fuzz_density" in maps:
        weight = substrate.inputs["Sheen Weight"]
        original = weight.links[0].from_socket if weight.is_linked else weight.default_value
        g.put(weight, g.mul(original, maps["fuzz_density"]))
    if "wear" in maps:
        modulate("Roughness", maps["wear"], 0.25)
    if "strain" in maps:
        name = (
            "Anisotropic IOR Level"
            if "Anisotropic IOR Level" in substrate.inputs
            else "Anisotropic"
        )
        modulate(name, maps["strain"], 0.2)
    if "thread_mask" in maps:
        g.put(group.nodes["Pattern-controlled backing / thread"].inputs[0], maps["thread_mask"])
    normal_input = substrate.inputs["Normal"]
    previous = normal_input.links[0].from_socket if normal_input.is_linked else None
    uses_bump = previous is not None and previous.node.type == "BUMP"
    if "normal" in maps:
        color = maps["normal"]
        if job["textures"]["normal_y"] == "directx":
            sep = g.node("ShaderNodeSeparateColor", "Read DirectX normal")
            combine = g.node("ShaderNodeCombineColor", "Convert to OpenGL tangent Y")
            g.put(sep.inputs[0], color)
            for name in ("Red", "Blue"):
                g.put(combine.inputs[name], sep.outputs[name])
            g.put(combine.inputs["Green"], g.math("SUBTRACT", 1.0, sep.outputs["Green"]))
            color = combine.outputs[0]
        norm = g.node("ShaderNodeNormalMap", "Tangent-space normal")
        norm.uv_map = uv.uv_map
        norm.inputs["Strength"].default_value = job["textures"]["normal_strength"]
        g.put(norm.inputs["Color"], color)
        if uses_bump:
            g.put(previous.node.inputs["Normal"], norm.outputs[0])
        else:
            previous = norm.outputs[0]
    if "height" in maps:
        relief = g.node("ShaderNodeBump", "Mapped surface height (mm)")
        relief.inputs["Distance"].default_value = job["textures"]["height_mm"] * 0.001
        relief.inputs["Strength"].default_value = 1.0
        g.put(relief.inputs["Height"], maps["height"])
        if previous is not None:
            g.put(relief.inputs["Normal"], previous)
        previous = relief.outputs[0]
    if previous is not None:
        g.put(normal_input, previous)
        g.put(substrate.inputs["Coat Normal"], previous)
        yarn = group.nodes.get("Raised brocade metallic thread")
        if yarn:
            g.put(yarn.inputs["Normal"], previous)
    return group


def uv_check(obj, slot, name):
    mesh = obj.data
    layer = mesh.uv_layers.get(name)
    loops = [loop for f in mesh.polygons if f.material_index == slot for loop in f.loop_indices]
    if layer is None or not loops:
        raise ValueError("the mesh needs the named UV map on the selected material slot")
    coords = [layer.data[i].uv for i in loops]
    if not all(math.isfinite(v) for uv in coords for v in uv) or (
        max(v.x for v in coords) == min(v.x for v in coords)
        or max(v.y for v in coords) == min(v.y for v in coords)
    ):
        raise ValueError("degenerate or nonfinite UV mapping")
    mesh.calc_loop_triangles()
    for tri in mesh.loop_triangles:
        if mesh.polygons[tri.polygon_index].material_index != slot:
            continue
        a, b, c = (layer.data[i].uv for i in tri.loops)
        ux, uy = b - a
        vx, vy = c - a
        if abs(ux * vy - uy * vx) > 1e-12:
            return len(loops)
    raise ValueError("the selected texture UVs have zero area")


def run(jobfile):
    job = json.loads(jobfile.read_bytes())
    root = jobfile.parent
    if pin(job["scene"]) != job["scene_sha256"]:
        raise ValueError("source scene changed")
    bpy.ops.wm.open_mainfile(filepath=job["scene"], load_ui=False, use_scripts=False)
    obj = bpy.data.objects.get(job["object"])
    if obj is None or obj.type != "MESH":
        raise ValueError("only existing mesh objects can receive this texture set")
    n = uv_check(obj, job["slot"], job["recipe"]["uv_map"])
    # Isolate the new graph and target assignment; the other mesh/material users stay unchanged.
    recipe = dict(
        job["recipe"], id="uv_" + job["recipe"]["id"] + "_" + job["texture_set_sha256"][:12]
    )
    mat, _ = make_material(recipe)
    group = texture_branch(mat, job)
    binding = attach(mat, recipe, obj.name, job["slot"])
    scene = bpy.context.scene
    devices = []
    if job["render"]:
        if scene.camera is None:
            raise ValueError("an authored active camera is required")
        scene.render.engine = "CYCLES"
        preferences = bpy.context.preferences.addons["cycles"].preferences
        preferences.compute_device_type = "METAL"
        preferences.refresh_devices()
        for d in preferences.devices:
            d.use = d.type == "METAL"
            if d.use:
                devices.append(d.name)
        if not devices:
            raise RuntimeError("Metal unavailable; no CPU fallback")
        scene.cycles.device = "GPU"
        scene.cycles.samples = job["samples"]
        scene.cycles.use_adaptive_sampling = False
        scene.cycles.use_denoising = False
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = "//textured.png"
        scene.render.use_compositing = False
        scene.render.use_sequencer = False
    target = root / "textured.blend"
    saved_group = group.name
    bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True, relative_remap=False)
    if job["render"]:
        scene.render.filepath = str(root / "textured.png")
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError("GPU texture proof did not finish")
    bpy.ops.wm.open_mainfile(filepath=str(target), load_ui=False, use_scripts=False)
    restored = bpy.data.objects[binding["object"]].material_slots[binding["slot"]].material
    if restored.name != binding["material"]:
        raise ValueError("material binding did not survive file reopen")
    reload_group = restored.node_tree.nodes["Astrally optical stack"].node_tree
    assert reload_group.name == saved_group
    for kind, ref in job["textures"]["maps"].items():
        image = reload_group.nodes[f"Astrally map: {kind}"].image
        if (
            image.packed_file is None
            or image.get("astrally_sha256") != ref["sha256"]
            or image.colorspace_settings.name != ref["intent"]
        ):
            raise ValueError(f"texture {kind} missing, unpinned or wrong color space after save")
    evidence = {
        "version": "astrally.surface-textured/1",
        "binding": binding,
        "uv": job["recipe"]["uv_map"],
        "uv_loops": n,
        "source_sha256": job["scene_sha256"],
        "texture_set_sha256": job["texture_set_sha256"],
        "channels": {
            k: {"sha256": v["sha256"], "intent": v["intent"], "size": v["size"]}
            for k, v in job["textures"]["maps"].items()
        },
        "reopened": True,
        "devices": devices,
        "backend": "cycles-metal" if job["render"] else None,
    }
    (root / "manifest.json").write_text(json.dumps(evidence, indent=2) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
