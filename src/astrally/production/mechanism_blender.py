"""Blender-only read-only inspection of rigid components and registered cameras."""

import json
import math
import sys
from itertools import combinations
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree

from astrally.scripts.cycles_device import configure as configure_cycles


def geometry(obj, graph):
    """Use evaluated vertices for both rigidity and world-space triangle intersections."""
    part = obj.evaluated_get(graph)
    pose = part.matrix_world.copy()
    basis = pose.to_3x3()
    if (
        not np.isfinite(pose).all()
        or not np.allclose(np.asarray(basis).T @ np.asarray(basis), np.eye(3), atol=1e-5)
        or basis.determinant() < 0
    ):
        raise ValueError(f"{obj.name}: apply scale and remove shear or reflection")
    mesh = part.to_mesh()
    try:
        coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", coords)
        coords = coords.reshape(-1, 3)
        mesh.calc_loop_triangles()
        faces = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
        mesh.loop_triangles.foreach_get("vertices", faces)
        if not len(faces) or not np.isfinite(coords).all():
            raise ValueError(f"{obj.name}: invalid evaluated mesh")
        world = coords @ np.asarray(basis).T + np.asarray(pose.translation)
        tree = BVHTree.FromPolygons(world, faces.reshape(-1, 3), all_triangles=True)
        return pose, coords, faces, tree
    finally:
        part.to_mesh_clear()


def measure(joint, delta, mm, plan, end):
    """Resolve motion in the instantaneous parent frame, relative to the initial pose."""
    axis = Vector(joint["axis"]).normalized()
    rotation = delta.to_quaternion()
    rotation.make_compatible(Quaternion())
    if joint["kind"] == "hinge":
        # Project onto the twist about the authored axis. Check the remaining swing separately.
        angle = 2 * math.atan2(Vector(rotation[1:]).dot(axis), rotation.w)
        expected = Quaternion(axis, angle)
        pivot = Vector(joint["pivot_mm"]) / mm
        drift = (delta @ pivot - pivot).length * mm
        value, target = math.degrees(angle), joint["degrees"]
        tolerance = plan["tolerance_deg"]
        unit = "deg"
    else:
        expected = Quaternion()
        offset = delta.translation * mm
        value, target = offset.dot(axis), joint["millimeters"]
        drift = (offset - axis * value).length
        tolerance = plan["tolerance_mm"]
        unit = "mm"
    error = rotation.rotation_difference(expected)
    swing = math.degrees(2 * math.atan2(Vector(error[1:]).length, abs(error.w)))
    issues = []
    if swing > plan["tolerance_deg"]:
        issues.append("off-axis rotation")
    if drift > plan["tolerance_mm"]:
        issues.append("pivot drift" if unit == "deg" else "lateral drift")
    if end and abs(value - target) > tolerance:
        issues.append("missed target")
    elif value < min(target, 0) - tolerance or value > max(target, 0) + tolerance:
        issues.append("outside travel")
    return dict(travel=value, unit=unit, drift_mm=drift, off_axis_deg=swing), issues


def sweep(scene, plan, parts, mm):
    initial = {}
    rest = {}
    frames = []
    for frame in range(plan["first_frame"], plan["last_frame"] + 1):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        poses, trees, joints, issues = {}, {}, {}, []
        for name, obj in parts.items():
            if obj.hide_render or not obj.visible_get():
                raise ValueError(f"{name}: expected a visible component at frame {frame}")
            poses[name], vertices, faces, trees[name] = geometry(obj, graph)
            base, topology = initial.setdefault(name, (vertices, faces))
            if (
                not np.array_equal(faces, topology)
                or vertices.shape != base.shape
                or np.max(np.linalg.norm(vertices - base, axis=1)) * mm > plan["tolerance_mm"]
            ):
                issues.append(f"{name}: evaluated mesh changed")
        for key, joint in plan["joints"].items():
            relative = poses[joint["parent"]].inverted() @ poses[joint["child"]]
            delta = relative @ rest.setdefault(key, relative).inverted()
            joints[key], faults = measure(joint, delta, mm, plan, frame == plan["last_frame"])
            issues.extend(f"{key}: {fault}" for fault in faults)
        for a, b in combinations(parts, 2):
            hits = trees[a].overlap(trees[b])
            if hits:
                issues.append(f"{a} / {b}: surface intersection ({len(hits)} triangle pairs)")
        frames.append(dict(frame=frame, joints=joints, issues=issues))
    return frames


