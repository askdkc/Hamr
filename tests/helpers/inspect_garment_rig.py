"""Run inside Blender: regress source plate ownership on a saved fantasy-knight scene."""

import json
import math
import sys
from pathlib import Path

import bpy


def inspect():
    armature = bpy.data.objects["Costume rig"]
    objects = [
        o
        for o in bpy.data.objects
        if o.type == "MESH"
        and any(m.type == "ARMATURE" and m.object == armature for m in o.modifiers)
    ]
    assert len(objects) == 7, [o.name for o in objects]
    for obj in objects:
        for modifier in obj.modifiers:
            if modifier.type != "ARMATURE":
                # Measure the actual posed base edges without Solidify/Bevel
                # changing the point indexing. No rendering is involved.
                modifier.show_viewport = False

    def snapshot():
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        values = {
            o.name: [(o.matrix_world @ v.co).copy() for v in o.evaluated_get(graph).data.vertices]
            for o in objects
        }
        assert all(len(values[o.name]) == len(o.data.vertices) for o in objects)
        return values

    def pose(rotations):
        for bone in armature.pose.bones:
            bone.rotation_mode = "XYZ"
            bone.rotation_euler = (0.0, 0.0, 0.0)
        for name, axis, angle in rotations:
            armature.pose.bones[name].rotation_euler[axis] = math.radians(angle)
        return snapshot()

    rest = snapshot()
    mixed = pose(
        [("upper_arm.L", 1, 41), ("forearm.L", 0, 52), ("thigh.R", 0, 31), ("shin.R", 0, 36)]
    )
    report = {}
    for obj in objects:
        a, b = rest[obj.name], mixed[obj.name]
        drift = max(
            abs((a[i] - a[j]).length - (b[i] - b[j]).length)
            for i, j in (e.vertices for e in obj.data.edges)
        )
        report[obj.name] = {
            "max_edge_error_m": drift,
            "max_vertex_motion_m": max((x - y).length for x, y in zip(a, b, strict=True)),
        }
    assert max(row["max_edge_error_m"] for row in report.values()) < 2e-6, report
    assert sum(row["max_vertex_motion_m"] > 0.02 for row in report.values()) >= 3, report

    isolated = {}
    for name, active, anchor, angle in (
        ("Costume.arms", "forearm.L", "upper_arm.L", 52),
        ("Costume.legs", "shin.R", "thigh.R", 36),
    ):
        obj = bpy.data.objects[name]
        delta = [
            (a - b).length
            for a, b in zip(rest[name], pose([(active, 0, angle)])[name], strict=True)
        ]
        target, proximal = (obj.vertex_groups[x].index for x in (active, anchor))
        by_group = {}
        for vertex, moved in zip(obj.data.vertices, delta, strict=True):
            assert len(vertex.groups) == 1 and vertex.groups[0].weight == 1.0
            index = vertex.groups[0].group
            by_group[index] = max(moved, by_group.get(index, 0.0))
        assert by_group[target] > 0.02 and by_group[proximal] < 2e-6, by_group
        assert all(value < 2e-6 for group, value in by_group.items() if group != target), by_group
        isolated[name] = {obj.vertex_groups[g].name: value for g, value in by_group.items()}

    return {"combined": report, "isolated": isolated}


if __name__ == "__main__":
    Path(sys.argv[-1]).write_text(json.dumps(inspect(), indent=2))
