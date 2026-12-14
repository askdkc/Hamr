"""GPU-only Cycles hair swatch; Blender worker launched without autoexec."""

import json
import math
import sys
from pathlib import Path
from time import monotonic

import bpy
from mathutils import Vector


def main():
    request_file, directory = (Path(p) for p in sys.argv[-2:])
    request = json.loads(request_file.read_text())
    dest = directory
    h = request["hair"]
    scene = bpy.context.scene
    if scene.get("groom_packet_sha256") != request["packet_sha256"]:
        raise ValueError("Cycles scene differs from the selected Groom IR")
    if scene.camera.data.type != "ORTHO":
        raise ValueError("comparison requires the shared orthographic camera")
    center = request["framing"]["center"]
    if (
        abs(scene.camera.data.ortho_scale - request["framing"]["height"]) > 1e-6
        or abs(scene.camera.location.x - center[0]) > 1e-6
        or abs(scene.camera.location.y - center[1]) > 1e-6
        or (scene.camera.rotation_euler.to_matrix() @ Vector((0, 0, 1))).z < 0.99999
    ):
        raise ValueError("comparison camera disagrees with the groom framing")

    devices = bpy.context.preferences.addons["cycles"].preferences
    devices.compute_device_type = "METAL"
    devices.refresh_devices()
    enabled = []
    for device in devices.devices:
        device.use = device.type == "METAL"
        if device.use:
            enabled.append(device.name)
    if not enabled:
        raise RuntimeError("Cycles Metal GPU is unavailable; no CPU render is permitted")

    hair = [obj for obj in scene.objects if obj.type == "CURVES" and not obj.hide_render]
    if len(hair) != 1 or hair[0].get("groom_sha256") != request["packet_sha256"]:
        raise ValueError("expected one visible shape from the same Groom IR")
    strands = len(hair[0].data.curves)
    if strands != request["strand_count"]:
        raise ValueError("visible Cycles strand count differs from native curve input")
    n = next(
        node
        for node in hair[0].data.materials[0].node_tree.nodes
        if node.bl_idname == "ShaderNodeBsdfHairPrincipled"
    )
    n.model = "CHIANG" if h["model"] == "chiang" else "HUANG"
    n.parametrization = "ABSORPTION"
    authored = {
        "Absorption Coefficient": h["absorption"],
        "IOR": h["ior"],
        "Offset": math.radians(h["cuticle_tilt_deg"]),
        "Roughness": h["longitudinal"],
        "Random Roughness": 0.0,
        "Random Color": 0.0,
        "Coat": 0.0,
    }
    extra = (
        {"Radial Roughness": h["azimuthal"]}
        if n.model == "CHIANG"
        else {
            "Aspect Ratio": h["aspect"],
            "Reflection": 1.0,
            "Transmission": 1.0,
            "Secondary Reflection": 1.0,
        }
    )
    authored.update(extra)
    enabled_inputs = {socket.name for socket in n.inputs if socket.enabled}
    mandatory = {"Absorption Coefficient", "IOR", "Offset", "Roughness", *extra}
    if not mandatory <= enabled_inputs:
        raise ValueError(f"Cycles {n.model} lacks {sorted(mandatory - enabled_inputs)}")
    for socket in n.inputs:
        if socket.enabled and socket.name in authored:
            # Isolate constant reference controls from painted root attributes.
            for link in list(socket.links):
                n.id_data.links.remove(link)
            socket.default_value = authored[socket.name]
    for obj in list(scene.objects):
        if obj.type == "LIGHT":
            bpy.data.objects.remove(obj, do_unlink=True)
    sun = bpy.data.lights.new("Shared directional test light", "SUN")
    sun.energy = h["light_power"]
    sun.angle = 0.0
    source = bpy.data.objects.new(sun.name, sun)
    scene.collection.objects.link(source)
    source.rotation_euler = (-Vector(h["light_direction"])).to_track_quat("-Z", "Y").to_euler()
    scene.world.use_nodes = True
    bg = next(node for node in scene.world.node_tree.nodes if node.type == "BACKGROUND")
    bg.inputs["Strength"].default_value = 0.0
    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    scene.cycles.samples = request["cycles_samples"]
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    depth = {"one-bounce": 1, "path": 4}.get(h.get("transport"), 0)
    scene.cycles.max_bounces = max(1, depth)
    scene.cycles.diffuse_bounces = 0
    scene.cycles.glossy_bounces = depth
    scene.cycles.transmission_bounces = depth
    scene.render.film_transparent = False
    scene.render.resolution_x, scene.render.resolution_y = request["dimensions"]
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.exposure = h["exposure"]
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.filepath = str(dest / "cycles.png")
    bpy.ops.wm.save_as_mainfile(filepath=str(dest / "cycles-hair.blend"), check_existing=False)
    start = monotonic()
    if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
        raise RuntimeError("Cycles Metal did not complete")
    proof = {
        "devices": enabled,
        "cycles_device_type": "METAL",
        "cycles_material_model": n.model,
        "blender_version": bpy.app.version_string,
        "cycles_samples": request["cycles_samples"],
        "cycles_glossy_transmission_limit": depth,
        "native_transport": h.get("transport", "direct"),
        "elapsed_wall_seconds": monotonic() - start,
        "strand_count": strands,
        "packet_sha256": request["packet_sha256"],
        "dimensions": request["dimensions"],
        "matching": "nominal directional light and camera; not a photometric calibration",
        "limitations": [
            "Cycles uses its own visibility. Metal indirect modes use opaque shadow rays.",
            "Cycles Huang does not expose the native ellipse roll or separate radial roughness",
            "Cycles radius/end-cap and transmission handling differ from native "
            f"{request['native_primitive']}",
        ],
    }
    (dest / "cycles-proof.json").write_text(json.dumps(proof, indent=2) + "\n")


if __name__ == "__main__":
    main()
