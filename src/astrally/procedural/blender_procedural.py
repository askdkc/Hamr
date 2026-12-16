"""Blender worker. The .blend is an editable snapshot at the first capture time."""

import hashlib
import json
import math
import resource
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "harness")]
from blender_world import link_material, point  # noqa: E402
from checkpoints import Checkpoints, publish  # noqa: E402
from cycles_device import configure, require_metal  # noqa: E402
from finishes_blender import atmosphere  # noqa: E402
from finishes_blender import finish as shade_mesh  # noqa: E402
from groom_nodes import Modifier  # noqa: E402
from motion import camera_sample  # noqa: E402
from runtime import sample, sunlight, wave  # noqa: E402
from schooling import swim  # noqa: E402


def populations(root, chunks):
    """Read each packed chunk once, preserving the stable index across spatial partitions."""
    parts = {}
    for chunk in chunks:
        path = (root / chunk["file"]).resolve(strict=True)
        if not path.is_relative_to(root) or path.stat().st_size != 32 * chunk["count"]:
            raise ValueError("invalid chunk path or size")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != chunk["sha256"]:
            raise ValueError(f"changed chunk {path}")
        rows = np.frombuffer(data, dtype="<f4").reshape(-1, 8)
        parts.setdefault(chunk["prototype"], []).append(rows)
    return {key: np.concatenate(blocks) for key, blocks in parts.items()}


def link(scene, name, data):
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return obj


def instances(scene, source, rows):
    """Instance on an editable point mesh. Never realize the prototype triangles."""
    source.hide_render = True
    source.hide_set(True)
    points = bpy.data.meshes.new("Sites " + source.name)
    points.vertices.add(len(rows))
    points.attributes.new("yaw", "FLOAT", "POINT")
    points.attributes.new("size", "FLOAT", "POINT").data.foreach_set("value", rows[:, 3].copy())
    ids = points.attributes.new("id", "INT", "POINT")
    ids.data.foreach_set("value", rows[:, 6].astype(np.int32))
    points.update()
    obj = link(scene, points.name, points)
    graph = Modifier(obj, "Instances " + source.name)
    library = graph.node("GeometryNodeObjectInfo", 0, -1)
    library.inputs["Object"].default_value = source
    rotate = graph.node("ShaderNodeCombineXYZ", 1, -3)
    graph.link(graph.attribute("yaw", "FLOAT", 0, -3), rotate, "Z")
    scatter = graph.node("GeometryNodeInstanceOnPoints", 2, 0)
    graph.link(graph.geometry, scatter, "Points")
    graph.link(library.outputs["Geometry"], scatter, "Instance")
    graph.link(rotate.outputs[0], scatter, "Rotation")
    graph.link(graph.attribute("size", "FLOAT", 1, -4), scatter, "Scale")
    graph.finish(scatter.outputs["Instances"], 3)
    return obj


def water_interface(material):
    """Approximate direct transmission through the thin sheet on shadow paths.

    Surface rays still use the wave normals and refract at the water interface.
    Without shadow transmission a distant sun cannot illuminate the bed at
    low sample counts, as most caustic paths never find the solar disc.
    """
    nodes, links = material.node_tree.nodes, material.node_tree.links
    bsdf = nodes["Principled BSDF"]
    bsdf.inputs["IOR"].default_value = 1.333
    bsdf.location = (-400, -100)
    ray = nodes.new("ShaderNodeLightPath")
    ray.location = (-400, 500)
    transmit = nodes.new("ShaderNodeBsdfTransparent")
    transmit.location = (-400, 100)
    color = bsdf.inputs["Base Color"].default_value
    weight = bsdf.inputs["Transmission Weight"].default_value
    transmit.inputs["Color"].default_value = (*(weight * c**0.25 for c in color[:3]), 1)
    mix = nodes.new("ShaderNodeMixShader")
    links.new(ray.outputs["Is Shadow Ray"], mix.inputs[0])
    links.new(bsdf.outputs[0], mix.inputs[1])
    links.new(transmit.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], nodes["Material Output"].inputs["Surface"])


def build(scene, key, proto, rows):
    mesh = bpy.data.meshes.new(key)
    mesh.from_pydata(proto["vertices"], [], proto["faces"])
    if mesh.validate():
        raise ValueError(f"invalid prototype mesh {key}")
    if proto["smooth"]:
        mesh.shade_smooth()
    finish = {k: proto[k] for k in ("color", "metal", "roughness", "transmission", "emission")}
    mesh.materials.append(link_material(key, {"coat": 0, "bump_mm": 0, **finish}))
    shade_mesh(mesh, proto)
    if proto["motion"] and proto["motion"]["kind"] == "wave":
        water_interface(mesh.materials[0])
    source = link(scene, key, mesh)
    obj = source if len(rows) == 1 else instances(scene, source, rows)
    obj["prototype"] = key
    obj["source_mesh"] = mesh
    if len(rows) == 1:
        obj["index"] = int(rows[0, 6])


