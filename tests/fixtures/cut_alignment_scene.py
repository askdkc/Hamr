"""Build an editable Blender shot for the CLI test. Art is computed independently."""

import math
import sys

import bpy


def plane(name, x0, x1, y0, y1, z):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def camera(name, angle):
    data = bpy.data.cameras.new(name)
    data.type, data.ortho_scale = "ORTHO", 4
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = (8 * math.sin(angle), 0, 8 * math.cos(angle))
    obj.rotation_euler.y = angle
    return obj


bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
scene = bpy.context.scene
scene.render.resolution_x = scene.render.resolution_y = 32
scene.render.fps = 24
scene.camera = camera("Production", 0)
camera("Holdout", math.pi / 6)
same_eye = camera("SameEye", math.pi / 6)
same_eye.data.type = "PERSP"
same_eye.location = scene.camera.location
plane("Back", -1, 1, -1, 1, 0)
front = plane("Front", 0, 1.375, -0.5, 0.5, 0.5)
front.location.x = 0
front.keyframe_insert(data_path="location", frame=7)
front.location.x = 0.125
front.keyframe_insert(data_path="location", frame=8)
covered = plane("Covered", 0.25, 0.5, -0.125, 0.125, 0.1)
point = bpy.data.objects.new("Point", None)
point.parent = front
point.location = (0.3125, 0.125, 0.5)
bpy.context.collection.objects.link(point)
back_point = bpy.data.objects.new("BackPoint", None)
back_point.location = (0.3125, 0.125, 0)
bpy.context.collection.objects.link(back_point)
scene.frame_set(7)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
