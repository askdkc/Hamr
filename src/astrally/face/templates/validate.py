"""Audit the official base, test exact topology and controls on untrusted-script-disabled copies."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preview
import sculpt


def fingerprint(ob):
    data = ob.data
    loops = np.empty(len(data.loops), "i")
    data.loops.foreach_get("vertex_index", loops)
    uv = np.empty(len(loops) * 2, "f")
    data.uv_layers.active.data.foreach_get("uv", uv)
    return dict(
        vertices=len(data.vertices),
        polygons=len(data.polygons),
        uv=hashlib.sha256(uv.tobytes()).hexdigest(),
        corners=hashlib.sha256(loops.tobytes()).hexdigest(),
    )


def verify(src, reference):
    bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    root = scene.objects["Face Controls"]
    if not root.animation_data.action or scene["template"] != src.stem:
        raise ValueError(src.name)
    head = scene.objects["Studio Head"]
    for name, info in reference.items():
        if fingerprint(scene.objects[name]) != info:
            raise ValueError("Topology/UV mismatch " + name)
    if not head.data.has_custom_normals:
        raise ValueError("Lost facial normals")
    if not all(im.packed_file for im in bpy.data.images if im.type == "IMAGE"):
        raise ValueError("Unpacked image")
    # bpy objects iterate custom property names through keys().
    channels = {k: float(root[k]) for k in root.keys() if k.startswith("ID.")}  # noqa: SIM118
    if len(channels) != 12:
        raise ValueError("Missing identity")
    samples = {}
    for f in (1, 19, 34, 56, 80, 104, 128, 152, 205, 240, 56, 1):
        scene.frame_set(f)
        if any(root[k] != v for k, v in channels.items()):
            raise ValueError("Animated identity")
        pos = sculpt.coordinates(head.evaluated_get(bpy.context.evaluated_depsgraph_get()).data)
        if not np.isfinite(pos).all():
            raise ValueError("Invalid evaluated head")
        if f in samples and np.max(abs(samples[f] - pos)) > 1e-5:
            raise ValueError("Reseek drift")
        samples[f] = pos
    preview.stop(root)
    keys = head.data.shape_keys.key_blocks
    for mode in sculpt.EXPRESSION + sculpt.VOWELS + ["Blink.L", "Blink.R"]:
        preview.pose(root, {mode: 1})
        if keys[mode].value < 0.999:
            raise ValueError("Inactive " + mode)
    preview.pose(root, dict.fromkeys(sculpt.VOWELS, 1.0))
    if abs(sum(keys[m].value for m in sculpt.VOWELS) - 1) > 1e-5:
        raise ValueError("Vowel mix")
    for sign in (-1.0, 1.0):
        for k in channels:
            root[k] = sign
        preview.pose(root, {"Smile": 1, "Blink.L": 1, "Blink.R": 1})
        if keys["Happy.L"].value != 1 or keys["ID.Jaw"].value != sign:
            raise ValueError("Corrective not driven")
        for ob in root.children:
            if ob.type not in ("MESH", "CURVE"):
                continue
            ks = ob.data.shape_keys
            if (
                ks
                and ks.animation_data
                and any(not fc.driver.is_valid for fc in ks.animation_data.drivers)
            ):
                raise ValueError("Invalid driver " + ob.name)
    return dict(
        sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
        keys=len(keys),
        controls=sorted(channels),
        tested_frames=list(samples),
        head_sha256=hashlib.sha256(sculpt.coordinates(head.data).tobytes()).hexdigest(),
    )


def run(folder, out):
    src = folder / "Studio.blend"
    bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    reference = {o.name: fingerprint(o) for o in bpy.context.scene.objects}
    report = {p.stem: verify(p, reference) for p in sorted(folder.glob("J??.blend"))}
    if len(report) != 10 or len({r["head_sha256"] for r in report.values()}) != 10:
        raise ValueError("Expected ten distinct heads")
    with out.open("x") as stream:
        json.dump(dict(original=reference, models=report), stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    run(*[Path(p).resolve() for p in sys.argv[sys.argv.index("--") + 1 :]])
