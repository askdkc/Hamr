"""Bake a copy of an existing Endroll rig. Compare both Blender skinning modes."""

import json
import math
import shutil
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from joint_space import Catalog, basis
from v3_blender import bake, cloth_offsets, digest


def driver(rig, scene, side):
    pose = rig.pose.bones
    upper = pose["upper" + side].vector.normalized()
    fore = pose["forearm" + side].vector.normalized()
    flex = math.degrees(upper.angle(fore))
    _, twist = pose["twist" + side].matrix_basis.to_quaternion().to_swing_twist("Y")
    view = (
        rig.matrix_world.inverted() @ scene.camera.matrix_world.translation
        - pose["forearm" + side].head
    )
    yaw = math.atan2(view.x, -view.y)
    pitch = math.atan2(view.z, math.hypot(view.x, view.y))
    return [flex, *np.rad2deg([twist, yaw, pitch]).tolist()]


def install(rig, objects, side):
    bones = rig.data.bones
    joint = bones["forearm" + side]
    modes = []
    for part in ("arm", "palm", "sleeve", "index", "middle", "ring", "little", "thumb"):
        obj = objects[part + side]
        local = obj.matrix_world.inverted() @ rig.matrix_world
        points = np.array([v.co[:] for v in obj.data.vertices])
        deltas = basis(
            points, part, np.array(local @ joint.head_local), np.array(local @ joint.tail_local)
        )
        for name, delta in deltas.items():
            key = obj.shape_key_add(name="PSD." + name, from_mix=False)
            key.slider_min = -0.25
            key.slider_max = 0.25
            key.data.foreach_set("co", (points + delta).astype(np.float32).ravel())
            modes.append((key, name))
    return modes


def skin(objects, dq):
    for name, obj in objects.items():
        if name.split(".")[0] not in (
            "arm",
            "palm",
            "sleeve",
            "index",
            "middle",
            "ring",
            "little",
            "thumb",
        ):
            continue
        for m in obj.modifiers:
            if m.type == "ARMATURE":
                m.use_deform_preserve_volume = dq


def widths(scene, objects, frames):
    result = []
    for t in frames:
        scene.frame_set(t)
        deps = bpy.context.evaluated_depsgraph_get()
        row = []
        for s in (".L", ".R"):
            p = np.array(
                [v.co[:] for v in objects["arm" + s].evaluated_get(deps).data.vertices]
            ).reshape(-1, 20, 3)
            x = p - p.mean(axis=1, keepdims=True)
            area = np.linalg.norm(np.cross(x, np.roll(x, -1, axis=1)).sum(axis=1), axis=1) / 2
            row.append(area.tolist())
        result.append(row)
    return np.asarray(result)


def run(src, dest, catalog):
    meta = json.loads((src / "geometry.json").read_text())
    if digest(src / "editable.blend") != meta["hashes"]["editable.blend"]:
        raise ValueError("Source rig changed")
    dest.mkdir(parents=True, exist_ok=False)
    copy = dest / "source.blend"
    shutil.copyfile(src / "editable.blend", copy)
    bpy.ops.wm.open_mainfile(filepath=str(copy), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    rig = bpy.data.objects[meta["character"] + ".skeleton"]
    objects = {k: bpy.data.objects[k] for k in meta["parts"]}
    frames = list(range(meta["start"], meta["stop"]))
    stats = {}
    for dq in (False, True):
        skin(objects, dq)
        stats["dual" if dq else "linear"] = widths(scene, objects, frames)
    modes = {side: install(rig, objects, side) for side in (".L", ".R")}
    table = Catalog(json.loads(catalog.read_text()))
    history = []
    for t in frames:
        scene.frame_set(t)
        record = {}
        for side, keys in modes.items():
            q = driver(rig, scene, side)
            values = table.evaluate(q)
            record[side] = dict(pose=q, channels=values)
            for key, name in keys:
                key.value = values[name]
                key.keyframe_insert(data_path="value", frame=t)
        history.append(record)
    stats["corrected"] = widths(scene, objects, frames)
    np.savez(dest / "sections.npz", **stats)
    (dest / "drivers.json").write_text(json.dumps(history, indent=2))
    bpy.ops.wm.save_as_mainfile(filepath=str(dest / "editable.blend"))
    contacts = cloth_offsets(scene, objects, frames)
    (dest / "contacts.json").write_text(json.dumps(contacts))
    bpy.ops.wm.save_as_mainfile(filepath=str(dest / "animation.blend"))
    bpy.ops.wm.open_mainfile(
        filepath=str(dest / "animation.blend"), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    objects = {k: bpy.data.objects[k] for k in meta["parts"]}
    times = bake(scene, objects, dest, frames, False)
    with np.load(src / "topology.npz") as original, np.load(dest / "topology.npz") as revised:
        for key in ("faces", "owner"):
            np.testing.assert_array_equal(original[key], revised[key])
    meta.update(
        timings=times,
        source_geometry=digest(src / "geometry.json"),
        catalog=digest(catalog),
        review="pending",
    )
    meta["hashes"] = {
        k: digest(dest / k) for k in [*meta["hashes"], "drivers.json", "sections.npz"]
    }
    (dest / "geometry.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    source, target, examples = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    for name in ("run", "action", "line", "akari", "nagi", "ritsu"):
        run(source / name, target / name, examples)
