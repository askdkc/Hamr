"""Blender-only staged batch binding of registered costume materials."""

import hashlib
import json
import struct
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))
from materials_blender import make_material


def topology(mesh):
    """Hash exact base coordinates and polygon indices across a save/reopen."""
    digest = hashlib.sha256()
    for v in mesh.vertices:
        digest.update(struct.pack("<3f", *v.co))
    for p in mesh.polygons:
        digest.update(struct.pack("<I", len(p.vertices)))
        digest.update(struct.pack("<" + "I" * len(p.vertices), *p.vertices))
    return digest.hexdigest()


def apply(request_path):
    config = json.loads(request_path.read_bytes())
    root = request_path.parent
    bpy.ops.wm.open_mainfile(filepath=config["source"], load_ui=False, use_scripts=False)
    mesh_requests = config["objects"]
    for row in mesh_requests:
        obj = bpy.context.scene.objects.get(row["object"])
        if (
            obj is None
            or obj.type != "MESH"
            or obj.library
            or obj.data.library
            or obj.override_library
            or obj.hide_render
            or not obj.data.polygons
        ):
            raise ValueError(f"Expected a visible editable mesh: {row['object']}")
        if obj.get("astrally_id") not in (None, row["owner"]):
            raise ValueError(f"Existing part owner differs: {obj.name}")
        if row["uv_required"] and not obj.data.uv_layers.active:
            raise ValueError(f"No authored UV: {obj.name}")
        row["topology_sha256"] = topology(obj.data)

    mats = {}
    for recipe in config["records"]:
        mat, _ = make_material(recipe)
        mats[mat.name] = mat
    for row in mesh_requests:
        obj = bpy.context.scene.objects[row["object"]]
        # Rebinding shared mesh data would silently re-style an unregistered actor or prop.
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        mat = mats[row["material"]]
        if mat.get("finish") != row["finish"]:
            raise ValueError(f"material finish mismatch: {mat.name}")
        if row["repeat_mm"] is not None and mat.get("repeat_mm") != row["repeat_mm"]:
            raise ValueError(f"material pitch differs from pinned brief: {mat.name}")
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        obj.material_slots[0].link = "DATA"
        for p in obj.data.polygons:
            p.material_index = 0
        obj["astrally_id"] = row["owner"]
    scene_path = root / "costume-styled.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_path), compress=True, relative_remap=True)
    bpy.ops.wm.open_mainfile(filepath=str(scene_path), load_ui=False, use_scripts=False)
    for row in mesh_requests:
        obj = bpy.context.scene.objects.get(row["object"])
        slots = [s.material.name if s.material else None for s in obj.material_slots] if obj else []
        if (
            obj is None
            or slots != [row["material"]]
            or obj.get("astrally_id") != row["owner"]
            or topology(obj.data) != row["topology_sha256"]
        ):
            raise RuntimeError(f"staged scene did not reopen intact: {row['object']}")
    with (root / "style-evidence.json").open("x", encoding="utf-8") as f:
        json.dump(
            {"blender": bpy.app.version_string, "applied": mesh_requests, "reopened": True},
            f,
            ensure_ascii=False,
            indent=2,
        )


if __name__ == "__main__":
    apply(Path(sys.argv[sys.argv.index("--") + 1]))
