"""Inspect saved head assets without modifying the .blend files.

blender -b --factory-startup --python-exit-code 1 -P contacts.py -- LIBRARY OUT.json [--all]
"""

import hashlib
import json
import sys
from itertools import product
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree

DEFAULT_FRAMES = (1, 18, 26, 34, 47, 63, 72, 94, 119, 135, 142, 157, 162, 195, 218, 240)
CONTACT_PARTS = (
    "Studio Head",
    "Studio Head.eye.L",
    "Studio Head.eye.R",
    "Arch.L",
    "Arch.R",
    "Lid.L",
    "Lid.R",
    "Lower.L",
    "Lower.R",
)


def _tree(obj, graph, root):
    """Evaluate in the rig's local space, including the attached neck and bevels."""
    evaluated = obj.evaluated_get(graph)
    if obj.type == "MESH" and evaluated.matrix_world == root.matrix_world:
        return BVHTree.FromObject(obj, graph)
    to_local = root.matrix_world.inverted() @ evaluated.matrix_world
    mesh = evaluated.to_mesh()
    try:
        return BVHTree.FromPolygons(
            [to_local @ v.co for v in mesh.vertices],
            [p.vertices[:] for p in mesh.polygons],
        )
    finally:
        evaluated.to_mesh_clear()


def _check_pairs(root, cuts, parts, label):
    graph = bpy.context.evaluated_depsgraph_get()
    targets = {o.name: _tree(o, graph, root) for o in parts}
    for obj in cuts:
        locks = _tree(obj, graph, root)
        for target, geometry in targets.items():
            overlaps = locks.overlap(geometry)
            if overlaps:
                yield {
                    "pose": label,
                    "hair": obj.name,
                    "target": target,
                    "pairs": len(overlaps),
                    "sample": overlaps[:3],
                }


def inspect(path, frames=DEFAULT_FRAMES):
    bpy.ops.wm.open_mainfile(filepath=str(path.resolve()), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    root = scene.objects["Face Controls"]
    parts, cuts = [], []
    for obj in scene.objects:
        if obj.name in CONTACT_PARTS or obj.name.startswith("Fan."):
            if ink := obj.modifiers.get("Contour"):
                ink.show_viewport = False
            parts.append(obj)
        if obj.name.startswith("Hair."):
            obj.hide_viewport = False
            cuts.append(obj)
    missing = set(CONTACT_PARTS) - {o.name for o in parts}
    if missing or sorted(o["cut"] for o in cuts) != list("AABB"):
        raise ValueError(f"{path}: incomplete geometry, missing {missing} or hair")
    facts = {}
    for obj in cuts:
        keys = obj.data.shape_keys
        if obj.parent != root or not keys.animation_data.action:
            raise ValueError(f"{obj.name}: lost attachment or action")
        if not obj.name.endswith(".Fringe"):
            hair = json.loads(scene["hair"])["looks"][obj["cut"]]
            if (
                len(obj.data.vertices) != hair["vertices"]
                or not obj.data.uv_layers
                or not obj.data.has_custom_normals
            ):
                raise ValueError(f"{obj.name}: source channel mismatch")
        facts[obj.name] = {
            "vertices": len(obj.data.vertices),
            "faces": len(obj.data.polygons),
            "UVs": len(obj.data.uv_layers),
            "split_normals": obj.data.has_custom_normals,
        }
    hits = []
    for frame in frames:
        scene.frame_set(frame)
        hits.extend(_check_pairs(root, cuts, parts, frame))
    # Stress the four limits at the neutral performance pose, on disposable copies only.
    scene.frame_set(1)
    for obj in cuts:
        obj.data.shape_keys.animation_data_clear()
    for yaw, pitch in product((-1.0, 1.0), repeat=2):
        for obj in cuts:
            keys = obj.data.shape_keys.key_blocks
            keys["Lag.Yaw"].value = yaw
            keys["Lag.Pitch"].value = pitch
        bpy.context.view_layer.update()
        hits.extend(_check_pairs(root, cuts, parts, [yaw, pitch]))
    return {
        "asset": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "cuts": facts,
        "tested_surfaces": sorted(o.name for o in parts),
        "frames": list(frames),
        "lag_limits_at_frame_1": True,
        "intersections": hits,
    }


if __name__ == "__main__":
    models, output, *options = sys.argv[sys.argv.index("--") + 1 :]
    paths = sorted(Path(models).glob("J[0-9][0-9].blend"))
    if not paths or options not in ([], ["--all"]):
        raise ValueError("Expected LIBRARY OUT.json [--all]")
    checks = [inspect(p, range(1, 241) if options else DEFAULT_FRAMES) for p in paths]
    with Path(output).open("x", encoding="utf-8") as fp:
        json.dump(checks, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    if any(item["intersections"] for item in checks):
        raise ValueError(f"Hair contacts found. See {output}")
