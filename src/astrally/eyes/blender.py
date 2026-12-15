"""Internal Blender data worker. No external scripts, drivers or image assets."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np


def create(root):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    spec = json.loads((root / "intent.json").read_text())
    scene = json.loads((root / "scene.json").read_text())
    data = np.load(root / "keys.npz", allow_pickle=False)
    points = data["points"] * [1, -1, 1]
    sc = bpy.context.scene
    materials = []
    for name, value in spec["palette"].items():
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        light = nt.nodes.new("ShaderNodeEmission")
        rgb = np.frombuffer(bytes.fromhex(value), dtype=np.uint8) / 255
        rgba = [*(np.where(rgb > 0.04045, ((rgb + 0.055) / 1.055) ** 2.4, rgb / 12.92)), 1]
        mat.diffuse_color = rgba
        light.inputs["Color"].default_value = rgba
        nt.links.new(light.outputs[0], nt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
        materials.append(mat)
    # Each strip owns its vertices. Split at those seams without welding the
    # independently animated iris, globe and lid into a single object.
    groups = {"backdrop": [("base", 0, 4)]}
    for group, start, stop in scene["groups"]:
        side, name = group.split(".")
        if name in ("white", "shadow"):
            layer = "globe"
        elif name in ("rim", "iris", "pool", "light", "pupil", "glint"):
            layer = "iris"
        else:
            layer = "lashes"
        groups.setdefault(f"{side}.{layer}", []).append((group, start, stop))
    faces = data["faces"]
    for label, regions in groups.items():
        indices = np.concatenate([np.arange(a, b) for _, a, b in regions])
        local = np.full(points.shape[1], -1, dtype=int)
        local[indices] = np.arange(len(indices))
        selected = local[faces[:, 0]] >= 0
        mesh = bpy.data.meshes.new(label)
        mesh.from_pydata(points[0, indices].tolist(), [], local[faces[selected]].tolist())
        actor = bpy.data.objects.new(label, mesh)
        sc.collection.objects.link(actor)
        for mat in materials:
            mesh.materials.append(mat)
        mesh.polygons.foreach_set("material_index", data["materials"][selected].astype(np.int32))
        if label == "backdrop":
            continue
        for group, start, stop in regions:
            vg = actor.vertex_groups.get(group) or actor.vertex_groups.new(name=group)
            vg.add(local[start:stop].tolist(), 1.0, "REPLACE")
        actor.shape_key_add(name="Open")
        for value, locations in zip(data["samples"][1:], points[1:], strict=True):
            blink, x, y = value
            key = actor.shape_key_add(
                name=f"Blink {blink:.4f} gaze {x:.4f} {y:.4f}", from_mix=False
            )
            key.data.foreach_set("co", locations[indices].astype(np.float32).ravel())
            for frame, weight in enumerate(spec["blink"], 1):
                key.value = float(np.array_equal(value, [weight, *spec["gaze"][frame - 1]]))
                key.keyframe_insert(data_path="value", frame=frame)
        actor["eye_templates"] = json.dumps(spec["ids"])
    cam = bpy.data.cameras.new("Front")
    cam.type = "ORTHO"
    cam.ortho_scale = scene["height"] * scene["size"][0] / scene["size"][1]
    sc.camera = bpy.data.objects.new(cam.name, cam)
    sc.collection.objects.link(sc.camera)
    sc.camera.location = (0, 0, 6)
    sc.render.resolution_x, sc.render.resolution_y = scene["size"]
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "Standard"
    sc.render.fps = 12
    sc.frame_start = 1
    sc.frame_end = len(spec["blink"])
    sc.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "eyes.blend"))


if __name__ == "__main__":
    create(Path(sys.argv[sys.argv.index("--") + 1]))
