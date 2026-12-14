"""Assembly worker for editable costume mesh packets. Optional rendering is Metal only."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
from materials_blender import make_material


def surface(name, row, materials):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(row["vertices"], [], row["faces"])
    mesh.update()
    if mesh.validate(verbose=True):
        raise ValueError("Blender had to repair input topology: " + name)
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(ob)
    uv = mesh.uv_layers.new(name="GarmentPanel")
    for poly, uvs in zip(mesh.polygons, row["uvs"], strict=True):
        poly.use_smooth = True
        for i, p in zip(poly.loop_indices, uvs, strict=True):
            uv.data[i].uv = p
    if row.get("material"):
        mesh.materials.append(materials[row["material"]])
    return ob


def rig(ir):
    data = bpy.data.armatures.new("Costume fitting skeleton")
    ob = bpy.data.objects.new("Costume rig", data)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for name, (hd, tl) in ir["bones"].items():
        b = data.edit_bones.new(name)
        b.head, b.tail = hd, tl
    for b in data.edit_bones:
        host = b.name.split(".")[0]
        top = "upper_arm" if host == "forearm" else "thigh" if host == "shin" else ""
        p = top + "." + b.name.split(".")[1] if top else "torso"
        if b.name != "torso":
            b.parent = data.edit_bones[p]
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.select_set(False)
    ob.show_in_front = True
    return ob


def rigid_owners(row, skeleton, vertex_count):
    owners = []
    for span in row["bone_spans"]:
        start, stop, bone = span["start_vertex"], span["stop_vertex"], span["bone"]
        if (
            start != len(owners)
            or not start < stop <= vertex_count
            or bone not in skeleton.data.bones
        ):
            raise ValueError("Invalid rigid armor bone span: " + row["id"])
        owners.extend([bone] * (stop - start))
    if len(owners) != vertex_count:
        raise ValueError("Rigid armor bones do not cover every vertex: " + row["id"])
    return owners


def bind_rigid(obj, row, skeleton):
    groups = {}
    for i, bone in enumerate(rigid_owners(row, skeleton, len(obj.data.vertices))):
        groups.setdefault(bone, []).append(i)
    for bone, ids in groups.items():
        obj.vertex_groups.new(name=bone).add(ids, 1.0, "REPLACE")
    mod = obj.modifiers.new("Decorative rigid bone attachment", "ARMATURE")
    mod.object = skeleton
    mod.use_vertex_groups = True
    mod.use_bone_envelopes = False


def light(kind, name, loc, power, size, color, target):
    data = bpy.data.lights.new(name, kind)
    lamp = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(lamp)
    lamp.location = loc
    lamp.rotation_euler = (Vector(target) - lamp.location).to_track_quat("-Z", "Y").to_euler()
    data.energy = power
    data.color = color
    if kind == "AREA":
        data.shape = "DISK"
        data.size = size


def simple(name, color, rough=0.56):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    m.use_nodes = True
    bs = m.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = m.diffuse_color
    bs.inputs["Roughness"].default_value = rough
    return m


def place(camera, h, yaw):
    a = math.radians(yaw)
    camera.location = (2.85 * math.sin(a), -2.85 * math.cos(a), 0.60 * h)
    camera.rotation_euler = (
        (Vector((0.0, 0.0, 0.504 * h)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    )


def metal(scene):
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.refresh_devices()
    devices = []
    for d in prefs.devices:
        d.use = d.type == "METAL"
        if d.use:
            devices.append(d.name)
    if not devices:
        raise RuntimeError("No Cycles Metal device; CPU is forbidden")
    scene.cycles.device = "GPU"
    return devices


def main(path):
    root = path.parent
    ir = json.loads((root / "garment.json").read_bytes())
    request = json.loads(path.read_bytes())
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    materials = {
        r["id"]: make_material({**r, "uv_map": "GarmentPanel"})[0] for r in request["materials"]
    }
    s = bpy.context.scene
    s.unit_settings.system = "METRIC"
    s.unit_settings.scale_length = 1.0
    armor = rig(ir)
    pxy = surface("Analytic fit proxy", ir["proxy"], materials)
    pxy.data.materials.append(simple("Warm grey mannequin", (0.31, 0.267, 0.254), 0.74))
    pxy["not_a_reference_scan"] = True
    for row in ir["pieces"]:
        o = surface(row["name"], row, materials)
        o["astrally_id"] = row["id"]
        o["catalog_template"] = ir["template"]
        o["layer"] = row["layer"]
        if row["binding"] == "rigid":
            bind_rigid(o, row, armor)
        th = o.modifiers.new("Visible panel edge thickness", "SOLIDIFY")
        th.thickness = row["thickness_m"]
        th.offset = 0.0
        if row["bevel_m"] > 0:
            bevel = o.modifiers.new("Decorative bevel", "BEVEL")
            bevel.width = row["bevel_m"]
            bevel.segments = 2
    h = ir["fit"]["height_m"]
    bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, 0.002))
    bpy.context.object.data.materials.append(simple("Stage", (0.051, 0.065, 0.090), 0.76))
    key = (0, 0, 0.57 * h)
    light("AREA", "Softbox", (-2.1, -2.8, 2.65), 300, 2.1, (1.0, 0.88, 0.76), key)
    light("AREA", "Soft fill", (1.4, -1.5, 1.3), 145, 1.3, (0.67, 0.78, 1.0), key)
    light("AREA", "Rim", (1.2, 1.2, 2.3), 250, 1.3, (0.82, 0.9, 1.0), key)
    camdata = bpy.data.cameras.new("Costume inspection")
    camdata.type = "ORTHO"
    camdata.ortho_scale = h * 1.12
    camera = bpy.data.objects.new("Costume camera", camdata)
    bpy.context.collection.objects.link(camera)
    s.camera = camera
    place(camera, h, request["angles"][0])
    s.render.resolution_x = request["pixels"]
    s.render.resolution_y = round(request["pixels"] * 1.25)
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.world.use_nodes = True
    s.world.node_tree.nodes.get("Background").inputs[0].default_value = (0.14, 0.183, 0.25, 1)
    s.world.node_tree.nodes.get("Background").inputs[1].default_value = 0.25
    s.view_settings.view_transform = "AgX"
    s.render.film_transparent = False
    saved = root / "costume.blend"
    devices = metal(s) if request["render"] else []
    if request["render"]:
        s.cycles.samples = 24
        s.cycles.use_denoising = False
    bpy.ops.wm.save_as_mainfile(filepath=str(saved), compress=True)
    frames = []
    if request["render"]:
        for idx, angle in enumerate(request["angles"]):
            place(camera, h, angle)
            file = root / f"view-{idx:02d}.png"
            s.render.filepath = str(file)
            if bpy.ops.render.render(write_still=True) != {"FINISHED"} or not file.exists():
                raise RuntimeError("Cycles Metal did not finish the requested view")
            frames.append(
                {
                    "file": file.name,
                    "yaw": angle,
                    "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                }
            )
    bpy.ops.wm.open_mainfile(filepath=str(saved), load_ui=False, use_scripts=False)
    checks = []
    for p in ir["pieces"]:
        o = bpy.context.scene.objects.get(p["name"])
        if (
            o is None
            or o.get("astrally_id") != p["id"]
            or o.data.materials[0].name != f"Astrally::{p['material']}"
            or len(o.data.polygons) != len(p["faces"])
            or len(o.data.vertices) != len(p["vertices"])
        ):
            raise ValueError("Saved editable garment does not match the mesh packet: " + p["id"])
        if p["binding"] == "rigid":
            armature = bpy.context.scene.objects["Costume rig"]
            owners = rigid_owners(p, armature, len(o.data.vertices))
            modifier = o.modifiers.get("Decorative rigid bone attachment")
            valid = (
                modifier is not None and modifier.type == "ARMATURE" and modifier.object == armature
            )
            for v, bone in zip(o.data.vertices, owners, strict=True):
                if (
                    len(v.groups) != 1
                    or v.groups[0].weight != 1.0
                    or o.vertex_groups[v.groups[0].group].name != bone
                ):
                    valid = False
                    break
            if not valid:
                raise ValueError("Incorrect saved rigid bone assignment: " + p["id"])
        checks.append(
            {
                "id": p["id"],
                "vertices": len(o.data.vertices),
                "polygons": len(o.data.polygons),
                "material": o.data.materials[0].name,
                "bone_groups": [g.name for g in o.vertex_groups],
            }
        )
    with (root / "evidence.json").open("x", encoding="utf-8") as out:
        json.dump(
            {
                "blender": bpy.app.version_string,
                "metal_devices": devices,
                "reopened": True,
                "verified_pieces": checks,
                "frames": frames,
            },
            out,
            indent=2,
        )


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]))
