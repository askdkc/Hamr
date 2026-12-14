"""Export one artist-authored Blender Curves object to renderer-neutral style paths."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    target, object_name, axes = sys.argv[-3:]
    obj = bpy.context.scene.objects.get(object_name)
    if obj is None or obj.type != "CURVES":
        raise ValueError("named object must be a Blender Curves object")
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = evaluated.data
    n = len(data.curves)
    p = data.curves[0].points_length if n else 0
    if not 1 <= n <= 4096 or not 4 <= p <= 128 or len(data.position_data) != n * p:
        raise ValueError("style guide point/curve count outside packet limits")
    if any(c.points_length != p for c in data.curves):
        raise ValueError("style curves must have equal points per curve")
    pos = np.empty((n * p, 3), np.float32)
    data.position_data.foreach_get("vector", pos.ravel())
    matrix = np.array(evaluated.matrix_world)
    if not np.allclose(matrix[3], [0.0, 0.0, 0.0, 1.0]):
        raise ValueError("expected affine curve transform")
    units = bpy.context.scene.unit_settings.scale_length
    world = (pos @ matrix[:3, :3].T + matrix[:3, 3]) * units
    if axes == "blender-z-up":
        world = world[:, [0, 2, 1]] * [1, 1, -1]
    elif axes != "xyz":
        raise ValueError("unknown source axes")
    source = Path(bpy.data.filepath)
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    out = dict(
        version="astrally.groom-styles/1",
        object=object_name,
        source_file=source.name,
        source_sha256=digest.hexdigest(),
        units="metres",
        source_axes=axes,
        axes="right-up-toward",
        positions_m=world.reshape(n, p, 3).tolist(),
    )
    with Path(target).open("x", encoding="utf8") as stream:
        json.dump(out, stream, allow_nan=False, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
