"""Build pinned candidates in Blender. Never writes into input assets."""

import hashlib
import json
import sys
from dataclasses import asdict
from math import radians
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hair
import look
import sculpt

HERE = Path(__file__).resolve().parent


def show(root):
    s = bpy.context.scene
    for f, y, p in [
        (1, 0, 0),
        (26, -26, 6),
        (47, -26, 6),
        (94, 43, -7),
        (121, 43, -7),
        (162, -14, 3),
        (195, 0, 0),
        (241, 0, 0),
    ]:
        root.rotation_euler = (radians(p), 0, radians(y))
        root.keyframe_insert("rotation_euler", frame=f)
    for name, keys in {
        "Blink.L": [(11, 0), (18, 1), (21, 1), (30, 0), (135, 0), (142, 1), (150, 0)],
        "Blink.R": [(12, 0), (19, 1), (21, 1), (30, 0), (135, 0), (142, 1), (150, 0)],
        "GazeX": [(1, 0), (10, 0.66), (39, 0.66), (51, -0.73), (113, -0.73), (128, 0.82), (174, 0)],
        "GazeY": [(1, 0), (37, 0.4), (75, -0.3), (166, 0)],
        "Brow.L": [(1, 0), (30, 0.54), (50, 0)],
        "Surprise": [(1, 0), (34, 0.69), (50, 0)],
        "Smile": [(1, 0), (96, 0.35), (119, 0), (174, 0), (202, 1), (218, 1), (241, 0)],
        "Smirk": [(1, 0), (129, 0.65), (160, 0)],
        **{
            n: [(45 + j * 24, 0), (56 + j * 24, 0.96), (68 + j * 24, 0)]
            for j, n in enumerate("AIUEO")
        },
    }.items():
        for f, v in keys:
            root[name] = float(v)
            root.keyframe_insert(data_path=f'["{name}"]', frame=f)
    root.animation_data.action.name = "Studio • turn and speak • 120 Hz"
    s.frame_set(1)


def build(i, folder, mint):
    path = folder / f"J{i:02d}.blend"
    if not 1 <= i <= 10:
        raise ValueError("Select J01 to J10 and bundled Mint asset")
    if path.exists():
        raise FileExistsError(path)
    bpy.ops.wm.open_mainfile(
        filepath=str(HERE / "data/Studio.blend"), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    d = sculpt.CAST[i - 1]
    root = bpy.data.objects.new("Face Controls", None)
    scene.collection.objects.link(root)
    head = sculpt.fit(root, d)
    look.studio(scene)
    sculpt.profile(root, scene.camera)
    scene.render.filepath = "//render/"
    scene.render.image_settings.color_mode = "RGB"
    show(root)
    styles = {}
    if mint:
        styles = hair.fit(i, root, head, source=mint)
        for ob in root.children:
            if ob.name.startswith("Hair."):
                ob.hide_viewport = False
        hair.bake(root, 120, 241)
        hair.select("A")
    scene.frame_set(1)
    scene["family"] = "StudioHead/1"
    scene["template"] = path.stem
    scene["status"] = "candidate"
    scene["name"] = d.name
    scene["hair"] = json.dumps(styles, ensure_ascii=False)
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            sp = area.spaces.active
            sp.region_3d.view_perspective = "CAMERA"
            sp.overlay.show_overlays = False
            sp.shading.color_type = "MATERIAL"
            sp.shading.type = "MATERIAL"
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = root
    root.select_set(True)
    bpy.data.orphans_purge(do_recursive=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)
    info = dict(
        version="astrally.face/1",
        revision="1.1.2",
        id=path.stem,
        family=scene["family"],
        status="candidate",
        design=asdict(d),
        hair=styles,
        source=scene["origin"],
        studio=hashlib.sha256((HERE / "data/Studio.blend").read_bytes()).hexdigest(),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    path.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    folder, source, *ids = sys.argv[sys.argv.index("--") + 1 :]
    folder = Path(folder).resolve()
    folder.mkdir(exist_ok=True, parents=True)
    for i in map(int, ids or range(1, 11)):
        build(i, folder, Path(source).resolve() if source != "-" else None)
