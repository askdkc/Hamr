"""Stress an unbound head over the shoulders of the stock CC0 female body.

Uses shoulder triangles only. No body art or complete character is exported.
"""

import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hair
from source import PIN


def shoulder_surface(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() != PIN:
        raise ValueError("Wrong source")
    with bpy.data.libraries.load(str(source), link=False) as (_, data):
        data.collections = ["Body Female - Stylized"]
    collection = data.collections[0]
    if collection.asset_data.license != "CC0":
        raise ValueError("Unknown license")
    mesh = collection.objects["GEO-body_female_stylized"].data
    # Align eye plane and move origin to the upper torso midline. Shoulder only.
    p = [(v.co.x * 7.5, (v.co.y + 0.025) * 7.5, (v.co.z - 1.463) * 7.5) for v in mesh.vertices]
    fs = [
        f.vertices[:]
        for f in mesh.polygons
        if all(1.09 < mesh.vertices[i].co.z < 1.29 for i in f.vertices)
    ]
    return BVHTree.FromPolygons(p, fs), len(fs)


def inspect(path, shoulders, short):
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    obs = [o for o in s.objects if o.name.startswith("Hair.")]
    for o in obs:
        o.hide_viewport = False
    if short:
        hair.above_shoulders(s.objects["Face Controls"])
    rows = []
    for frame in (1, 18, 26, 47, 63, 72, 94, 119, 135, 142, 157, 162, 195, 218, 240):
        s.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        for o in obs:
            ev = o.evaluated_get(graph)
            verts = [ev.matrix_world @ v.co for v in ev.data.vertices]
            if min(v.z for v in verts) > -1.29:
                continue
            tree = BVHTree.FromPolygons(verts, [f.vertices[:] for f in ev.data.polygons])
            hits = tree.overlap(shoulders)
            if hits:
                rows.append([frame, o.name, len(hits)])
    return rows


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1 :]
    source, folder, out = [Path(f).resolve() for f in args[:3]]
    short = "--above-shoulders" in args[3:]
    bvh, count = shoulder_surface(source)
    if count < 10:
        raise ValueError("Empty proxy")
    report = {p.stem: inspect(p, bvh, short) for p in sorted(folder.glob("J??.blend"))}
    out.write_text(
        json.dumps(dict(source=PIN, shoulder_faces=count, intersections=report), indent=2) + "\n"
    )