def check_framing(scene, graph, plan, key, projection, camera):
    """Reject a moving member whose entire evaluated box is outside a clip plane."""
    view = camera.matrix_world.normalized().inverted()
    for joint in plan["joints"].values():
        if joint["panel"] != key:
            continue
        obj = scene.objects[joint["child"]].evaluated_get(graph)
        transform = projection @ view @ obj.matrix_world
        box = np.column_stack((np.asarray(obj.bound_box), np.ones(8)))
        clip = box @ np.asarray(transform).T
        xyz, w = clip[:, :3], clip[:, 3:]
        if (xyz > w).all(axis=0).any() or (xyz < -w).all(axis=0).any():
            raise ValueError(f"{key}: {obj.name} outside camera at frame {scene.frame_current}")


def capture(scene, plan, sizes, stress, out):
    render = scene.render
    configure_cycles(scene)
    render.use_persistent_data = True
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.cycles.use_animated_seed = False
    render.use_motion_blur = False
    render.use_sequencer = render.use_compositing = render.use_border = False
    render.use_multiview = False
    render.film_transparent = True
    render.resolution_percentage = 100
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGBA"
    render.image_settings.color_depth = "8"
    render.use_file_extension = True
    cameras = {}
    for key, name in plan["cameras"].items():
        camera = scene.objects.get(name)
        if (
            not camera
            or camera.type != "CAMERA"
            or camera.parent
            or camera.constraints
            or camera.animation_data
            or camera.data.animation_data
            or camera.data.type not in {"ORTHO", "PERSP"}
        ):
            raise ValueError(f"{name}: expected a static perspective or orthographic camera")
        folder = out / key
        folder.mkdir()
        width, height = sizes[key]
        render.resolution_x, render.resolution_y = width, height
        for label, frame in (
            ("rest", plan["first_frame"]),
            ("stress", stress),
            ("end", plan["last_frame"]),
        ):
            scene.frame_set(frame)
            scene.camera = camera
            graph = bpy.context.evaluated_depsgraph_get()
            projection = camera.calc_matrix_camera(graph, x=width, y=height)
            check_framing(scene, graph, plan, key, projection, camera)
            registration = {
                "world": [list(row) for row in camera.matrix_world],
                "projection": [list(row) for row in projection],
            }
            if registration != cameras.setdefault(key, registration):
                raise ValueError(f"{key}: camera changed during inspection")
            render.filepath = str(folder / f"{label}.png")
            if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                raise RuntimeError(f"{key}: failed to capture frame {frame}")
    return cameras


def run(out):
    scene = bpy.context.scene
    job = json.loads((out / "job.json").read_text())
    plan = job["plan"]
    if bpy.data.libraries or any(
        image.source != "GENERATED" and image.filepath and not image.packed_file
        for image in bpy.data.images
    ):
        raise ValueError("use local objects and packed images")
    if scene.render.pixel_aspect_x != scene.render.pixel_aspect_y:
        raise ValueError("expected square pixels")
    names = set(plan["guards"])
    for joint in plan["joints"].values():
        names.update((joint["parent"], joint["child"]))
    parts = {}
    for name in sorted(names):
        obj = scene.objects.get(name)
        if not obj or obj.type != "MESH" or not obj.data.polygons or obj.data.users != 1:
            raise ValueError(f"{name}: expected a separate, single-user mesh")
        parts[name] = obj
    mm = scene.unit_settings.scale_length * 1000
    frames = sweep(scene, plan, parts, mm)
    stress = next((r for r in frames if r["issues"]), frames[len(frames) // 2])["frame"]
    cameras = capture(scene, plan, job["sizes"], stress, out)
    result = dict(
        blender=bpy.app.version_string,
        mm_per_unit=mm,
        parts={name: obj.data.name for name, obj in parts.items()},
        stress_frame=stress,
        frames=frames,
        cameras=cameras,
    )
    with (out / "measurements.json").open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
