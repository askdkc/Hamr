"""Detach the performance from a verified source, apply identity and reopen the result."""

import hashlib
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contacts
import dialogue
import hair
import preview


def check(scene, job):
    if scene["family"] != job["family"] or scene["template"] != job["id"]:
        raise ValueError("Incompatible template")
    root = scene.objects["Face Controls"]
    if len(scene.objects["Studio Head"].data.vertices) != 4118:
        raise ValueError("Head topology changed")
    for obj in root.children:
        if obj.type not in ("MESH", "CURVE"):
            continue
        if obj.name.startswith("Hair.") and (obj["cut"] == job["hair"]) == obj.hide_render:
            raise ValueError("Lost hair switch")
        if (
            obj.data.shape_keys
            and obj.data.shape_keys.animation_data
            and any(not f.driver.is_valid for f in obj.data.shape_keys.animation_data.drivers)
        ):
            raise ValueError("Unresolved driver " + obj.name)
    for key, value in job["identity"].items():
        if abs(root[key] - value) > 1e-5:
            raise ValueError("Lost slider " + key)
    cuts = [o for o in root.children if o.name.startswith("Hair.") and not o.hide_render]
    parts = [scene.objects[name] for name in contacts.CONTACT_PARTS]
    if cuts:
        hit = next(contacts._check_pairs(root, cuts, parts, "derived"), None)
        if hit:
            raise ValueError(f"Hair fit needs adjustment: {hit}")
    if root.animation_data:
        raise ValueError("Unexpected performance")
    if sum(o.name.startswith("Studio Head.eye") for o in root.children) != 2:
        raise ValueError("Eye pair missing")


def derive(src, out, job):
    if hashlib.sha256(src.read_bytes()).hexdigest() != job["sha256"] or out.exists():
        raise ValueError("Changed source or existing destination")
    bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    root = scene.objects["Face Controls"]
    preview.stop(root)
    if job.get("dialogue"):
        dialogue.install(root, scene.camera)
    if job.get("short"):
        hair.above_shoulders(root)
    hair.select(None if job["hair"] == "none" else job["hair"], root)
    for name, v in job["identity"].items():
        if not name.startswith("ID.") or name not in root or not -1 <= v <= 1:
            raise ValueError("Invalid identity control")
        root[name] = v
    scene["derivation"] = json.dumps(job)
    scene["status"] = "candidate"
    scene.frame_set(1)
    root.update_tag()
    bpy.context.view_layer.update()
    check(scene, job)
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    bpy.ops.wm.open_mainfile(filepath=str(out), load_ui=False, use_scripts=False)
    check(bpy.context.scene, job)


if __name__ == "__main__":
    src, out, job = sys.argv[sys.argv.index("--") + 1 :]
    derive(Path(src), Path(out), json.loads(job))
