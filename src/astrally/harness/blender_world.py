"""Build one editable Blender world; render only requested shots on Cycles Metal."""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from cycles_device import require_metal  # noqa: E402

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1] / "surface")]
from materials_blender import make_material  # noqa: E402
from motion import camera_sample, displacement, envelope  # noqa: E402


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
    bsdf.inputs["Coat Weight"].default_value = settings["coat"]
    bsdf.inputs["Transmission Weight"].default_value = settings["transmission"]
    if settings["emission"]:
        bsdf.inputs["Emission Color"].default_value = (*settings["color"], 1)
        bsdf.inputs["Emission Strength"].default_value = settings["emission"]
    if grain := settings.get("mineral"):
        # Generated coordinates keep the pigment attached to a moving solid.
        coord = nodes.new("ShaderNodeTexCoord")
        coord.location = (-990, 260)
        stone = nodes.new("ShaderNodeTexNoise")
        stone.location = (-770, 260)
        stone.label = "Mineral grain"
        stone.inputs["Scale"].default_value = grain["scale"]
        stone.inputs["Detail"].default_value = 6.0
        stone.inputs["Roughness"].default_value = 0.61
        stone.inputs["Distortion"].default_value = grain["turbulence"]
        links.new(coord.outputs["Generated"], stone.inputs["Vector"])
        pigment = nodes.new("ShaderNodeValToRGB")
        pigment.location = (-510, 250)
        pigment.label = "Inlaid colour"
        ramp = pigment.color_ramp
        ramp.interpolation = "EASE"
        ramp.elements[0].position = 0.33
        ramp.elements[0].color = (*grain["shade"], 1)
        ramp.elements[1].position = 0.67
        ramp.elements[1].color = (*settings["color"], 1)
        for x, colour in (
            (0.463, settings["color"]),
            (0.485, grain["vein"]),
            (0.538, grain["shade"]),
        ):
            ramp.elements.new(x).color = (*colour, 1)
        links.new(stone.outputs["Fac"], pigment.inputs["Fac"])
        links.new(pigment.outputs["Color"], bsdf.inputs["Base Color"])
        if settings["emission"]:
            links.new(pigment.outputs["Color"], bsdf.inputs["Emission Color"])
    if settings.get("albedo"):
        image = bpy.data.images.load(settings["albedo"], check_existing=False)
        image.colorspace_settings.name = "sRGB"
        image.pack()
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        if settings["emission"]:
            links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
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
    ob = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    return ob


def rotation(row, seconds):
    """Keep unwrapped XYZ turns on the world clock, including across cuts."""
    return Euler(
        tuple(
            math.radians(a + seconds * speed)
            for a, speed in zip(row["rotation_degrees"], row["spin_degrees_s"], strict=True)
        )
    )


def animate_flutter(ob, row, world):
    ob.shape_key_add(name="Basis")
    keys = [ob.shape_key_add(name="Wind bow"), ob.shape_key_add(name="Wind ripple")]
    wind = world["wind"]
    # World wind projected to the sheet's normal. The top edge (local Y=1)
    # is fixed; deformation is progressively released toward the hem.
    normal = Vector((0, 0, 1))
    direction = Vector(wind["direction"]).normalized() if wind else Vector((0, 0, 0))
    spinning = any(row["spin_degrees_s"])
    projection = 1.0 if spinning else direction.dot(ob.rotation_euler.to_matrix() @ normal)
    strength = row["wind"] * projection / row["scale"][2]
    if spinning:
        for key in keys:
            key.slider_min = -1  # A turning sheet can catch wind on either face.
    for i, v in enumerate(ob.data.vertices):
        x, y, _ = v.co
        release = (0.5 * (1 - y)) ** 1.7
        keys[0].data[i].co.z = strength * release * (0.89 + 0.11 * math.cos(math.pi * x))
        keys[1].data[i].co.z = strength * release * 0.26 * math.sin(math.tau * x - 0.8 * y)
    for frame in range(world["end"]):
        a = envelope(wind, frame)
        if spinning:
            a *= direction.dot(rotation(row, frame / world["fps"]).to_matrix() @ normal)
        keys[0].value = a
        keys[1].value = a * (0.5 + 0.5 * math.sin(math.tau * 2 * frame / world["fps"]))
        for key in keys:
            key.keyframe_insert(data_path="value", frame=frame + 1)


