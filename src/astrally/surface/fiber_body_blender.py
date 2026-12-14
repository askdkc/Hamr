"""Extract an animated, bone-local collision chart from an existing body without writing it."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def body_tree(obj, graph):
    evaluated = obj.evaluated_get(graph)
    data = evaluated.to_mesh()
    try:
        verts = [evaluated.matrix_world @ p.co for p in data.vertices]
        data.calc_loop_triangles()
        faces = [tuple(t.vertices) for t in data.loop_triangles]
        return BVHTree.FromPolygons(verts, faces, all_triangles=True)
    finally:
        evaluated.to_mesh_clear()


def pose(scene, obj, rig, bone_name, chart, frame):
    scene.frame_set(frame)
    graph = bpy.context.evaluated_depsgraph_get()
    posed = rig.evaluated_get(graph)
    bone = posed.pose.bones[bone_name]
    start, end = [posed.matrix_world @ p for p in (bone.head, bone.tail)]
    axis = (end - start).normalized()
    if (end - start).length < 0.13:
        raise ValueError("bone too short for this chart")
    # The view axis follows the limb's roll as well as swing.
    rest_axis = rig.data.bones[bone_name].matrix_local.to_3x3()
    normal = (
        posed.matrix_world.to_3x3()
        @ bone.matrix.to_3x3()
        @ rest_axis.inverted()
        @ Vector((0, -1, 0))
    )
    normal = (normal - axis * axis.dot(normal)).normalized()
    up = normal.cross(axis).normalized()
    if up.length < 0.99:
        raise ValueError("degenerate chart basis")
    center = start.lerp(end, 0.36)
    tree = body_tree(obj, graph)
    if "center_offset" not in chart:
        # Centre the rectangular sampling window once. Retain that exact
        # attachment in the bone frame for every subsequent pose.
        sides = []
        for sign in (-1, 1):
            distances = []
            for along in np.linspace(-0.042, 0.042, 15):
                point, n, _, d = tree.ray_cast(center + axis * float(along), sign * up, 0.15)
                if point is None or n.dot(sign * up) <= 0:
                    raise ValueError("bone is not inside a closed body")
                distances.append(d)
            sides.append(min(distances))
        chart["center_offset"] = 0.5 * (sides[1] - sides[0])
        print("minimum transverse extents", sides, flush=True)
    center += up * chart["center_offset"]
    z = np.zeros(chart["shape"], dtype=np.float64)
    ids = set()
    for i, j in np.ndindex(z.shape):
        origin = (
            center
            + axis * (chart["origin"][0] + chart["pitch"][0] * j)
            + up * (chart["origin"][1] + chart["pitch"][1] * i)
        )
        point, n, face, d = tree.ray_cast(origin, normal, 0.19)
        if point is None or n.dot(normal) < 0.18 or d < 0.002:
            raise ValueError(f"no unambiguous outward body surface at {frame}, {i}, {j}")
        z[i, j] = d
        ids.add(face)
    matrix = np.eye(4)
    matrix[:3, :3] = np.asarray([axis, up, normal]).T
    matrix[:3, 3] = center
    return z, matrix, len(ids)


def clear_capsule(tree, a, b, radius, depth=0):
    """Distance to a closed set is 1-Lipschitz. Reject unresolved short intervals."""
    point = (a + b) * 0.5
    distance = tree.find_nearest(point)[3]
    if distance is None or distance <= radius:
        return False
    if distance > (b - a).length * 0.5 + radius + 1e-6:
        return True
    if depth >= 12:
        return False
    return clear_capsule(tree, a, point, radius, depth + 1) and clear_capsule(
        tree, point, b, radius, depth + 1
    )


def check_geometry(root, scene, obj, req):
    data = dict(np.load(root / "coupled.npz", allow_pickle=False))
    chart = req["chart"]
    height, width = chart["shape"]
    rows, cols = np.indices((height, width))
    x = chart["origin"][0] + cols * chart["pitch"][0]
    y = chart["origin"][1] + rows * chart["pitch"][1]
    a = np.arange(height * width).reshape(height, width)[:-1, :-1].ravel()
    faces = np.vstack(
        (
            np.stack((a, a + 1, a + width + 1), axis=1),
            np.stack((a, a + width + 1, a + width), axis=1),
        )
    )
    radii = np.maximum(data["radius"][:, :-1], data["radius"][:, 1:])
    report = []
    for i, f in enumerate(req["frames"]):
        scene.frame_set(f)
        tree = body_tree(obj, bpy.context.evaluated_depsgraph_get())
        matrix = data["local_to_world"][i]
        if not np.allclose(matrix[:3, :3].T @ matrix[:3, :3], np.eye(3), atol=1e-6):
            raise ValueError("nonrigid chart basis")

        def world(points, matrix=matrix):
            return points @ matrix[:3, :3].T + matrix[:3, 3]

        inside = data["cloth"][i] - float(data["thickness"]) / 2
        vertices = world(np.stack((x, y, inside), axis=2).reshape(-1, 3))
        cloth = BVHTree.FromPolygons(vertices.tolist(), faces.tolist(), all_triangles=True)
        hits = len(cloth.overlap(tree))
        loc, n, _, _ = tree.find_nearest(Vector(vertices[0]))
        if (Vector(vertices[0]) - loc).dot(n) <= 0:
            raise ValueError("inside-out cloth patch")
        errors = 0
        for j, line in enumerate(world(data["hair"][i])):
            points = [Vector(p) for p in line]
            loc, n, _, _ = tree.find_nearest(points[0])
            if (points[0] - loc).dot(n) <= 0:
                raise ValueError("strand root inside body")
            for k in range(len(points) - 1):
                if not clear_capsule(tree, points[k], points[k + 1], float(radii[j, k])):
                    errors += 1
        report.append(
            dict(
                frame=f,
                cloth_triangles=len(faces),
                cloth_intersections=hits,
                hair_segments=int(radii.size),
                unresolved_capsules=errors,
            )
        )
    (root / "body-audit.json").write_text(json.dumps(report, indent=2))
    if any(r["cloth_intersections"] or r["unresolved_capsules"] for r in report):
        raise ValueError("uncleared collision with unmodified source mesh")


def run(root):
    req = json.loads((root / "body-request.json").read_bytes())
    scene = bpy.context.scene
    if abs(scene.unit_settings.scale_length - 1) > 1e-6:
        raise ValueError("expected metre scale")
    obj, rig = (scene.objects[req[key]] for key in ("body", "rig"))
    if rig.type != "ARMATURE" or obj.type != "MESH" or obj.find_armature() != rig:
        raise ValueError("body mesh must be bound to the declared rig")
    if sys.argv[-2] == "audit":
        return check_geometry(root, scene, obj, req)
    samples = [pose(scene, obj, rig, req["bone"], req["chart"], f) for f in req["frames"]]
    data = root / "body.npz"
    np.savez(data, skin=[x[0] for x in samples], basis=[x[1] for x in samples])
    measured = dict(
        body_data_sha256=hashlib.sha256(data.read_bytes()).hexdigest(),
        triangles_touched=[x[2] for x in samples],
        blender=bpy.app.version_string,
    )
    (root / "body-measurements.json").write_text(json.dumps(measured, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
