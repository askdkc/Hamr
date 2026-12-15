"""New pose, light and occlusion studies on copies of all three saved characters."""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from joint_bake import Catalog, driver, install, skin, widths
from v3_blender import cloth_offsets, digest, track_rotation


def make(source, out, actor, index, catalog):
    src = source / actor
    meta = json.loads((src / "geometry.json").read_text())
    if digest(src / "editable.blend") != meta["hashes"]["editable.blend"]:
        raise ValueError("Changed base mesh")
    out.mkdir(parents=True, exist_ok=False)
    # Original editable source opens read-only. All subsequent files are new.
    bpy.ops.wm.open_mainfile(filepath=str(src / "editable.blend"), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    objects = {name: scene.objects[name] for name in meta["parts"]}
    rig = scene.objects[actor + ".skeleton"]
    camera = scene.camera
    rig.animation_data_clear()
    camera.animation_data_clear()
    scene.animation_data_clear()
    scene.render.resolution_percentage = 50
    scene.cycles.samples = 2
    scene.render.fps = 24
    scene.frame_start = 1
    scene.frame_end = 12
    frames = list(range(1, 13))
    # A cuff-length and palette intervention for garment stress, with both
    # concentric surfaces moved together. Use original vertex IDs throughout.
    cloth = bpy.data.materials.new("Study fabric")
    cloth.diffuse_color = [(0.12, 0.41, 0.38, 1), (0.68, 0.16, 0.08, 1), (0.12, 0.2, 0.56, 1)][
        index
    ]
    for obj in objects.values():
        obj.data.shape_keys.animation_data_clear()
        for key in list(obj.data.shape_keys.key_blocks)[1:]:
            key.value = 0
        if obj.name.startswith("sleeve"):
            obj.data.materials[0] = cloth
            start = np.array([v.co[:] for v in obj.data.vertices])
            mode = obj.shape_key_add(name="Study sleeve length", from_mix=False)
            top = start[:, 2].max()
            start[:, 2] += (top - start[:, 2]) * [0.19, -0.12, 0.28][index]
            mode.data.foreach_set("co", start.astype(np.float32).ravel())
            mode.value = 1
    for lamp in scene.objects:
        if lamp.type == "LIGHT":
            lamp.hide_render = True
    bpy.ops.object.light_add(type="AREA", location=((-1) ** index * 1.1, -1.5, 2.7))
    key = bpy.context.object
    key.rotation_euler = (Vector((0, 0, 1.1)) - key.location).to_track_quat("-Z", "Y").to_euler()
    key.data.energy = (90, 155, 110)[index]
    key.data.color = [(1, 0.78, 0.57), (0.6, 0.79, 1), (1, 0.85, 0.8)][index]
    key.data.shape = "DISK"
    key.data.size = 0.85
    # A moving foreground post crosses the projected arm.
    bpy.ops.mesh.primitive_cube_add(size=1)
    post = bpy.context.object
    post.name = "Visibility test"
    post.parent = camera
    post.scale = (0.085, 1.8, 0.10)
    post.data.materials.append(cloth)
    focus = Vector((0, 0, 1.14))
    for t in frames:
        u = (t - 1) / 11
        scene.frame_set(t)
        for side, sign in [(".L", 1), (".R", -1)]:
            for name, axis, value in [
                ("upper", "X", -0.4 - 0.33 * math.sin(u * math.pi)),
                ("forearm", "X", -math.radians(17 + 119 * (u if sign == 1 else 1 - u))),
                ("twist", "Y", sign * math.radians(73 - 115 * u)),
                ("palm", "Z", sign * 0.29 * math.sin(u * math.pi)),
            ]:
                track_rotation(
                    rig.pose.bones[name + side],
                    Quaternion({"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis], value),
                    t,
                )
            for finger in ("thumb", "index", "middle", "ring", "little"):
                for suffix in ("", ".mid", ".tip"):
                    track_rotation(
                        rig.pose.bones[finger + side + suffix],
                        Quaternion((1, 0, 0), 0.15 + 0.88 * u),
                        t,
                    )
        yaw = math.radians((-54, 7, 123)[index] + 28 * u)
        camera.location = focus + Vector(
            (3 * math.sin(yaw), -3 * math.cos(yaw), (-0.6, 0.58, -0.37)[index])
        )
        camera.rotation_mode = "QUATERNION"
        camera.rotation_quaternion = (focus - camera.location).to_track_quat("-Z", "Y")
        camera.data.ortho_scale = 1.4
        for k in ("location", "rotation_quaternion"):
            camera.keyframe_insert(data_path=k, frame=t)
        post.location = (-0.72 + 1.44 * u, 0, -1.6)
        post.keyframe_insert(data_path="location", frame=t)
    areas = {}
    for dq in (False, True):
        skin(objects, dq)
        areas["dual" if dq else "linear"] = widths(scene, objects, frames)
    modes = {side: install(rig, objects, side) for side in (".L", ".R")}
    history = []
    for t in frames:
        scene.frame_set(t)
        for side, keys in modes.items():
            pose = driver(rig, scene, side)
            values = catalog.evaluate(pose)
            for k, name in keys:
                k.value = values[name]
                k.keyframe_insert(data_path="value", frame=t)
            history.append(dict(tick=t, side=side, pose=pose, weights=values))
    areas["corrected"] = widths(scene, objects, frames)
    np.savez(out / "sections.npz", **areas)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "editable.blend"))
    contact = cloth_offsets(scene, objects, frames)
    (out / "motion.json").write_text(json.dumps(dict(samples=history, contacts=contact), indent=2))
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "challenge.blend"))
    bpy.ops.wm.open_mainfile(
        filepath=str(out / "challenge.blend"), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    for t in frames:
        scene.frame_set(t)
        scene.render.filepath = str(out / f"{t:03d}.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    src, dest, data = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    for i, name in enumerate(("akari", "nagi", "ritsu")):
        make(src, dest / name, name, i, Catalog(json.loads(data.read_text())))