def bevel(ob, row):
    """Make a physically uniform offset even on thin, nonuniformly scaled models."""
    if not row["bevel_mm"]:
        ob.scale = row["scale"]
        return
    # Blender measures bevel width in mesh coordinates. Bake only the scale,
    # including any flutter keys, and leave the bevel editable in metres.
    mesh = ob.data
    edge = ob.modifiers.new("Edge highlights", "BEVEL")
    edge.width = row["bevel_mm"] * 0.001
    edge.segments = 4
    edge.use_clamp_overlap = True
    if row["geometry"] == "sheet":
        # A single open surface has no dihedral angle. Round just its corners.
        group = ob.vertex_groups.new(name="Corners")
        corners = [v.index for v in mesh.vertices if abs(v.co.x) == abs(v.co.y) == 1]
        group.add(corners, 1.0, "REPLACE")
        edge.affect = "VERTICES"
        edge.limit_method = "VGROUP"
        edge.vertex_group = group.name
    else:
        edge.limit_method = "ANGLE"
        edge.harden_normals = True
    mesh.transform(Matrix.Diagonal((*row["scale"], 1.0)), shape_keys=True)
    mesh.update()


def bind_optics(mesh, tree, shader, pigment, rows):
    nodes, links = tree.nodes, tree.links
    channels = ("Roughness", "Metallic", "Subsurface Weight", "Toon")
    for i, name in enumerate(channels):
        attr = mesh.attributes.new("Surface " + name, "FLOAT", "POINT")
        attr.data.foreach_set("value", [row[i] / 255 for row in rows])
        node = nodes.new("ShaderNodeAttribute")
        node.attribute_name = attr.name
        node.location = (-540, 60 - i * 210)
        if i < 3:
            links.new(node.outputs["Fac"], shader.inputs[name])
        else:
            toon_mix = node.outputs["Fac"]
    shader.inputs["Subsurface Scale"].default_value = .001
    if any(row[3] for row in rows):
        toon = nodes.new("ShaderNodeBsdfToon")
        toon.location = (0, -580)
        toon.inputs["Size"].default_value = .82
        toon.inputs["Smooth"].default_value = .055
        links.new(pigment, toon.inputs["Color"])
        mix = nodes.new("ShaderNodeMixShader")
        mix.location = (350, 0)
        links.new(toon_mix, mix.inputs[0])
        links.new(shader.outputs[0], mix.inputs[1])
        links.new(toon.outputs[0], mix.inputs[2])
        output = next(n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
        output.location = (600, 0)
        links.new(mix.outputs[0], output.inputs["Surface"])


def scene_object(obj, label, scene):
    """Parent imported roots without rewriting authored joints, actions or materials."""
    before = set(scene.objects)
    actions = set(bpy.data.actions)
    result = bpy.ops.import_scene.gltf(
        filepath=obj["mesh"], import_pack_images=True, disable_bone_shape=True
    )
    children = [o for o in scene.objects if o not in before]
    if "FINISHED" not in result or not any(o.type == "MESH" for o in children):
        raise ValueError("No scene geometry for " + label)
    # glTF t=0 imports at Blender frame 0. World frame 0 is Blender frame 1.
    for action in set(bpy.data.actions) - actions:
        if hasattr(action, "layers"):
            curves = (curve for layer in action.layers for strip in layer.strips
                      for bag in strip.channelbags for curve in bag.fcurves)
        else:
            curves = action.fcurves
        for curve in curves:
            for key in curve.keyframe_points:
                key.co.x += 1
                key.handle_left.x += 1
                key.handle_right.x += 1
            curve.update()
    root = bpy.data.objects.new("Scene root", None)
    scene.collection.objects.link(root)
    for item in children:
        if item.type not in {"MESH", "EMPTY", "ARMATURE"}:
            raise ValueError("Unexpected object in scene: " + item.type)
        item.name = "~" + label + "/" + item.name
        if not item.parent:
            item.parent = root
    root.name = label
    root.scale = obj["scale"]
    return root


def object_for(obj, label, materials, scene, world):
    kind = obj["geometry"]
    if kind == "scene":
        ob = scene_object(obj, label, scene)
    elif obj["wind_mode"] == "flutter":
        ob = flutter_sheet(label, scene)
    elif kind == "mesh" or "sculta" in obj:
        data = obj.get("sculta") or json.loads(Path(obj["mesh"]).read_bytes())
        mesh = bpy.data.meshes.new(label)
        mesh.from_pydata(data["vertices"], [], data["faces"])
        mesh.update()
        if mesh.validate():
            raise ValueError("Blender had to repair source mesh: " + label)
        if "uv" in data or "corner_uv" in data:
            uv = mesh.uv_layers.new(name="UVMap")
            for loop in mesh.loops:
                uv.data[loop.index].uv = (
                    data["corner_uv"][loop.index]
                    if "corner_uv" in data
                    else data["uv"][loop.vertex_index]
                )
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
    ob.rotation_euler = rotation(obj, 0)
    flutter = obj["wind_mode"] == "flutter"
    if kind != "scene":
        for p in ob.data.polygons:
            p.use_smooth = obj["smooth"]
        material = materials[obj["material"]]
        if kind == "mesh" and obj["wind_mode"] != "flutter" and "colors_srgb" in data:
            attribute = mesh.color_attributes.new(
                name="Reconstruction", type="BYTE_COLOR", domain="POINT"
            )
            for point, rgb in zip(attribute.data, data["colors_srgb"], strict=True):
                point.color_srgb = (*(c / 255 for c in rgb), 1.0)
            material = material.copy()
            tree = material.node_tree
            shader = tree.nodes.get("Principled BSDF")
            if shader and not shader.inputs["Base Color"].is_linked:
                vertex = tree.nodes.new("ShaderNodeVertexColor")
                vertex.layer_name = attribute.name
                tree.links.new(vertex.outputs["Color"], shader.inputs["Base Color"])
                vertex.location = (-540, 300)
            if shader and "optics_rgba" in data:
                pigment = shader.inputs["Base Color"].links[0].from_socket
                bind_optics(mesh, tree, shader, pigment, data["optics_rgba"])
        ob.data.materials.append(material)
        if flutter:
            animate_flutter(ob, obj, world)
        bevel(ob, obj)
    coupling = 0 if flutter else obj["wind"]
    pos = Vector(obj["position"])
    vel = Vector(obj["velocity_m_s"])
    ob.location = pos
    moving = coupling or vel.length_squared
    spinning = any(obj["spin_degrees_s"])
    for i in range(world["end"] if moving or spinning else 0):
        t = i / world["fps"]
        if moving:
            ob.location = pos + t * vel + Vector(displacement(world["wind"], i, coupling))
            ob.keyframe_insert(data_path="location", frame=i + 1)
        if spinning:
            ob.rotation_euler = rotation(obj, t)
            ob.keyframe_insert(data_path="rotation_euler", frame=i + 1)
    return ob


def finish_scene(scene, finish):
    """Grade the scene after rendering. Bloom is an optional scene-linear effect."""
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = finish["exposure"]
    if finish["contrast"]:
        scene.view_settings.look = "AgX - Medium High Contrast"
    scene.cycles.use_denoising = finish["denoise"]
    if not finish["bloom"]:
        return
    scene.render.use_compositing = True
    scene.render.compositor_device = "GPU"
    tree = bpy.data.node_groups.new("Highlight diffusion", "CompositorNodeTree")
    scene.compositor_effects.new("Bloom").node_group = tree
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    layers = tree.nodes.new("CompositorNodeRLayers")
    glow = tree.nodes.new("CompositorNodeGlare")
    glow.location = (300, 0)
    glow.inputs["Type"].default_value = "Bloom"
    glow.inputs["Threshold"].default_value = 1.2
    glow.inputs["Smoothness"].default_value = 0.25
    glow.inputs["Strength"].default_value = 0.35 * finish["bloom"]
    glow.inputs["Size"].default_value = 0.12
    result = tree.nodes.new("NodeGroupOutput")
    result.location = (600, 0)
    tree.links.new(layers.outputs["Image"], glow.inputs["Image"])
    tree.links.new(glow.outputs["Image"], result.inputs["Image"])


def build(world, destination):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.unit_settings.system = "METRIC"
    s.render.fps = world["fps"]  # glTF converts animation seconds on import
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
        d.dof.use_dof = c["f_stop"] > 0
        if d.dof.use_dof:
            d.dof.aperture_fstop = max(0.1, c["f_stop"])
        for f in range(job["start"], job["end"]):
            pose = camera_sample(c, job["start"], job["end"], f)
            ob.location = pose["position"]
            direction = Vector(pose["target"]) - ob.location
            # Keep equivalent Euler angles continuous when a pan crosses +/-180 degrees.
            ob.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler(
                "XYZ", ob.rotation_euler
            )
            ob.keyframe_insert(data_path="location", frame=f + 1)
            ob.keyframe_insert(data_path="rotation_euler", frame=f + 1)
            if c.get("end_lens_mm") is not None:
                d.lens = pose["lens_mm"]
                d.keyframe_insert(data_path="lens", frame=f + 1)
            if d.dof.use_dof:
                d.dof.focus_distance = pose["focus_m"]
                d.keyframe_insert(data_path="dof.focus_distance", frame=f + 1)
        s.timeline_markers.new(job["id"], frame=job["start"] + 1).camera = ob
        for collection, selected in ((objs, job["models"]), (lamps, job["lights"])):
            for name, item in collection.items():
                for member in [item, *item.children_recursive]:
                    member.hide_render = name not in selected
                    member.keyframe_insert(data_path="hide_render", frame=job["start"] + 1)
    s.frame_start, s.frame_end = 1, world["end"]
    s.render.fps = world["fps"]
    s.render.resolution_x, s.render.resolution_y = world["width"], world["height"]
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.render.engine = "CYCLES"
    s.cycles.device = "GPU"
    s.render.use_persistent_data = True
    s.cycles.samples = world["samples"]
    s.cycles.denoising_quality = "FAST" if world["samples"] <= 10 else "BALANCED"
    s.cycles.seed = world["seed"]
    s.cycles.use_animated_seed = False
    finish_scene(s, world["finish"])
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
        if row["geometry"] == "scene":
            members = [child for child in o.children_recursive if child.type == "MESH"]
            if not members or any(not m.data.polygons for m in members):
                raise RuntimeError("reopened model lost scene geometry")
            geometry[name] = {
                "faces": sum(len(m.data.polygons) for m in members),
                "meshes": len(members),
                "armatures": sum(c.type == "ARMATURE" for c in o.children_recursive),
            }
            continue
        if o.type != "MESH" or not len(o.data.polygons) or not o.data.materials[0]:
            raise RuntimeError("reopened editable mesh/material is missing")
        if row["wind_mode"] == "flutter":
            keys = o.data.shape_keys
            if not keys or len(keys.key_blocks) != 3 or not keys.animation_data:
                raise RuntimeError("reopened sheet motion was lost")
            top = max(v.co.y for v in o.data.vertices)
            if any(
                any(abs(k.data[i].co.z) > 1e-8 for k in keys.key_blocks[1:])
                for i, v in enumerate(o.data.vertices)
                if v.co.y == top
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


def requested_frames(job):
    """Keep the requested order while addressing the original shot's local filenames."""
    start, end = job["start"], job["end"]
    if "frames" not in job:
        return range(start, end)
    frames = job["frames"]
    if (
        not isinstance(frames, list)
        or not frames
        or any(type(f) is not int or not start <= f < end for f in frames)
        or len(set(frames)) != len(frames)
    ):
        raise ValueError("expected unique absolute frames within the shot")
    return frames


def check_camera(camera, job, frame):
    """Verify the evaluated lens and viewing ray before capturing either depth layer."""
    pose = camera_sample(job["camera_data"], job["start"], job["end"], frame)
    eye = Vector(pose["position"])
    direction = (Vector(pose["target"]) - eye).normalized()
    axis = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    focus = pose["focus_m"]
    if (
        (camera.matrix_world.translation - eye).length > 1e-5
        or (direction - axis).length > 1e-5
        or not math.isclose(camera.data.lens, pose["lens_mm"], rel_tol=1e-6)
        or camera.data.dof.use_dof != (focus is not None)
        or (
            focus is not None
            and not math.isclose(camera.data.dof.focus_distance, focus, rel_tol=1e-6)
        )
    ):
        raise RuntimeError(f"{job['id']} frame {frame}: reopened camera differs from shot")


def render(world, scene, jobs):
    bpy.ops.wm.open_mainfile(filepath=str(scene), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    if s.get("astrally_world") != world["world_key"] or s.cycles.device != "GPU":
        raise RuntimeError("reopened world is not bound to the requested Metal scene")
    devices = require_metal(s)
    for job, out in jobs:
        out = Path(out)
        samples = []
        spinning = [n for n in job["models"] if any(world["models"][n]["spin_degrees_s"])]
        for f in requested_frames(job):
            s.frame_set(f + 1)
            if s.camera != s.objects.get("Shot:" + job["id"]):
                raise RuntimeError("shot camera differs from the absolute timeline")
            deps = bpy.context.evaluated_depsgraph_get()
            check_camera(s.camera, job, f)
            projection = s.camera.calc_matrix_camera(deps, x=world["width"], y=world["height"])
            sample = {
                "lens_mm": s.camera.data.lens,
                "world_to_clip": [
                    list(row) for row in projection @ s.camera.matrix_world.inverted()
                ],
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
                expected = {
                    member.name
                    for name in names
                    for member in [s.objects[name], *s.objects[name].children_recursive]
                    if member.type == type_
                }
                if visible != expected:
                    raise RuntimeError("evaluated visible recipe differs from shot exclusions")
            sample["flutter"] = {
                name: [float(key.value) for key in s.objects[name].data.shape_keys.key_blocks[1:]]
                for name in job["models"]
                if world["models"][name]["wind_mode"] == "flutter"
            }
            if spinning:
                sample["rotation_degrees"] = {
                    n: [math.degrees(a) for a in s.objects[n].rotation_euler] for n in spinning
                }
            if s.camera.data.dof.use_dof:
                sample["focus_m"] = s.camera.data.dof.focus_distance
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
