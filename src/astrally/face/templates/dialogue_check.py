"""Compare cheek placement with the ordinary mouth from both sides."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dialogue
import hair
import look
import preview


def check(src, out):
    bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    root = bpy.data.objects["Face Controls"]
    preview.stop(root)
    hair.select(None)
    preview.pose(root, {"O": 0.64})
    if src.stem == "J08":
        for i, a in enumerate([0, 48, 75, 90]):
            preview.shot(out, "base" + str(i), (a, 0), width=2.27, z=-0.22, dim=560, samples=8)
    strip = dialogue.install(root, bpy.context.scene.camera)
    poses = []
    for i, a in enumerate([0, 48, 75, 90, -90]):
        look.camera(bpy.context.scene, a, 0, width=2.27, z=-0.22)
        preview.pose(root, {"O": 0.64})
        if src.stem == "J08" or i >= 3:
            preview.shot(out, src.stem + str(i), (a, 0), width=2.27, z=-0.22, dim=560, samples=8)
        if i < 3:
            continue
        bpy.context.view_layer.update()
        weights = strip.data.shape_keys.key_blocks
        if weights["Cheek.L" if a > 0 else "Cheek.R"].value < 0.99:
            raise ValueError((a, weights["Cheek.L"].value, weights["Cheek.R"].value))
        for mode in "AIUEO":
            preview.pose(root, {mode: 1})
            ev = strip.evaluated_get(bpy.context.evaluated_depsgraph_get())
            p = np.array([v.co[:] for v in ev.data.vertices])
            if not np.isfinite(p).all() or p[:, 1].min() <= -1.249:
                raise ValueError(f"{src.stem}: {a} {mode} missed cheek")
            poses.append([a, mode, float(np.ptp(p[:, 1])), float(np.ptp(p[:, 2]))])
        preview.pose(root, {"O": 0.64})
    return poses


if __name__ == "__main__":
    folder, out = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    records = {p.stem: check(p.resolve(), out) for p in sorted(folder.glob("J??.blend"))}
    (out / "width-height.json").write_text(json.dumps(records, indent=2) + "\n")