def volume_bounds(world, rows):
    """Enclose swept geometry without letting flat terrain cast kilometres of fog."""
    bounds = []
    for camera in world["cameras"].values():
        bounds.extend((camera["position"], camera["position_end"] or camera["position"]))
    wind = np.array(world["environment"]["wind"])
    seconds = world["duration"]
    for key, sites in rows.items():
        proto = world["prototypes"][key]
        if proto["hidden"]:
            continue
        # The only orientation degree of freedom is yaw. Keep Z independent.
        vertices = np.asarray(proto["vertices"])
        radius = np.linalg.norm(vertices[:, :2], axis=1).max()
        bottom, top = vertices[:, 2].min(), vertices[:, 2].max()
        motion = proto["motion"] or {}
        kind = motion.get("kind")
        a = motion.get("amplitude", 0)
        if kind == "wave":
            bottom -= a
            top += a
        lo = (sites[:, :3] + sites[:, 3:4] * [-radius, -radius, bottom]).min(axis=0)
        hi = (sites[:, :3] + sites[:, 3:4] * [radius, radius, top]).max(axis=0)
        v = np.asarray(proto["velocity"], float)
        if kind == "rigid":
            track = np.array(motion["track"])
            size = np.array([radius, radius, max(abs(bottom), abs(top))])
            lo = track[:, 1:4].min(axis=0) - size
            hi = track[:, 1:4].max(axis=0) + size
            v = np.zeros(3)
        elif kind == "school":
            v[0] += motion["speed"]
            lo -= [0, 2 * a, 0.6 * a]
            hi += [0, 2 * a, 0.6 * a]
        elif kind == "rain":
            shift = np.array([*wind[:2], -motion["speed"]]) * (a / motion["speed"])
            lo += np.minimum(0, shift)
            hi += np.maximum(0, shift)
        elif kind == "sway":
            lo -= abs(wind) * a
            hi += abs(wind) * a
        elif kind == "gravity":
            # Include both the impact plane and the apex for a launched body.
            lo[2] = min(lo[2], a + bottom)
            apex = np.clip(v[2] / 9.81, 0, seconds)
            hi[2] = max(a + top, hi[2] + v[2] * apex - 4.905 * apex**2)
            v[2] = 0
        bounds.extend((lo + np.minimum(0, v * seconds), hi + np.maximum(0, v * seconds)))
    return np.min(bounds, axis=0), np.max(bounds, axis=0)


