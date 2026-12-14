"""Fit wearable shoulder shells against an intact, explicitly selected body mesh."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from file_digest import file_sha256  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from garment_mesher_blender import light, metal, simple


def evaluated_geometry(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        return (
            [evaluated.matrix_world @ v.co for v in mesh.vertices],
            [tuple(p.vertices) for p in mesh.polygons],
        )
    finally:
        evaluated.to_mesh_clear()


def digest(obj):
    v, f = evaluated_geometry(obj)
    return hashlib.sha256(
        json.dumps([[[round(x, 8) for x in p] for p in v], f]).encode()
    ).hexdigest()


def exterior_wall(tree, point, direction):
    hit, normal, _, distance = tree.ray_cast(point, direction, 0.18)
    if hit is None or normal.dot(direction) < 0.12 or not 0.007 < distance < 0.17:
        raise ValueError("Arm bone ray did not meet a local outward-facing body surface")
    reverse = tree.ray_cast(point, -direction, 0.18)
    if reverse[0] is None or reverse[1].dot(-direction) < 0.08:
        raise ValueError("Arm bone ray origin is not demonstrably enclosed by the body")
    return hit


def patch(tree, start, end, lateral, gap):
    axis = (end - start).normalized()
    out = (lateral - lateral.dot(axis) * axis).normalized()
    across = axis.cross(out)
    vertices, faces = [], []
    # Start below the upper-arm joint, then crown the lateral deltoid. The
    # open inner edge leaves the axilla free rather than forming a full ring.
    rows, columns = 21, 33
    for i in range(rows):
        u = i / (rows - 1)
        for j in range(columns):
            v = 2 * j / (columns - 1) - 1
            along = 0.017 + 0.081 * u + 0.014 * abs(v) ** 2
            angle = math.radians(105 - 17 * u) * v
            radial = (
                math.cos(angle) * out
                + math.sin(angle) * across
                - axis * (0.64 * (1 - u) ** 1.4 * (1 - v * v))
            ).normalized()
            hit = exterior_wall(tree, start + axis * along, radial)
            vertices.append(hit + radial * (gap + 0.004 * math.sin(math.pi * u) * (1 - v * v)))
            k = i * columns + j
            if i and j:
                faces.append((k - columns - 1, k - columns, k, k - 1))
    return vertices, faces


def main(request):
    q = json.loads(request.read_text())
    root = request.parent
    source = Path(q["scene"])
    if file_sha256(source) != q["sha256"]:
        raise ValueError("body source hash changed")
    s = bpy.context.scene
    s.frame_set(q["frames"][0])
    body = s.objects[q["body"]]
    rig = s.objects[q["rig"]]
    if (
        body.type != "MESH"
        or rig.type != "ARMATURE"
        or not any(
            m.type == "ARMATURE" and m.object == rig and m.show_viewport for m in body.modifiers
        )
    ):
        raise ValueError("selected master is not bound to the selected armature")
    if s.unit_settings.scale_length != 1 or s.unit_settings.system not in ("METRIC", "NONE"):
        raise ValueError("body master must use one Blender unit per metre")
    if any(s.objects.get("Astrally shoulder " + a) for a in ("L", "R")):
        raise ValueError("body source already has an Astrally shoulder shell")
    before = {}
    for frame in q["frames"]:
        s.frame_set(frame)
        before[frame] = digest(body)
    s.frame_set(q["frames"][0])
    rest, polys = evaluated_geometry(body)
    tree = BVHTree.FromPolygons(rest, polys)
    joints = [rig.matrix_world @ rig.pose.bones[n].head for n in q["arms"]]
    if joints[0].x <= joints[1].x + 0.08:
        raise ValueError("expected left positive-X and right negative-X arm bones")
    focus = (joints[0] + joints[1]) / 2
    mat = simple("Astrally shoulder steel", (0.11, 0.17, 0.25), 0.39)
    mat.node_tree.nodes.get("Principled BSDF").inputs["Metallic"].default_value = 0.67
    shells = []
    for tag, offset, name in zip(("L", "R"), (1, -1), q["arms"], strict=True):
        arm = rig.pose.bones[name]
        start, end = [rig.matrix_world @ p for p in (arm.head, arm.tail)]
        vertices, faces = patch(tree, start, end, Vector((offset, 0, 0)), q["gap_mm"] * 0.001)
        if max((v - start).length for v in vertices) > 0.21 or (end - start).length < 0.15:
            raise ValueError("shell falls outside its local upper-arm fitting zone")
        mesh = bpy.data.meshes.new("Surface-sampled shoulder " + tag)
        # Bake the reference pose back to this bone's rest space. The same
        # armature drives skin and shells; the source Blender file is untouched.
        to_rest = (
            rig.matrix_world
            @ arm.bone.matrix_local
            @ arm.matrix.inverted()
            @ rig.matrix_world.inverted()
        )
        mesh.from_pydata([to_rest @ v for v in vertices], [], faces)
        mesh.update()
        if mesh.validate():
            raise ValueError("invalid armor shell topology")
        obj = bpy.data.objects.new("Astrally shoulder " + tag, mesh)
        s.collection.objects.link(obj)
        mesh.materials.append(mat)
        for f in mesh.polygons:
            f.use_smooth = True
        solid = obj.modifiers.new("Plate thickness", "SOLIDIFY")
        solid.thickness = 0.002
        solid.offset = 0
        vg = obj.vertex_groups.new(name=name)
        vg.add(list(range(len(mesh.vertices))), 1, "REPLACE")
        deformer = obj.modifiers.new("Same armature as the master body", "ARMATURE")
        deformer.object = rig
        shells.append(obj)
    checks = {}
    for frame in q["frames"]:
        s.frame_set(frame)
        if before[frame] != digest(body):
            raise ValueError("master body was changed by shoulder fitting")
        btree = BVHTree.FromPolygons(*evaluated_geometry(body))
        checks[frame] = {
            ob.name: len(btree.overlap(BVHTree.FromPolygons(*evaluated_geometry(ob))))
            for ob in shells
        }
    s.frame_set(q["frames"][0])
    saved = root / "shoulders.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(saved), compress=True)
    outputs = []
    if q["render"]:
        # Render a diagnostic after saving, so camera, visibility and
        # lighting changes don't leak into the saved editable scene.
        ids = set(q["body_objects"]) | {o.name for o in shells}
        for o in s.objects:
            if o.type in ("MESH", "CURVES", "LIGHT") and o.name not in ids:
                o.hide_render = True
        for name in q["body_objects"]:
            s.objects[name].hide_render = False
        light(
            "AREA", "Shoulder inspection key", (0.0, -2.2, 2.1), 230, 1.8, (1.0, 0.92, 0.84), focus
        )
        light("AREA", "Shoulder inspection fill", (1.0, 1.2, 2.0), 140, 1.5, (0.8, 0.9, 1.0), focus)
        c = bpy.data.cameras.new("Shoulder inspection")
        c.type, c.ortho_scale = "ORTHO", 0.69
        camera = bpy.data.objects.new(c.name, c)
        s.collection.objects.link(camera)
        s.camera = camera
        devices = metal(s)
        s.render.use_persistent_data = True
        s.cycles.samples = 24
        s.cycles.use_denoising = False
        s.render.resolution_x, s.render.resolution_y = 640, 480
        s.render.resolution_percentage = 100
        s.render.image_settings.file_format = "PNG"
        s.render.film_transparent = True
        aim = focus + Vector((0, 0, 0.045))
        for angle in (0, 45, 90):
            rad = math.radians(angle)
            camera.location = aim + Vector((2 * math.sin(rad), -2 * math.cos(rad), 0.08))
            camera.rotation_euler = (aim - camera.location).to_track_quat("-Z", "Y").to_euler()
            for variant, visible in (("body", False), ("fitted", True)):
                for o in shells:
                    o.hide_render = not visible
                path = root / f"{angle:03d}-{variant}.png"
                s.render.filepath = str(path)
                if bpy.ops.render.render(write_still=True) != {"FINISHED"} or not path.is_file():
                    raise RuntimeError("Metal render did not produce paired shoulder evidence")
                outputs.append(path.name)
    else:
        devices = []
    bpy.ops.wm.open_mainfile(filepath=str(saved), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    for frame in q["frames"]:
        s.frame_set(frame)
        if digest(s.objects[q["body"]]) != before[frame]:
            raise RuntimeError("reopened source body differs")
        btree = BVHTree.FromPolygons(*evaluated_geometry(s.objects[q["body"]]))
        for tag, name in zip(("L", "R"), q["arms"], strict=True):
            obj = s.objects["Astrally shoulder " + tag]
            if obj.vertex_groups[0].name != name or obj.modifiers[-1].object != s.objects[q["rig"]]:
                raise RuntimeError("reopened shoulder lost its binding")
            if (
                len(btree.overlap(BVHTree.FromPolygons(*evaluated_geometry(obj))))
                != checks[frame][obj.name]
            ):
                raise RuntimeError("reopened collision observations differ")
    (root / "evidence.json").write_text(
        json.dumps(
            {
                "body_source_sha256": q["sha256"],
                "body": q["body"],
                "rig": q["rig"],
                "arm_bones": q["arms"],
                "gap_mm": q["gap_mm"],
                "preserved_body_pose_mesh_sha256": before,
                "intersection_polygon_pairs": checks,
                "sampled_pose_intersections_clear": all(
                    not n for v in checks.values() for n in v.values()
                ),
                "reopened": True,
                "metal_devices": devices,
                "renders": outputs,
                "scene_sha256": file_sha256(saved),
                "reference_art_fidelity_verified": False,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
