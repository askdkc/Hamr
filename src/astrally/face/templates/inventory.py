"""Record source geometry and dependencies without saving any source file."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def observe(obj):
    d = obj.data
    row = dict(
        name=obj.name,
        type=obj.type,
        parent=obj.parent.name if obj.parent else None,
        scale=list(obj.scale),
        size=list(obj.dimensions),
        modifiers=[m.type for m in obj.modifiers],
    )
    if hasattr(d, "materials"):
        row.update(materials=[m.name if m else None for m in d.materials])
    if obj.type == "MESH":

        def extract(seq, key, dtype, k):
            arr = np.empty(len(seq) * k, dtype=dtype)
            seq.foreach_get(key, arr)
            return hashlib.sha256(arr.tobytes()).hexdigest()

        row.update(
            vertices=len(d.vertices),
            faces=len(d.polygons),
            custom_normals=d.has_custom_normals,
            xyz=extract(d.vertices, "co", "f", 3),
            indices=extract(d.loops, "vertex_index", "i", 1),
            uv=[u.name for u in d.uv_layers],
            keys=list(d.shape_keys.key_blocks.keys()) if d.shape_keys else [],
            groups=len(obj.vertex_groups),
            colors=list(d.color_attributes.keys()),
        )
    if obj.type == "ARMATURE":
        row.update(bones=len(d.bones))
    return row


def audit(p):
    bpy.ops.wm.open_mainfile(filepath=str(p.resolve()), load_ui=False, use_scripts=False)
    return dict(
        file=p.name,
        sha256=digest(p),
        units=bpy.context.scene.unit_settings.scale_length,
        images=[
            dict(name=i.name, packed=bool(i.packed_file), size=list(i.size))
            for i in bpy.data.images
            if i.type == "IMAGE"
        ],
        objects=[observe(o) for o in bpy.context.scene.objects],
    )


if __name__ == "__main__":
    dest, *files = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    dest.mkdir(exist_ok=True, parents=True)
    for src in files:
        (dest / (src.stem + ".json")).write_text(
            json.dumps(audit(src), ensure_ascii=False, indent=1)
        )