def studio(world, spec, rows):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene["astrally_world"] = world["revision"]
    scene.render.engine = "CYCLES"
    scene.render.fps = spec["fps"]
    scene.render.resolution_x = spec["width"]
    scene.render.resolution_y = spec["height"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.color_mode = "RGB"
    scene.cycles.samples = spec["samples"]
    scene.cycles.sample_clamp_indirect = 8
    scene.render.use_persistent_data = len(spec["jobs"]) > 1
    scene.cycles.use_animated_seed = False
    scene.cycles.use_denoising = spec["denoise"] == "cpu" or (
        spec["denoise"] == "auto" and spec["samples"] >= 4
    )
    if spec["denoise"] == "cpu":
        scene.cycles.denoising_use_gpu = False
    scene.cycles.device = "GPU" if spec["device"] == "metal" else "CPU"
    camera = bpy.data.cameras.new("Lens")
    camera.sensor_fit = "HORIZONTAL"
    camera.sensor_width = 36
    camera.clip_start, camera.clip_end = 0.01, 50000
    scene.camera = link(scene, "View", camera)
    env = world["environment"]
    sun = bpy.data.lights.new("Sun", "SUN")
    sun.energy = env["power"]
    sun.angle = math.radians(0.53)
    link(scene, "Sun", sun)
    scene.world = bpy.data.worlds.new("Sky")
    scene.world.use_nodes = True
    sky = scene.world.node_tree.nodes["Background"]
    sky.inputs["Color"].default_value = (*env["sky"], 1)
    sky.inputs["Strength"].default_value = 1
    atmosphere(scene, env)
    if env["fog"]:
        # Finite volume keeps the sun and sky outside the participating medium.
        lo, hi = volume_bounds(world, rows)
        bpy.ops.mesh.primitive_cube_add(location=(lo + hi) / 2)
        air = bpy.context.object
        air.name = "Atmosphere"
        air.display_type = "WIRE"
        air.scale = (hi - lo) / 2 + 2
        material = bpy.data.materials.new("Air")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.remove(nodes["Principled BSDF"])
        scene.cycles.volume_bounces = 2
        # Match the preview FogExp2 half-distance for two equal legs of the
        # optical path (direct light to the surface, then surface to lens).
        density = env["fog"] * math.sqrt(math.log(2)) / 2
        # Pair scattering with complementary absorption so the extinction
        # coefficient stays neutral at the calibrated density on every channel.
        mix = nodes.new("ShaderNodeAddShader")
        sky = np.array(env["sky"])
        albedo = 0.25 + 0.45 * sky
        for i, kind in enumerate(("ShaderNodeVolumeScatter", "ShaderNodeVolumeAbsorption")):
            shader = nodes.new(kind)
            shader.location = (-400, -200 * i)
            shader.inputs["Density"].default_value = density
            shader.inputs["Color"].default_value = (*albedo, 1)
            material.node_tree.links.new(shader.outputs[0], mix.inputs[i])
        material.node_tree.links.new(mix.outputs[0], nodes["Material Output"].inputs["Volume"])
        air.data.materials.append(material)
    return scene


def set_time(scene, world, objects, rows, camera, seconds):
    env = world["environment"]
    scene["seconds"] = seconds
    for key, obj in objects.items():
        proto = world["prototypes"][key]
        motion = proto["motion"]
        state = sample(rows[key], proto, env, seconds)
        mesh = obj.data
        if motion and motion.get("beat_hz"):
            body = obj["source_mesh"]
            body.vertices.foreach_set(
                "co", swim(proto["vertices"], motion, seconds).astype(np.float32).ravel()
            )
            body.update()
        if len(state) == 1:
            obj.location = state[0, :3]
            obj.scale = (state[0, 3],) * 3
            obj.rotation_euler.z = state[0, 4]
            if motion and motion["kind"] == "wave":
                surface = wave(np.asarray(proto["vertices"], np.float32), motion, seconds)
                mesh.vertices.foreach_set("co", surface.astype(np.float32).ravel())
                mesh.update()
        else:
            mesh.vertices.foreach_set("co", state[:, :3].astype(np.float32).ravel())
            mesh.attributes["yaw"].data.foreach_set("value", state[:, 4].astype(np.float32))
            mesh.update()
    sun = scene.objects["Sun"]
    sun.location = sunlight(env, seconds)
    point(sun, (0, 0, 0))
    pose = camera_sample(camera, 0, 2, seconds / world["duration"])
    cam = scene.camera
    cam.location = pose["position"]
    point(cam, pose["target"])
    cam.data.lens = pose["lens_mm"]
    cam.data.dof.use_dof = bool(camera["f_stop"])
    if cam.data.dof.use_dof:
        cam.data.dof.aperture_fstop = camera["f_stop"]
        cam.data.dof.focus_distance = pose["focus_m"]
    bpy.context.view_layer.update()
    direction = (Vector(pose["target"]) - cam.location).normalized()
    if ((cam.matrix_world.to_quaternion() @ Vector((0, 0, -1))) - direction).length > 1e-5:
        raise RuntimeError("evaluated camera ray differs from the recipe")
    projection = cam.calc_matrix_camera(
        bpy.context.evaluated_depsgraph_get(),
        x=scene.render.resolution_x,
        y=scene.render.resolution_y,
    )
    pose["world_to_clip"] = [list(r) for r in projection @ cam.matrix_world.inverted()]
    return pose


def capture(scene, target, exposures, evaluate):
    """Average uniformly stratified shutter samples in scene-linear light, before AgX."""
    settings = scene.render.image_settings
    linear = len(exposures) > 1
    total = (
        np.zeros(scene.render.resolution_x * scene.render.resolution_y * 4, np.float32)
        if linear
        else None
    )
    with TemporaryDirectory(dir=target.parent) as scratch:
        for i, t in enumerate(exposures):
            evaluate(t)
            scene.cycles.seed = i
            settings.file_format = "OPEN_EXR" if linear else "PNG"
            if linear:
                settings.color_depth = "32"
            scene.render.filepath = str(Path(scratch) / "pass.exr" if linear else target)
            if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                raise RuntimeError("Cycles render cancelled")
            if linear:
                frame = bpy.data.images.load(scene.render.filepath)
                values = np.empty_like(total)
                frame.pixels.foreach_get(values)
                total += values
                if i + 1 == len(exposures):
                    settings.file_format = "PNG"
                    total /= len(exposures)
                    frame.pixels.foreach_set(total)
                    frame.save_render(str(target), scene=scene)
                bpy.data.images.remove(frame)


def main(request):
    spec = json.loads(request.read_text())
    root = Path(spec["root"])
    packet = (root / "manifest.json").read_bytes()
    if hashlib.sha256(packet).hexdigest() != spec["manifest_sha256"]:
        raise ValueError("manifest changed before render")
    world = json.loads(packet)
    if spec.get("override"):
        world["cameras"]["__view"] = spec["override"]
    checkpoints = Checkpoints(request, spec)
    frames, plates = checkpoints.prefix()
    reused = len(frames)
    rows = populations(root, world["chunks"])
    out = request.parent
    path = out / "world.blend"
    keys = [key for key in rows if not world["prototypes"][key]["hidden"] or spec["hybrid"]]
    if not checkpoints.scene():
        scene = studio(world, spec, rows)
        for key in keys:
            proto = world["prototypes"][key]
            build(scene, key, proto, rows[key])
            if proto["hidden"]:
                bpy.data.objects[key].visible_camera = False
        first = spec["jobs"][0]
        objects = {o["prototype"]: o for o in scene.objects if "prototype" in o}
        set_time(scene, world, objects, rows, world["cameras"][first["camera"]], first["time"])
        with TemporaryDirectory(dir=out) as tmp:
            draft = Path(tmp) / "world.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(draft), compress=True)
            draft.replace(path)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    restored = {o["prototype"]: o for o in scene.objects if "prototype" in o}
    if set(keys) != restored.keys() or scene["astrally_world"] != world["revision"]:
        raise ValueError("reopened world differs from recipe")
    expected = sum(len(rows[key]) for key in restored if len(rows[key]) > 1)
    count = sum(i.is_instance for i in bpy.context.evaluated_depsgraph_get().object_instances)
    if expected != count:
        raise ValueError(f"reopened instance count {count} differs from {expected}")
    device = require_metal(scene) if spec["device"] == "metal" else [configure(scene, "cpu")]

    if spec["denoise"] == "cpu":
        scene.cycles.denoising_use_gpu = False
    checkpoints.bind(bpy.app.version_string, device)
    if spec["hybrid"]:
        sys.path.insert(0, str(HERE.parent / "direct"))
        from hybrid_blender import digest, export

        proxies = {
            key.split("/")[0]: obj
            for key, obj in restored.items()
            if world["prototypes"][key]["hidden"]
        }
        scene.frame_start, scene.frame_end = 0, len(spec["jobs"]) - 1

        def evaluate(i):
            # Hybrid export configures its own device after opening the file.
            if spec["denoise"] == "cpu":
                scene.cycles.denoising_use_gpu = False
            job = spec["jobs"][i]
            camera = world["cameras"][job["camera"]]
            pose = set_time(scene, world, restored, rows, camera, job["time"])
            frames.append(dict(**job, **pose, exposures=[job["time"]]))

        def on_plate(i, plate):
            checkpoints.commit(i, frames[i], plate)

        layout = export(scene, proxies, out, evaluate=evaluate, completed=plates, on_plate=on_plate)
        layout.update(scene=str(path), scene_sha256=digest(path))
        publish(out / "layout.json", layout)
    for job in [] if spec["hybrid"] else spec["jobs"][reused:]:
        start = time.perf_counter()
        camera = world["cameras"][job["camera"]]
        pose = set_time(scene, world, restored, rows, camera, job["time"])
        n = spec["subsamples"]
        exposures = [
            min(
                world["duration"],
                max(0, job["time"] + ((i + 0.5) / n - 0.5) * spec["shutter"] / spec["fps"]),
            )
            for i in range(n)
        ]
        capture(
            scene,
            out / (job["name"] + ".png"),
            exposures,
            lambda t, camera=camera: set_time(scene, world, restored, rows, camera, t),
        )
        frames.append(
            dict(**job, **pose, exposures=exposures, elapsed_s=time.perf_counter() - start)
        )
        checkpoints.commit(len(frames) - 1, frames[-1])
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result = dict(
        revision=world["revision"],
        device=device,
        frames=frames,
        instanced_points=count,
        reused_frames=reused,
        denoiser=(
            "off"
            if not scene.cycles.use_denoising
            else "gpu"
            if scene.cycles.denoising_use_gpu
            else "cpu"
        ),
        peak_rss_bytes=peak if sys.platform == "darwin" else peak * 1024,
        blender=bpy.app.version_string,
    )
    publish(out / "captures.json", result)


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
