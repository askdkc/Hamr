"""Render comparisons, nine views or a 120 Hz state sequence from saved Blender files."""

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hair
import look
import sculpt

VIEWS = [(0, 0), (-45, 0), (45, 0), (-90, 0), (90, 0), (0, 22), (45, 22), (0, -22), (-45, -22)]
POSES = (
    [
        {},
        dict(Smile=1),
        {"Blink.L": 1, "Blink.R": 1},
        dict(Angry=1),
        dict(Sad=1),
        dict(Surprise=1),
        {"Smirk": 1, "Brow.L": 0.78, "Blink.R": 0.27},
    ]
    + [{a: 1} for a in "AIUEO"]
    + [
        {"Smile": 1, "Blink.L": 1, "Blink.R": 1},
        {"GazeX": 1, "GazeY": -0.72, "Brow.R": 1, "Blink.L": 1},
        {"Angry": 1, "E": 1, "Brow.L": -0.4},
    ]
)


def stop(root):
    root.animation_data_clear()
    root.rotation_euler = (0, 0, 0)
    for o in root.children:
        if o.name.startswith("Hair.") and o.type == "MESH" and o.data.shape_keys:
            keys = o.data.shape_keys
            keys.animation_data_clear()
            for b in keys.key_blocks:
                if b.name.startswith("Lag."):
                    b.value = 0.0
    pose(root, {})


def pose(root, values):
    for n in sculpt.EXPRESSION + sculpt.EYES + sculpt.VOWELS:
        root[n] = float(values.get(n, 0))
    root.update_tag()
    bpy.context.view_layer.update()


def shot(folder, name, angle=(0, 0), lens=85, width=3.14, z=0.018, dim=480, samples=5):
    s = bpy.context.scene
    look.camera(s, *angle, lens, width, z)
    s.cycles.samples = samples
    s.render.resolution_x = s.render.resolution_y = dim
    s.render.filepath = str(folder / (name + ".png"))
    bpy.ops.render.render(write_still=True)


def wire():
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH" or ob.hide_render:
            continue
        mesh = ob.data
        if ob.modifiers.get("Curvature"):
            ob.modifiers["Curvature"].show_render = False
        mat = bpy.data.materials.new("Cage")
        emit = look.surface(mat, look.rgb("f5f8fa"), False)
        t = mat.node_tree
        node = look.link(t, "Wireframe", -540, 0, 0.53)
        node.use_pixel_size = True
        c = look.link(
            t, "MixRGB", -260, 0, node.outputs[0], (0.8, 0.9, 1, 1), (0.013, 0.07, 0.135, 1)
        )
        t.links.new(c.outputs[0], emit.inputs[0])
        mesh.materials[0] = mat


def stills(folder, root, quick):
    stop(root)
    for slot in ["A", None, "B"]:
        hair.select(slot)
        for j, angle in enumerate(VIEWS[: (2 if quick else 9)]):
            shot(folder, (slot or "bare") + str(j), angle)
    if quick:
        return
    hair.select("A")
    shot(folder, "stress", (37, -10), lens=30)
    shot(folder, "detail", width=1.55, z=-0.22, dim=768, samples=10)
    for j, values in enumerate(POSES):
        pose(root, values)
        shot(folder, f"pose{j:02d}", width=2.25, z=-0.18)
    pose(root, {})
    hair.select(None)
    mat = bpy.data.materials["Apricot"]
    look.surface(mat, look.rgb("ffe2ca"))
    im = look.pigment("936041")
    for obj in root.children:
        if obj.name.startswith("Studio Head.eye"):
            for n in obj.data.materials[0].node_tree.nodes:
                if n.type == "TEX_IMAGE":
                    n.image = im
    shot(folder, "common")
    wire()
    shot(folder, "wire", (28, 0), width=2.55, dim=768, samples=8)


def capture(folder, src, mode):
    bpy.ops.wm.open_mainfile(filepath=str(src.resolve()), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    scene.render.image_settings.color_mode = "RGB"
    out = folder / src.stem
    out.mkdir(exist_ok=True, parents=True)
    if src.stem == "Studio":
        look.studio(scene)
        sculpt.original(scene)
        for i, a in enumerate(VIEWS):
            shot(out, "bare" + str(i), a, samples=10)
    elif mode == "clip":
        scene.render.use_simplify = True
        scene.render.simplify_subdivision_render = 1
        scene.cycles.samples = 3
        scene.render.resolution_x = scene.render.resolution_y = 384
        scene.render.filepath = str(out / "frame-######")
        scene.render.image_settings.compression = 8
        bpy.ops.render.render(animation=True)
    else:
        stills(out, bpy.data.objects["Face Controls"], mode == "quick")


if __name__ == "__main__":
    mode, dest, *files = sys.argv[sys.argv.index("--") + 1 :]
    for path in files:
        capture(Path(dest).resolve(), Path(path), mode)
