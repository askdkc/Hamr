"""Blender-only worker. Use a second process to measure the saved animation."""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


def editable(obj):
    if (
        obj.animation_data
        or obj.constraints
        or obj.delta_location.length
        or any(abs(v) > 1e-7 for v in obj.delta_rotation_euler)
        or obj.delta_rotation_quaternion.angle > 1e-7
    ):
        raise ValueError(
            f"{obj.name}: expected an unanimated control without constraints or offsets"
        )


def key(data, field, frame):
    if not data.keyframe_insert(data_path=field, frame=frame):
        raise ValueError(f"could not key {field}")


def displacement(joint, value, mm):
    axis = Vector(joint["axis"]).normalized()
    if joint["kind"] == "slider":
        return Matrix.Translation(axis * (value / mm))
    pivot = Matrix.Translation(Vector(joint["pivot_mm"]) / mm)
    return pivot @ Matrix.Rotation(math.radians(value), 4, axis) @ pivot.inverted()


def prepare(scene, job, camera, eyes):
    plan = job["plan"]
    editable(camera)
    if (
        camera.parent
        or camera.data.animation_data
        or camera.data.users != 1
        or camera.data.type != "PERSP"
    ):
        raise ValueError("use an independent unparented perspective shot camera")
    if "focus_m" in plan["channels"]:
        if camera.data.dof.focus_object:
            raise ValueError("focus object would override focus_m")
        camera.data.dof.use_dof = True
    rotation = camera.matrix_world.to_euler("XYZ")
    camera.rotation_mode = "XYZ"
    camera.rotation_euler = rotation
    for block in eyes.values():
        if (
            not block.id_data.use_relative
            or block.id_data.animation_data
            or block.mute
            or block == block.id_data.reference_key
            or block.slider_min > 0
            or block.slider_max < 1
        ):
            raise ValueError("expected an unanimated relative blink shape with range 0..1")
    rest = {}
    for name, j in job["joints"].items():
        obj = scene.objects[j["child"]]
        editable(obj)
        if obj.parent != scene.objects[j["parent"]] or obj.parent_type != "OBJECT":
            raise ValueError(f"{name}: attach moving mesh directly to its parent")
        rest[name] = obj.matrix_parent_inverse @ obj.matrix_basis
        obj.rotation_mode = "QUATERNION"
    return rest


def bake(scene, job, camera, eyes, out):
    plan = job["plan"]
    scene.frame_start = plan["first_frame"]
    scene.frame_end = scene.frame_start + plan["frames"] - 1
    scene.render.fps, scene.render.fps_base = plan["fps"], 1
    scene.render.resolution_x, scene.render.resolution_y = plan["width"], plan["height"]
    scene.render.resolution_percentage = 100
    scene.camera = camera
    scene.frame_set(scene.frame_start)
    rest = prepare(scene, job, camera, eyes)
    for pose in plan["keys"]:
        if pose["cue"]:
            scene.timeline_markers.new(pose["cue"], frame=scene.frame_start + pose["frame"])
    mm = scene.unit_settings.scale_length * 1000
    previous = {}
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    for i, values in enumerate(job["controls"]):
        frame = scene.frame_start + i
        scene.frame_set(frame)
        for k, axis in enumerate("xyz"):
            if axis in values:
                camera.location[k] = values[axis]
            if "r" + axis in values:
                camera.rotation_euler[k] = math.radians(values["r" + axis])
        key(camera, "location", frame)
        key(camera, "rotation_euler", frame)
        if "lens_mm" in values:
            camera.data.lens = values["lens_mm"]
            key(camera.data, "lens", frame)
        if "focus_m" in values:
            camera.data.dof.focus_distance = values["focus_m"] * 1000 / mm
            key(camera.data, "dof.focus_distance", frame)
        for name, j in job["joints"].items():
            child = scene.objects[j["child"]]
            local = displacement(j, values["joint." + name], mm) @ rest[name]
            child.matrix_basis = child.matrix_parent_inverse.inverted() @ local
            q = child.rotation_quaternion.copy()
            if name in previous:
                q.make_compatible(previous[name])
            previous[name] = q
            child.rotation_quaternion = q
            key(child, "location", frame)
            key(child, "rotation_quaternion", frame)
        for name, block in eyes.items():
            block.value = values["blink." + name]
            key(block, "value", frame)
    scene.frame_set(scene.frame_start)
    path = out / "motion.blend"
    if path.exists() or bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True) != {"FINISHED"}:
        raise RuntimeError("could not save a new motion revision")


