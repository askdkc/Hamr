"""Save and verify the two-sided dialogue study with an editable 120 Hz turn."""

import sys
from math import radians
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dialogue
import hair
import look
import preview


def study(src, out):
    if out.exists():
        raise FileExistsError(out)
    bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    root = scene.objects["Face Controls"]
    preview.stop(root)
    dialogue.install(root, scene.camera)
    for f, yaw in [
        (1, 0),
        (13, 0),
        (85, -90),
        (148, -90),
        (221, 0),
        (294, 90),
        (365, 90),
        (465, 0),
        (481, 0),
    ]:
        root.rotation_euler.z = radians(yaw)
        root.keyframe_insert("rotation_euler", frame=f)
    for mode, frames in {
        "O": [30, 95, 201, 302, 448],
        "I": [61, 118, 244, 328],
        "A": [142, 267, 355],
        "U": [170, 384],
        "E": [222, 414],
        "Blink.L": [72, 259, 407],
        "Blink.R": [73, 260, 407],
    }.items():
        for f in frames:
            span = 9 if mode.startswith("B") else 13
            for frame, v in [(f - span, 0), (f, 1 if span == 9 else 0.79), (f + span, 0)]:
                root[mode] = float(v)
                root.keyframe_insert(data_path=f'["{mode}"]', frame=frame)
    scene.frame_end = 480
    for obj in root.children:
        if obj.name.startswith("Hair."):
            obj.hide_viewport = False
    hair.bake(root, 120, 481)
    hair.select("A", root)
    look.camera(scene, width=2.93, z=0.0)
    scene.frame_set(1)
    scene["status"] = "candidate"
    scene["study"] = "Dialogue"
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    bpy.ops.wm.open_mainfile(filepath=str(out), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    keys = s.objects["Dialogue • cheek"].data.shape_keys.key_blocks
    for f, side in [(1, None), (95, "L"), (221, None), (302, "R"), (480, None)]:
        s.frame_set(f)
        for label in ["L", "R"]:
            value = keys["Cheek." + label].value
            if abs(value - float(side == label)) > 0.001:
                raise ValueError((f, label, value))


if __name__ == "__main__":
    study(*[Path(p).resolve() for p in sys.argv[sys.argv.index("--") + 1 :]])
