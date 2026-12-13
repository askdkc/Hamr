"""Build one editable Blender world; render only requested shots on Cycles Metal."""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1] / "surface")]
from materials_blender import make_material  # noqa: E402
from motion import displacement, envelope  # noqa: E402


def point(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def link_material(label, settings):
    if "atlas" in settings:
        return make_material(settings["atlas"])[0]
    m = bpy.data.materials.new(label)
    m.use_nodes = True
    tree = m.node_tree
    nodes, links = tree.nodes, tree.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*settings["color"], 1)
    bsdf.inputs["Roughness"].default_value = settings["roughness"]
    bsdf.inputs["Metallic"].default_value = settings["metal"]
    if settings.get("albedo"):
        image = bpy.data.images.load(settings["albedo"], check_existing=False)
        image.colorspace_settings.name = "sRGB"
        image.pack()
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if settings["bump_mm"]:
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = settings["texture_scale"]
        coord = nodes.new("ShaderNodeTexCoord")
        links.new(coord.outputs["Object"], noise.inputs["Vector"])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Distance"].default_value = settings["bump_mm"] * 0.001
        links.new(noise.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def flutter_sheet(name, scene):
    # Quad grid, consistent image UVs and two editable deformations.
    nx, ny = 24, 12
    vertices = [(2 * i / nx - 1, 2 * j / ny - 1, 0) for j in range(ny + 1) for i in range(nx + 1)]
    faces = [
        (k, k + 1, k + nx + 2, k + nx + 1)
        for j in range(ny)
        for i in range(nx)
        if (k := j * (nx + 1) + i) >= 0
    ]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        x, y, _ = vertices[loop.vertex_index]
        uv.data[loop.index].uv = ((1 + x) * 0.5, (1 + y) * 0.5)
    for poly in mesh.polygons:
        poly.use_smooth = True
    ob = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    return ob


def animate_flutter(ob, row, world):
    ob.shape_key_add(name="Basis")
    keys = [ob.shape_key_add(name="Wind bow"), ob.shape_key_add(name="Wind ripple")]
    wind = world["wind"]
    # World wind projected to the sheet's normal. The top edge (local Y=1)
    # is fixed; deformation is progressively released toward the hem.
    local_normal = ob.rotation_euler.to_matrix() @ Vector((0, 0, 1))
    projection = local_normal.dot(Vector(wind["direction"]).normalized()) if wind else 0.0
    strength = row["wind"] * projection / row["scale"][2]
    for i, v in enumerate(ob.data.vertices):
        x, y, _ = v.co
        release = (0.5 * (1 - y)) ** 1.7
        keys[0].data[i].co.z = strength * release * (0.89 + 0.11 * math.cos(math.pi * x))
        keys[1].data[i].co.z = strength * release * 0.26 * math.sin(math.tau * x - 0.8 * y)
    for frame in range(world["end"]):
        a = envelope(wind, frame)
        keys[0].value = a
        keys[1].value = a * (0.5 + 0.5 * math.sin(math.tau * 2 * frame / world["fps"]))
        for key in keys:
            key.keyframe_insert(data_path="value", frame=frame + 1)


def object_for(obj, label, materials, scene, world):
    kind = obj["geometry"]
    if obj["wind_mode"] == "flutter":
        ob = flutter_sheet(label, scene)
    elif kind == "mesh":
        data = json.loads(Path(obj["mesh"]).read_bytes())
        mesh = bpy.data.meshes.new(label)
        mesh.from_pydata(data["vertices"], [], data["faces"])
        mesh.update()
        if mesh.validate():
            raise ValueError("Blender had to repair source mesh: " + label)
        if "uv" in data:
            uv = mesh.uv_layers.new(name="UVMap")
            for loop in mesh.loops:
                uv.data[loop.index].uv = data["uv"][loop.vertex_index]
        ob = bpy.data.objects.new(label, mesh)
        scene.collection.objects.link(ob)
    else:
        make = {
            "box": bpy.ops.mesh.primitive_cube_add,
            "sphere": bpy.ops.mesh.primitive_uv_sphere_add,
            "sheet": bpy.ops.mesh.primitive_plane_add,
        }
        make[kind]()
        ob = bpy.context.object
        ob.name = label
        if kind == "sphere":
            for p in ob.data.polygons:
                p.use_smooth = True
    ob.rotation_euler = [math.radians(a) for a in obj["rotation_degrees"]]
    ob.scale = obj["scale"]
    ob.data.materials.append(materials[obj["material"]])
    flutter = obj["wind_mode"] == "flutter"
    if flutter:
        animate_flutter(ob, obj, world)
    coupling = 0 if flutter else obj["wind"]
    pos = Vector(obj["position"])
    vel = Vector(obj["velocity_m_s"])
    for i in range(world["end"]) if coupling or vel.length_squared else (0,):
        ob.location = (
            pos + i / world["fps"] * vel + Vector(displacement(world["wind"], i, coupling))
        )
        if coupling or vel.length_squared:
            ob.keyframe_insert(data_path="location", frame=i + 1)
    return ob


def build(world, destination):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.unit_settings.system = "METRIC"
    s.world = bpy.data.worlds.new("Astrally shared atmosphere")
    s.world.use_nodes = True
    bg = s.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (*world["sky"], 1)
    bg.inputs[1].default_value = world["sky_power"]
    mats = {name: link_material(name, row) for name, row in world["materials"].items()}
    objs = {name: object_for(row, name, mats, s, world) for name, row in world["models"].items()}
    lamps = {}
    for name, row in world["lights"].items():
        d = bpy.data.lights.new(name, row["kind"].upper())
        d.color, d.energy = row["color"], row["power"]
        if row["kind"] == "area":
            d.shape, d.size = "DISK", row["size"]
        else:
            d.angle = math.radians(row["size"])
        ob = bpy.data.objects.new(name, d)
        ob.location = row["position"]
        point(ob, row["target"])
        s.collection.objects.link(ob)
        lamps[name] = ob
    for job in world["shots"]:
        c = job["camera_data"]
        cam_id = "Shot:" + job["id"]
        d = bpy.data.cameras.new(cam_id)
        d.lens = c["lens_mm"]
        ob = bpy.data.objects.new(cam_id, d)
        s.collection.objects.link(ob)
        a, b = Vector(c["position"]), Vector(c["position_end"] or c["position"])
        u, v = Vector(c["target"]), Vector(c["target_end"] or c["target"])
        d.dof.use_dof = c["f_stop"] > 0
        if d.dof.use_dof:
            d.dof.aperture_fstop = max(0.1, c["f_stop"])
        for f in range(job["start"], job["end"]):
            t = (f - job["start"]) / (job["end"] - job["start"] - 1)
            ob.location = a.lerp(b, t)
            target = u.lerp(v, t)
            point(ob, target)
            ob.keyframe_insert(data_path="location", frame=f + 1)
            ob.keyframe_insert(data_path="rotation_euler", frame=f + 1)
            if d.dof.use_dof:
                d.dof.focus_distance = (target - ob.location).length
                d.keyframe_insert(data_path="dof.focus_distance", frame=f + 1)
        s.timeline_markers.new(job["id"], frame=job["start"] + 1).camera = ob
        for collection, selected in ((objs, job["models"]), (lamps, job["lights"])):
            for name, item in collection.items():
                item.hide_render = name not in selected
                item.keyframe_insert(data_path="hide_render", frame=job["start"] + 1)
    s.frame_start, s.frame_end = 1, world["end"]
    s.render.fps = world["fps"]
    s.render.resolution_x, s.render.resolution_y = world["width"], world["height"]
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.view_settings.view_transform = "AgX"
    s.render.engine = "CYCLES"
    s.cycles.device = "GPU"
    s.cycles.samples = world["samples"]
    s.cycles.seed = world["seed"]
    s.cycles.use_animated_seed = False
    s.cycles.use_denoising = False
    s["astrally_world"] = world["world_key"]
    s.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(destination), compress=True)


