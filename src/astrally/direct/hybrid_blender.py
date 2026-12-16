"""Export a fresh Cycles plate take from a saved Blender 5.3 shot, in background mode."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np
import OpenImageIO
from bpy_extras.object_utils import world_to_camera_view

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from cycles_device import configure, script_args  # noqa: E402
from file_digest import file_sha256 as digest  # noqa: E402


def setup_composite(scene, layer):
    # Preserve the Composite.Combined pass of the multilayer master.
    if any(fx.enable_for_render for fx in scene.compositor_effects):
        raise ValueError("Use an uncomposited scene copy with render effects disabled")
    tree = bpy.data.node_groups.new("JAPANIMATION", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    tree.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    source = tree.nodes.new("CompositorNodeRLayers")
    source.scene = scene
    source.layer = layer.name
    tree.links.new(source.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs[0])
    scene.compositor_effects.new("JAPANIMATION").node_group = tree


def save_depth(master, path, layer):
    """Decode just the existing float Z part. EXR and NPY both use top-down rows."""
    image = OpenImageIO.ImageInput.open(str(master))
    if image is None:
        raise RuntimeError(f"Cannot open {master}: {OpenImageIO.geterror()}")
    try:
        part = 0
        while image.seek_subimage(part, 0):
            spec = image.spec()
            if spec.channelnames == (f"{layer.name}.Depth.Z",):
                z = image.read_image(part, 0, 0, 1, OpenImageIO.FLOAT)
                if z is None or z.shape != (spec.height, spec.width, 1):
                    raise RuntimeError(f"Cannot read depth in {master}: {image.geterror()}")
                np.save(path, z[:, :, 0], allow_pickle=False)
                return spec.width, spec.height
            part += 1
        raise ValueError(f"Missing {layer.name} depth pass in {master}")
    finally:
        image.close()


def _volume_only(obj):
    """Exclude only pure media. A glass surface must still write depth."""
    if obj.type == "VOLUME":
        return True
    if obj.type != "MESH" or not obj.material_slots:
        return False
    for slot in obj.material_slots:
        material = slot.material
        if not material or not material.node_tree:
            return False
        output = material.node_tree.get_output_node("CYCLES")
        if (
            not output
            or output.inputs["Surface"].is_linked
            or not output.inputs["Volume"].is_linked
        ):
            return False
    return True


def _surface_depth(scene, layer, volumes, path):
    """Cycles can report a volume event as a miss. Keep the beauty EXR intact."""
    cycles = scene.cycles
    settings = cycles.samples, cycles.use_denoising, scene.render.filepath
    try:
        for obj in volumes:
            obj.hide_render = True
        cycles.samples = 1
        cycles.use_denoising = False
        with TemporaryDirectory(dir=path.parent) as tmp:
            master = Path(tmp) / "surface.exr"
            scene.render.filepath = str(master)
            if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                raise RuntimeError("Cycles failed to capture surface depth")
            return save_depth(master, path, layer)
    finally:
        cycles.samples, cycles.use_denoising, scene.render.filepath = settings
        for obj in volumes:
            obj.hide_render = False


def calibration(scene, camera, w, h):
    """World to top-down pixel coordinates and Cycles axial Z, in scene units."""
    corners = np.asarray(camera.data.view_frame(scene=scene))
    perspective = camera.data.type == "PERSP"
    bounds = corners[:, :2]
    if perspective:
        bounds = bounds / -corners[:, 2:]
    left, bottom = bounds.min(axis=0)
    right, top = bounds.max(axis=0)
    sx, sy = w / (right - left), h / (top - bottom)
    mapping = np.diag([sx, -sy, -1.0, 1.0])
    offset = np.array([-left * sx, top * sy])
    if perspective:
        mapping[:2, 2] = -offset
    else:
        mapping[:2, 3] = offset
    view = np.asarray(camera.matrix_world.normalized().inverted())
    return dict(
        perspective=perspective,
        projection=(mapping @ view)[:3].tolist(),
        clip_start=camera.data.clip_start,
        clip_end=camera.data.clip_end,
    )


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


def ink_light(scene, camera):
    """An explicitly selected Sun, in screen right/down/toward-viewer axes."""
    name = scene.get("astrally_key")
    if not name:
        return {}
    from mathutils import Vector

    sun = scene.objects.get(name)
    if not sun or sun.type != "LIGHT" or sun.data.type != "SUN" or sun.hide_render:
        raise ValueError("astrally_key must name a rendered Sun")
    direction = camera.matrix_world.to_quaternion().inverted() @ (
        sun.matrix_world.to_quaternion() @ Vector((0, 0, 1))
    )
    return dict(
        lighting=dict(
            direction=[direction.x, -direction.y, direction.z],
            shadow=list(sun.get("astrally_shadow", [0.75, 0.70, 0.82])),
            rim=list(sun.get("astrally_rim", sun.data.color)),
            ramp=list(sun.get("astrally_ramp", [-0.09, 0.02])),
        )
    )


def export(scene, proxies, folder, *, evaluate=None, completed=(), on_plate=None):
    render = scene.render
    if render.use_border or render.use_multiview or render.pixel_aspect_x != render.pixel_aspect_y:
        raise ValueError("Use a full frame, single camera and square pixels")
    if scene.frame_start < 0 or scene.frame_end > 999999 or render.fps_base != 1:
        raise ValueError("Use absolute six-digit frames and integer fps")
    if not 24 <= render.fps <= 120:
        raise ValueError("Expected 24–120 fps")
    device = configure(scene)
    if scene.frame_end > scene.frame_start:
        render.use_persistent_data = True
    render.use_sequencer = render.use_motion_blur = render.film_transparent = False
    render.use_compositing = render.use_file_extension = True
    layer = bpy.context.view_layer
    if [item.name for item in scene.view_layers if item.use] != [layer.name]:
        raise ValueError("Use a single active view layer")
    layer.use_pass_z = layer.use_pass_normal = layer.use_pass_vector = True
    setup_composite(scene, layer)
    settings = render.image_settings
    rows = list(completed)
    w, h = render.resolution_x, render.resolution_y
    for frame in range(scene.frame_start + len(rows), scene.frame_end + 1):
        scene.frame_set(frame)
        if evaluate is not None:
            evaluate(frame)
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
        # PXR24 discards float mantissa bits. Depth must remain full precision.
        if settings.exr_codec == "PXR24":
            settings.exr_codec = "ZIP"
        render.filepath = str(master)
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError(f"Cycles failed to render frame {frame}")
        volumes = [o for o in scene.objects if not o.hide_render and _volume_only(o)]
        settings.media_type = "IMAGE"
        settings.file_format = "PNG"
        settings.color_mode = "RGB"
        settings.color_depth = "8"
        bpy.data.images["Render Result"].save_render(str(plate), scene=scene)
        if volumes:
            settings.media_type = "MULTI_LAYER_IMAGE"
            settings.color_depth = "32"
            w, h = _surface_depth(scene, layer, volumes, depth)
        else:
            w, h = save_depth(master, depth, layer)
        registration = calibration(scene, camera, w, h)
        if volumes:
            registration["depth_source"] = "surface"
        rows.append(
            {
                "frame": frame,
                "camera": camera.name,
                "calibration": registration,
                **ink_light(scene, camera),
                "beauty": digest(plate),
                "depth": digest(depth),
                "exr": digest(master),
                "proxies": {k: project(scene, camera, obj, w, h) for k, obj in proxies.items()},
            }
        )
        if on_plate is not None:
            on_plate(frame, rows[-1])
    return {
        "fps": render.fps,
        "start": scene.frame_start,
        "endExclusive": scene.frame_end + 1,
        "blender": bpy.app.version_string,
        "cycles_device": device,
        "frames": rows,
        "size": [w, h],
        "objects": {k: obj.name for k, obj in proxies.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--proxy", action="append", default=[], metavar="ID=MESH")
    args = parser.parse_args(script_args())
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
