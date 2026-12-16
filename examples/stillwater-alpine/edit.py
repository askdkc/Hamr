"""Create the camera-animated artist copy from the board renderer's locked source."""

from pathlib import Path
from runpy import run_path

import bpy as b

s = b.context.scene
root = b.data.objects["Travel • inverse camera dolly"]
cam = s.camera
s.frame_set(1)
start = cam.location.copy()
s.frame_set(48)
displacement = root.location.copy()
root.animation_data_clear()
root.location = (0, 0, 0)
root.name = "Stillwater • landscape origin"
b.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
for frame, loc in [(1, start), (48, start - displacement)]:
    cam.location = loc
    cam.keyframe_insert(data_path="location", frame=frame)
b.data.objects["03 • Lantern"].data.lens = 37
s.frame_set(1)
s.render.resolution_x = 1920
s.render.resolution_y = 960
survey = run_path(str(Path(__file__).with_name("pilings.py")))["waterline"]
b.context.view_layer.update()
survey(s, True)
b.context.view_layer.update()
survey(s)
s.render.filepath = "//frames/Crossing-"
s.cycles.samples = 64
s.render.use_persistent_data = True
s["Shot notes"] = (
    "Animated camera 01 / 24 fps. Other cameras are still studies of the same set. "
    "The water material carries its own animated drift."
)
b.ops.wm.save_as_mainfile(filepath=str(Path("Stillwater Alpine.blend").resolve()), compress=True)