def audit(world, scene):
    bpy.ops.wm.open_mainfile(filepath=str(scene), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    if s.get("astrally_world") != world["world_key"] or len(bpy.data.scenes) != 1:
        raise RuntimeError("save/reopen did not preserve a single world")
    geometry = {}
    for name, row in world["models"].items():
        o = s.objects[name]
        if o.type != "MESH" or not len(o.data.polygons) or not o.data.materials[0]:
            raise RuntimeError("reopened editable mesh/material is missing")
        if row["wind_mode"] == "flutter":
            keys = o.data.shape_keys
            if not keys or len(keys.key_blocks) != 3 or not keys.animation_data:
                raise RuntimeError("reopened sheet motion was lost")
            if any(
                any(abs(k.data[i].co.z) > 1e-8 for k in keys.key_blocks[1:])
                for i, v in enumerate(o.data.vertices)
                if v.co.y > 0.999
            ):
                raise RuntimeError("sheet pin moves relative to its mount")
        geometry[name] = {"faces": len(o.data.polygons), "material": o.data.materials[0].name}
    if not all(im.packed_file for im in bpy.data.images if im.source == "FILE"):
        raise RuntimeError("unpacked image in editable world")
    if {(m.name, m.frame, m.camera.name) for m in s.timeline_markers} != {
        (j["id"], j["start"] + 1, "Shot:" + j["id"]) for j in world["shots"]
    }:
        raise RuntimeError("reopened edit timeline differs")
    (scene.parent / "world-audit.json").write_text(
        json.dumps(
            {
                "one_scene": True,
                "reopened": True,
                "scene_name": s.name,
                "geometry": geometry,
                "packed_texture_count": sum(1 for im in bpy.data.images if im.packed_file),
                "timeline": [[j["id"], j["start"], j["end"]] for j in world["shots"]],
            },
            allow_nan=False,
        )
    )


def render(world, scene, jobs):
    bpy.ops.wm.open_mainfile(filepath=str(scene), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    if s.get("astrally_world") != world["world_key"] or s.cycles.device != "GPU":
        raise RuntimeError("reopened world is not bound to the requested Metal scene")
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.refresh_devices()
    devices = []
    for device in prefs.devices:
        device.use = device.type == "METAL"
        if device.use:
            devices.append(device.name)
    if not devices:
        raise RuntimeError("no Cycles Metal device; CPU fallback forbidden")
    for job, out in jobs:
        out = Path(out)
        samples = []
        for f in range(job["start"], job["end"]):
            s.frame_set(f + 1)
            if s.camera != s.objects.get("Shot:" + job["id"]):
                raise RuntimeError("shot camera differs from the absolute timeline")
            deps = bpy.context.evaluated_depsgraph_get()
            sample = {
                "frame": f,
                "wind": envelope(world["wind"] if job["wind_active"] else None, f),
                "camera": list(s.camera.matrix_world.translation),
                "positions": {
                    name: list(s.objects[name].evaluated_get(deps).matrix_world.translation)
                    for name in job["models"]
                },
            }
            for names, type_ in ((job["models"], "MESH"), (job["lights"], "LIGHT")):
                visible = {o.name for o in s.objects if o.type == type_ and not o.hide_render}
                if visible != set(names):
                    raise RuntimeError("evaluated visible recipe differs from shot exclusions")
            sample["flutter"] = {
                name: [float(key.value) for key in s.objects[name].data.shape_keys.key_blocks[1:]]
                for name in job["models"]
                if world["models"][name]["wind_mode"] == "flutter"
            }
            samples.append(sample)
            s.render.filepath = str(out / f"{f - job['start']:06d}.png")
            if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                raise RuntimeError("Metal render cancelled")
        (out / "device.json").write_text(
            json.dumps(
                {
                    "device": devices,
                    "engine": "CYCLES_METAL",
                    "shot": job["id"],
                    "samples": samples,
                },
                allow_nan=False,
            )
        )


if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[-1]).read_text())
    path = Path(spec["scene"])
    if spec["build"]:
        build(spec["world"], path)
        audit(spec["world"], path)
    if spec["jobs"]:
        render(spec["world"], path, spec["jobs"])
