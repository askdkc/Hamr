"""Controlled light and denoise exposures for a saved panel or groom. No scene writes."""

import json
import resource
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fiber_blender import production_settings  # noqa: E402
from garment_mesher_blender import metal  # noqa: E402


def run(root):
    job = json.loads((root / "inspection.json").read_bytes())
    bpy.ops.wm.open_mainfile(filepath=job["scene"], load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    if scene.camera is None or scene.camera.data.type != "ORTHO":
        raise ValueError("inspection needs an orthographic panel or groom camera")
    if "fiber_lod" not in scene and "groom_packet_sha256" not in scene:
        raise ValueError("expected an Astrally fibre panel or groom scene")
    scene.frame_set(1)
    devices = metal(scene)
    scene.render.use_persistent_data = True
    scene.view_settings.view_transform = "AgX"
    production_settings(scene, job["samples"])
    scene.render.resolution_x = scene.render.resolution_y = job["pixels"]
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.use_border = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.cycles.seed = 73
    scene.cycles.use_animated_seed = False
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    for obj in scene.objects:
        if obj.type == "LIGHT":
            obj.hide_render = True
    camera = scene.camera
    span = camera.data.ortho_scale
    if "fiber_lod" in scene:
        # The delivery camera is wider to accommodate a 16:9 frame.
        span = camera.data.ortho_scale = span * 1.25 / 2
        origin = Vector(scene["inspection_center"])
    else:
        origin = camera.matrix_world @ Vector((0, 0, -span * 2.5))
    light = bpy.data.lights.new("Exposure", "AREA")
    light.size = span * 0.75
    light.energy = 22 * span**2
    obj = bpy.data.objects.new("Exposure", light)
    scene.collection.objects.link(obj)
    frames = []
    for name, offset in (
        ("front", (0.2, 0.1, 1)),
        ("side", (-1, 0.2, 0.2)),
        ("back", (0.15, 0.75, -0.66)),
    ):
        axis = camera.matrix_world.to_quaternion() @ Vector(offset).normalized()
        obj.location = origin + span * axis
        obj.rotation_euler = (-axis).to_track_quat("-Z", "Y").to_euler()
        for denoise in (False, True):
            scene.cycles.use_denoising = denoise
            file = name + ("-denoised" if denoise else "-raw") + ".png"
            scene.render.filepath = str(root / file)
            start = time.perf_counter()
            if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                raise RuntimeError("Cycles exposure failed")
            frames.append(
                dict(
                    file=file,
                    light_axis=list(axis),
                    denoised=denoise,
                    seconds=time.perf_counter() - start,
                    process_peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                )
            )
    (root / "exposures.json").write_text(
        json.dumps(
            dict(
                devices=devices,
                frames=frames,
                blender=bpy.app.version_string,
                view="AgX",
                camera_ortho_width_m=span,
                light_size_m=light.size,
                light_power_w=light.energy,
                exposure=scene.view_settings.exposure,
                resolution=job["pixels"],
                samples=scene.cycles.samples,
                adaptive_threshold=scene.cycles.adaptive_threshold,
                bounces={
                    k: getattr(scene.cycles, k)
                    for k in (
                        "max_bounces",
                        "diffuse_bounces",
                        "glossy_bounces",
                        "transmission_bounces",
                        "transparent_max_bounces",
                    )
                },
                seed=scene.cycles.seed,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
