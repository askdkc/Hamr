"""Isolate the official CC0 head and eyes from Blender Studio's Human Base Meshes 1.0."""

import hashlib
import sys
from pathlib import Path

import bpy

PIN = "660e245812ef56768bc71293bd4c8bc1fd19a63710e16aafc8258a7351cbc35e"


def extract(src, dest):
    if dest.exists() or hashlib.sha256(src.read_bytes()).hexdigest() != PIN:
        raise ValueError("Check bundle revision and destination")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with bpy.data.libraries.load(str(src), link=False) as (_, data):
        data.collections = ["Head - Stylized"]
    asset = data.collections[0]
    if (asset.asset_data.license, asset.asset_data.author) != ("CC0", "Julien Kaspar"):
        raise ValueError("Unexpected license or author")
    scene = bpy.context.scene
    scene.collection.children.link(asset)
    bpy.context.view_layer.update()
    transform = asset.objects["GEO-head_stylized"].matrix_world.inverted()
    for ob in list(asset.objects):
        data = ob.data.copy()
        data.transform(transform @ ob.matrix_world)
        item = bpy.data.objects.new(ob.name.replace("GEO-head_stylized", "Studio Head"), data)
        scene.collection.objects.link(item)
        data.polygons.foreach_set("use_smooth", [True] * len(data.polygons))
        data.update()
    scene.collection.children.unlink(asset)
    bpy.data.collections.remove(asset)
    bpy.data.orphans_purge(do_recursive=True)
    scene["origin"] = PIN
    scene["author"] = "Julien Kaspar • Blender Studio / Head - Stylized • CC0"
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True)


if __name__ == "__main__":
    extract(*[Path(p).resolve() for p in sys.argv[sys.argv.index("--") + 1 :]])