def reopen(scene, job, camera, eyes, out):
    plan = job["plan"]
    rows = []
    if (
        scene.frame_start != plan["first_frame"]
        or scene.frame_end != plan["first_frame"] + plan["frames"] - 1
        or scene.render.fps / scene.render.fps_base != plan["fps"]
    ):
        raise ValueError("saved shot clock differs")
    for i, values in enumerate(job["controls"]):
        frame = scene.frame_start + i
        scene.frame_set(frame)
        if scene.camera != camera:
            raise ValueError("camera switching within a shot")
        graph = bpy.context.evaluated_depsgraph_get()
        cam = camera.evaluated_get(graph)
        actual = dict(zip("xyz", cam.matrix_world.translation, strict=True))
        actual.update(
            {"r" + k: math.degrees(v) for k, v in zip("xyz", cam.rotation_euler, strict=True)}
        )
        actual.update(
            lens_mm=cam.data.lens,
            focus_m=cam.data.dof.focus_distance * scene.unit_settings.scale_length,
        )
        actual.update({"blink." + k: v.value for k, v in eyes.items()})
        for name, target in values.items():
            if not name.startswith("joint.") and not math.isclose(
                actual[name], target, rel_tol=2e-6, abs_tol=1e-5
            ):
                raise ValueError(f"{frame}: {name} differs after reopening")
        projection = cam.calc_matrix_camera(graph, x=plan["width"], y=plan["height"])
        view = cam.matrix_world.normalized().inverted()
        points = {}
        for role, name in plan["anchors"].items():
            pos = scene.objects[name].evaluated_get(graph).matrix_world.translation
            local = view @ pos
            clip = projection @ local.to_4d()
            visible = clip.w > 0 and all(abs(v) <= clip.w for v in clip.xyz)
            uv = [(clip.x / clip.w + 1) / 2, (1 - clip.y / clip.w) / 2] if clip.w > 0 else None
            points[role] = dict(
                uv=uv, depth_m=-local.z * scene.unit_settings.scale_length, in_frame=visible
            )
        rows.append(
            dict(
                frame=frame,
                edit_frame=plan["edit_start"] + i,
                sample_48k=(plan["edit_start"] + i) * 48000 // plan["fps"],
                values=actual,
                anchors=points,
                world=[list(r) for r in cam.matrix_world],
                projection=[list(r) for r in projection],
            )
        )
    with (out / "camera.json").open("x") as f:
        json.dump(dict(camera=camera.name, frames=rows), f, allow_nan=False, indent=2)


def run(out, phase):
    scene = bpy.context.scene
    job = json.loads((out / "motion.json").read_text())
    plan = job["plan"]
    if bpy.data.libraries or any(
        im.filepath and not im.packed_file and im.source != "GENERATED" for im in bpy.data.images
    ):
        raise ValueError("use a self-contained scene with packed images")
    if scene.render.pixel_aspect_x != scene.render.pixel_aspect_y or any(
        m.camera for m in scene.timeline_markers
    ):
        raise ValueError("use square pixels and no camera switches")
    camera = scene.objects[plan["camera"]]
    eyes = {}
    for name, eye in plan["eyes"].items():
        mesh = scene.objects[eye["mesh"]].data
        if mesh.users != 1 or not mesh.shape_keys:
            raise ValueError("expected a single-user mesh with blink shape keys")
        eyes[name] = mesh.shape_keys.key_blocks[eye["shape"]]
    if phase == "bake":
        bake(scene, job, camera, eyes, out)
    else:
        reopen(scene, job, camera, eyes, out)


if __name__ == "__main__":
    run(Path(sys.argv[-2]), sys.argv[-1])
