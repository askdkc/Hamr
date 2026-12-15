"""Frame the four original Mint assets without changing their meshes or materials."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hair
import look
import preview


def run(source, dest):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    look.studio(scene)
    with bpy.data.libraries.load(str(source), link=False) as (_, data):
        data.objects = [item[0] for item in hair._CUTS.values()]
    for key, ob in zip(hair._CUTS, data.objects, strict=True):
        scene.collection.objects.link(ob)
        bpy.context.view_layer.update()
        center = sum((Vector(co) for co in ob.bound_box), Vector()) / 8
        ob.location = -center
        for j, angle in enumerate(preview.VIEWS):
            preview.shot(dest, f"{key}-{j}", angle, samples=10)
        scene.collection.objects.unlink(ob)


if __name__ == "__main__":
    run(*[Path(p).resolve() for p in sys.argv[sys.argv.index("--") + 1 :]])
