"""Read-only articulation checks on a reopened Blender mesh from a Humanoit GLB."""

import json
from math import isfinite, radians
from pathlib import Path
from statistics import median
import sys

import bpy
from mathutils import Quaternion, Vector

FINGERS = ("thumb", "index", "middle", "ring", "pinky")


def require(condition, hint):
    if not condition:
        raise ValueError(hint)


def chain(rig, side, name):
    names = [f"hand_{side}"] + [f"{name}_{i:02}_{side}" for i in range(1, 4)]
    bones = [rig.pose.bones.get(key) for key in names]
    require(all(bones), f"Missing Humanoit chain: {', '.join(n for n, b in zip(names, bones) if b is None)}")
    for parent, child in zip(bones, bones[1:]):
        require(any(p.name == parent.name for p in child.parent_recursive),
                f"{child.name} is not under {parent.name}")
    return bones


def sample_bindings(mesh, watched):
    lookup = {g.index: g.name for g in mesh.vertex_groups if g.name in watched}
    pools = {name: [] for name in watched}
    for vertex in mesh.data.vertices:
        for group in vertex.groups:
            if group.weight > 0.05 and group.group in lookup:
                pools[lookup[group.group]].append(vertex.index)
    for name, ids in pools.items():
        require(ids, f"Body has no effective skin weights for {name}")
    return {name: ids[::max(1, (len(ids) + 63) // 64)] for name, ids in pools.items()}


def positions(mesh, ids):
    bpy.context.view_layer.update()
    obj = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    evaluated = obj.to_mesh()
    try:
        require(len(evaluated.vertices) == len(mesh.data.vertices), "Body topology changed during the hand probe")
        return [obj.matrix_world @ evaluated.vertices[i].co for i in ids]
    finally:
        obj.to_mesh_clear()


def bend_probe(mesh, bone, ids, opposite):
    samples = ids + opposite
    before = positions(mesh, samples)
    restore = bone.matrix_basis.copy()
    moved, leaked = [], []
    try:
        # Use two transverse axes to avoid declaring a directionally aligned sample immobile.
        for axis in ((1, 0, 0), (0, 0, 1)):
            bone.matrix_basis = restore @ Quaternion(Vector(axis), radians(12)).to_matrix().to_4x4()
            after = positions(mesh, samples)
            deltas = [(a - b).length for a, b in zip(after, before)]
            moved.append(median(deltas[:len(ids)]))
            leaked.append(max(deltas[len(ids):]))
    finally:
        bone.matrix_basis = restore
        bpy.context.view_layer.update()
    result = 1000 * max(moved)
    require(isfinite(result) and result > 0.05, f"{bone.name} bend did not deform weighted vertices")
    drift = 1000 * max(leaked)
    require(isfinite(drift) and drift <= 0.05, f"{bone.name} moves vertices on the opposite hand")
    return {"median_moved_mm": round(result, 6), "opposite_max_mm": round(drift, 6)}


def inspect(body_name):
    scene = bpy.context.scene
    body = scene.objects.get(body_name)
    require(body is not None and body.type == "MESH", f"Body mesh {body_name!r} not found")
    modifiers = [m for m in body.modifiers if m.type == "ARMATURE" and m.object and m.show_viewport]
    require(len(modifiers) == 1, "Body must have exactly one active armature modifier")
    rig = modifiers[0].object
    require(scene.unit_settings.scale_length == 1.0, "Expected a metre-scale glTF scene")
    chains = {side: {n: chain(rig, side, n) for n in FINGERS} for side in ("l", "r")}
    groups = {b.name for fs in chains.values() for bones in fs.values() for b in bones[1:]}
    weights = sample_bindings(body, groups)
    control = {
        side: sorted({idx for bones in fingers.values() for bone in bones[1:] for idx in weights[bone.name]})
        for side, fingers in chains.items()
    }
    hands = {}
    for side, fingers in chains.items():
        hand = {"wrist": f"hand_{side}", "fingers": {}}
        for digit, bones in fingers.items():
            moved = {}
            for bone in bones[1:]:
                moved[bone.name] = bend_probe(body, bone, weights[bone.name], control["r" if side == "l" else "l"])
            hand["fingers"][digit] = {
                "bones": [b.name for b in bones[1:]], "moved_mm": min(row["median_moved_mm"] for row in moved.values()),
                "probe_by_bone": moved,
            }
        hands["left" if side == "l" else "right"] = hand
    return {"body": body.name, "armature": rig.name, "hands": hands,
            "actions": sorted(a.name for a in bpy.data.actions), "blender": bpy.app.version_string}


def main():
    blend, body, receipt = sys.argv[sys.argv.index("--") + 1:]
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    Path(receipt).write_text(json.dumps(inspect(body), indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
