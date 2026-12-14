"""Single background Blender job. Keep authored objects and instance static assemblies."""

import json
import math
import sys
from pathlib import Path

import bpy


def finished(result):
    if "FINISHED" not in result:
        raise RuntimeError(f"Blender operator failed: {result}")


def import_solid(path, name):
    before = set(bpy.data.objects)
    bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection
    finished(bpy.ops.import_scene.gltf(filepath=path, import_pack_images=True))
    items = set(bpy.data.objects) - before
    if not items or any(item.type not in {"EMPTY", "MESH"} for item in items):
        raise ValueError(f"Expected a static assembly for {name}")
    collection = bpy.data.collections.new(name)
    for item in items:
        for owner in list(item.users_collection):
            owner.objects.unlink(item)
        collection.objects.link(item)
    return collection


def dimensions(collection):
    low, high = [math.inf] * 3, [-math.inf] * 3
    for obj in collection.objects:
        if obj.type != "MESH":
            continue
        if not obj.data.polygons:
            raise ValueError(f"Empty mesh: {obj.name}")
        matrix = obj.matrix_world
        for vertex in obj.data.vertices:
            for axis, value in enumerate(matrix @ vertex.co):
                if not math.isfinite(value):
                    raise ValueError(f"Non-finite geometry: {obj.name}")
                low[axis] = min(low[axis], value)
                high[axis] = max(high[axis], value)
    return [b - a for a, b in zip(low, high, strict=True)]


def master_signature(parts):
    signature = {}
    for part in parts.values():
        for name in part["objects"]:
            if name not in bpy.context.scene.objects:
                raise ValueError(f"Missing master object: {name}")
            obj = bpy.context.scene.objects[name]
            keys = getattr(obj.data, "shape_keys", None)
            action = obj.animation_data and obj.animation_data.action
            signature[name] = (
                obj.type,
                tuple(obj.data.bones.keys()) if obj.type == "ARMATURE" else (),
                tuple(keys.key_blocks.keys()) if keys else (),
                tuple(slot.name for slot in obj.material_slots),
                action.name if action else None,
            )
    return signature


def build(parts):
    collections, instances = {}, {}
    for name, part in parts.items():
        if "glb" not in part:
            continue
        path = part["glb"]
        if path not in collections:
            collections[path] = import_solid(path, name)
        collection = collections[path]
        instances[name] = []
        for pos in part["positions_m"] or [[0, 0, 0]]:
            obj = bpy.data.objects.new(name, None)
            obj.instance_type = "COLLECTION"
            obj.instance_collection = collection
            obj.location = pos
            bpy.context.scene.collection.objects.link(obj)
            instances[name].append((obj.name, collection.name, pos))
    return instances


def inspect(parts, instances, original):
    if master_signature(parts) != original:
        raise ValueError("Master object bindings changed during assembly")
    sizes, counts = {}, {}
    for name, rows in instances.items():
        part = parts[name]
        for label, group, position in rows:
            obj = bpy.context.scene.objects[label]
            if (
                obj.instance_type != "COLLECTION"
                or obj.instance_collection.name != group
                or any(
                    not math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
                    for a, b in zip(obj.location, position, strict=True)
                )
            ):
                raise ValueError(f"Lost instance or placement: {label}")
            if group not in sizes:
                sizes[group] = dimensions(obj.instance_collection)
        counts[name] = len(rows)
        size = sizes[rows[0][1]]
        if any(abs(a - b) > part["tolerance_m"] for a, b in zip(size, part["size_m"], strict=True)):
            raise ValueError(f"{name}: expected size_m {part['size_m']}, measured {size}")
    return dict(
        size_m=sizes,
        placements=counts,
        master_objects=sorted(original),
        blender=bpy.app.version_string,
    )


def main():
    request, draft, audit = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    job = json.loads(request.read_text())
    if job["master"]:
        finished(bpy.ops.wm.open_mainfile(filepath=job["master"], load_ui=False, use_scripts=False))
    else:
        finished(bpy.ops.wm.read_factory_settings(use_empty=True))
    if bpy.context.scene.unit_settings.scale_length != 1:
        raise ValueError("Expected a metre-scale Blender master")
    parts = job["parts"]
    original = master_signature(parts)
    instances = build(parts)
    finished(bpy.ops.wm.save_as_mainfile(filepath=str(draft), relative_remap=True))
    finished(bpy.ops.wm.open_mainfile(filepath=str(draft), load_ui=False, use_scripts=False))
    audit.write_text(json.dumps(inspect(parts, instances, original), allow_nan=False))


if __name__ == "__main__":
    main()
