"""Run inside a disposable Blender process with automatic script execution disabled."""

import sys
from pathlib import Path

import bpy


def finished(result):
    if "FINISHED" not in result:
        raise RuntimeError(f"Blender operator failed: {result}")


def main():
    source, target = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    if source.suffix.lower() == ".blend":
        finished(bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False))
        finished(
            bpy.ops.export_scene.gltf(
                filepath=str(target),
                export_format="GLB",
                export_materials="EXPORT",
                export_texcoords=True,
                export_normals=True,
                export_skins=True,
                export_all_influences=True,
                export_morph=True,
                export_animations=True,
                export_animation_mode="ACTIONS",
                export_frame_range=False,
                export_apply=False,
            )
        )
        return
    finished(bpy.ops.wm.read_factory_settings(use_empty=True))
    finished(
        bpy.ops.import_scene.gltf(
            filepath=str(source), import_pack_images=True, disable_bone_shape=True
        )
    )
    if not any(o.type == "MESH" for o in bpy.context.scene.objects):
        raise ValueError("No meshes after GLB import")
    bpy.ops.file.pack_all()
    if any(im.source == "FILE" and not im.packed_file for im in bpy.data.images):
        raise ValueError("Missing packed image")
    if bpy.data.actions:
        scene = bpy.context.scene
        scene.frame_start = int(min(a.frame_range[0] for a in bpy.data.actions))
        scene.frame_end = max(1, int(max(a.frame_range[1] for a in bpy.data.actions)))
        scene.frame_set(scene.frame_start)
    finished(bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=False))


if __name__ == "__main__":
    main()
