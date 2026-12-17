"""Tiny original GLB fixture with Humanoit's documented joint naming, no vendor asset."""
import sys

import bpy

source, *flags = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
rig = bpy.data.objects.new("Skeleton", bpy.data.armatures.new("Skeleton"))
bpy.context.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
rig.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")

vertices, faces, assignments = [], [], {}


def add_bone(name, head, tail, parent=None):
    bone = rig.data.edit_bones.new(name)
    bone.head, bone.tail, bone.parent = head, tail, parent
    return bone


def patch(name, x, y, z, assign=None):
    i = len(vertices)
    vertices.extend([(x, y, z), (x + 0.005, y, z), (x, y + 0.005, z)])
    faces.append((i, i + 1, i + 2))
    assignments.setdefault(assign or name, []).extend(range(i, i + 3))


for side, dx in (("l", 0.15), ("r", -0.15)):
    wrist = add_bone(f"hand_{side}", (dx, 0, 0), (dx, 0.03, 0))
    patch(wrist.name, dx, 0.014, 0.004)
    for j, digit in enumerate(("thumb", "index", "middle", "ring", "pinky")):
        x = dx + (j - 2) * 0.013
        parent = wrist
        for k in range(1, 4):
            y = 0.025 + k * 0.022
            name = f"{digit}_{k:02}_{side}"
            parent = add_bone(name, (x, y, 0), (x, y + 0.022, 0), parent)
            patch(name, x, y + 0.01, 0.006,
                  assign=wrist.name if flags == ["no-weight"] and name == "pinky_03_r" else None)

if flags == ["cross-weight"]:
    bleed = assignments["index_03_l"][0]
    assignments["index_03_r"].append(bleed)

bpy.ops.object.mode_set(mode="OBJECT")
mesh = bpy.data.meshes.new("Fitted body")
mesh.from_pydata(vertices, [], faces)
mesh.update()
obj = bpy.data.objects.new("Fitted body", mesh)
bpy.context.collection.objects.link(obj)
obj.parent = rig
for group, ids in assignments.items():
    obj.vertex_groups.new(name=group).add(ids, 1.0, "REPLACE")
obj.modifiers.new("Skin", "ARMATURE").object = rig
motion = rig.pose.bones["index_02_l"]
motion.rotation_mode = "XYZ"
for frame, angle in ((1, 0.0), (9, 0.35)):
    motion.rotation_euler.x = angle
    motion.keyframe_insert(data_path="rotation_euler", frame=frame)
rig.animation_data.action.name = "Fixture bend"
bpy.context.scene.frame_set(1)
bpy.ops.export_scene.gltf(filepath=source, export_format="GLB", export_skins=True)
