"""Export a fresh Cycles plate take from a saved Blender 5.3 shot, in background mode."""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def depth_output(scene, folder, layer):
    # Keep the HDR master. Also extract Z as data for the lightweight review compositor.
    if any(fx.enable_for_render for fx in scene.compositor_effects):
        raise ValueError("Use an uncomposited scene copy with render effects disabled")
    tree = bpy.data.node_groups.new("JAPANIMATION", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    tree.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    source = tree.nodes.new("CompositorNodeRLayers")
    source.scene = scene
    source.layer = layer.name
    tree.links.new(source.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs[0])
    node = tree.nodes.new("CompositorNodeOutputFile")
    node.format.media_type = "IMAGE"
    node.format.file_format = "OPEN_EXR"
    node.format.color_depth = "32"
    node.directory = str(folder)
    node.file_name = "depth"
    node.file_output_items.clear()
    node.file_output_items.new("FLOAT", "z")
    tree.links.new(source.outputs["Depth"], node.inputs[0])
    scene.compositor_effects.new("JAPANIMATION").node_group = tree
    return folder / "depthz.exr"


def save_depth(source, path):
    image = bpy.data.images.load(str(source), check_existing=False)
    try:
        w, h = image.size
        pixels = np.empty((h, w, image.channels), dtype=np.float32)
        image.pixels.foreach_get(pixels.ravel())
        z = pixels[::-1, :, 0].copy()
    finally:
        bpy.data.images.remove(image)
    source.unlink()
    np.save(path, z, allow_pickle=False)
    return w, h


def project(scene, camera, obj, w, h):
    point = obj.matrix_world.translation
    uv = world_to_camera_view(scene, camera, point)
    if not camera.data.clip_start < uv.z < camera.data.clip_end:
        raise ValueError(f"Proxy origin outside camera depth range: {obj.name}")
    right = camera.matrix_world.to_quaternion() @ type(point)((1, 0, 0))
    unit = world_to_camera_view(scene, camera, point + right)
    return {
        "x": uv.x * w,
        "y": (1 - uv.y) * h,
        "z": uv.z,
        "pixels_per_unit": (unit.x - uv.x) * w,
    }


def export(scene, proxies, folder):
    render = scene.render
    if render.use_border or render.use_multiview or render.pixel_aspect_x != render.pixel_aspect_y:
        raise ValueError("Use a full frame, single camera and square pixels")
    if scene.frame_start < 0 or scene.frame_end > 999999 or render.fps_base != 1:
        raise ValueError("Use absolute six-digit frames and integer fps")
    if not 24 <= render.fps <= 120:
        raise ValueError("Expected 24–120 fps")
    render.engine = "CYCLES"
    render.use_sequencer = render.use_motion_blur = render.film_transparent = False
    render.use_compositing = render.use_file_extension = True
    layer = bpy.context.view_layer
    if [item.name for item in scene.view_layers if item.use] != [layer.name]:
        raise ValueError("Use a single active view layer")
    layer.use_pass_z = layer.use_pass_normal = layer.use_pass_vector = True
    source = depth_output(scene, folder, layer)
    settings = render.image_settings
    rows = []
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        camera = scene.camera
        if not camera or camera.data.type not in ("PERSP", "ORTHO"):
            raise ValueError("Expected a perspective or orthographic shot camera")
        for obj in proxies.values():
            if obj.type != "MESH" or obj.hide_render or obj.name not in layer.objects:
                raise ValueError(f"Expected a renderable proxy mesh: {obj.name}")
            obj.visible_camera = False
            obj.visible_shadow = obj.visible_glossy = True
        name = f"frame-{frame:06d}"
        master, plate, depth = (folder / (name + ext) for ext in (".exr", ".png", ".npy"))
        settings.media_type = "MULTI_LAYER_IMAGE"
        settings.color_depth = "32"
        render.filepath = str(master)
        bpy.ops.render.render(write_still=True)
        settings.media_type = "IMAGE"
        settings.file_format = "PNG"
        settings.color_mode = "RGB"
        settings.color_depth = "8"
        bpy.data.images["Render Result"].save_render(str(plate), scene=scene)
        w, h = save_depth(source, depth)
        rows.append(
            {
                "frame": frame,
                "camera": camera.name,
                "beauty": digest(plate),
                "depth": digest(depth),
                "exr": digest(master),
                "proxies": {k: project(scene, camera, obj, w, h) for k, obj in proxies.items()},
            }
        )
    return {
        "fps": render.fps,
        "start": scene.frame_start,
        "endExclusive": scene.frame_end + 1,
        "blender": bpy.app.version_string,
        "frames": rows,
        "size": [w, h],
        "objects": {k: obj.name for k, obj in proxies.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--proxy", action="append", default=[], metavar="ID=MESH")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    scene = bpy.context.scene
    path = Path(bpy.data.filepath)
    if not bpy.app.background or not path.is_file():
        raise ValueError("Run on a saved .blend copy in background mode")
    revision = digest(path)
    proxies = {}
    for entry in args.proxy:
        key, name = entry.split("=", 1)
        obj = scene.objects[name]
        if not key or key in proxies or obj in proxies.values():
            raise ValueError("Use a unique ID and mesh per character")
        proxies[key] = obj
    out = args.out.resolve()
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp)
        data = export(scene, proxies, folder)
        if revision != digest(path):
            raise ValueError("Scene changed during export")
        data.update(scene=str(path), scene_sha256=revision)
        (folder / "layout.json").write_text(json.dumps(data, allow_nan=False, indent=2))
        if out.exists():
            raise FileExistsError(out)
        os.rename(folder, out)


if __name__ == "__main__":
    main()
