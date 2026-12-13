"""Blender subprocess: construct editable Curves using the native groom packet."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hamr.surface.groom_ir import lod, read_packet  # noqa: E402


def attribute(curves, key, kind, domain, data):
    attr = curves.attributes.new(key, kind, domain)
    attr.data.foreach_set("value", np.ascontiguousarray(data).ravel())


def add_curves(scene, name, packet, ids, parents=None, material=None, visible=True):
    count, points, _ = packet.shape
    g = bpy.data.hair_curves.new(name)
    g.add_curves([points] * count)
    g.position_data.foreach_set("vector", np.ascontiguousarray(packet[..., :3]).ravel())
    attribute(g, "radius", "FLOAT", "POINT", packet[..., 3])
    attribute(g, "astrally_id_bits", "INT", "CURVE", ids.view(np.int32))
    if parents is not None:
        attribute(g, "astrally_parent_id_bits", "INT", "CURVE", parents.view(np.int32))
    if material is not None:
        g.materials.append(material)
    obj = bpy.data.objects.new(name, g)
    obj.hide_render = not visible
    obj.hide_viewport = not visible
    scene.collection.objects.link(obj)
    return obj


def hair_material(profile, model):
    mat = bpy.data.materials.new("Astrally physical fibre / " + model)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfHairPrincipled")
    bsdf.model = model
    bsdf.parametrization = "COLOR"
    bsdf.inputs["Color"].default_value = (0.36, 0.084, 0.041, 1)
    bsdf.inputs["Roughness"].default_value = profile["roughness"]
    bsdf.inputs["IOR"].default_value = 1.55
    if model == "CHIANG":
        bsdf.inputs["Radial Roughness"].default_value = profile["radial_roughness"]
    else:
        bsdf.inputs["Aspect Ratio"].default_value = 0.83
    mat.node_tree.links.new(bsdf.outputs[0], output.inputs["Surface"])
    return mat


def point_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def main():
    dest = Path(sys.argv[-1])
    options = json.loads((dest / "worker.json").read_bytes())
    path = Path(options["packet"])
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != options["sha256"]:
        raise ValueError("changed groom packet")
    data = read_packet(path)
    chosen = lod(data, options["lodge"])
    center = np.asarray(options["framing"]["center"])
    width = options["framing"]["height"]
    hue = options["model"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles_curves.shape = "THICK"
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Studio room tone")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.055, 0.042, 0.066, 1)
    bg.inputs["Strength"].default_value = 0.40
    add_curves(scene, "Style guides — locked roots", data.styles, data.style_ids, visible=False)
    add_curves(
        scene,
        "Simulation guides",
        data.sim_guides,
        data.sim_ids,
        data.style_ids[data.sim_parent],
        visible=False,
    )
    g = add_curves(
        scene,
        "Render strands",
        data.strands[chosen],
        data.strand_ids[chosen],
        data.sim_ids[data.render_parent[chosen]],
        hair_material(options["profile"], hue),
    )
    g["groom_sha256"] = options["sha256"]
    camera_data = bpy.data.cameras.new("Matched ortho camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = width
    camera_data.clip_start = max(0.000002, width * 0.0001)
    camera = bpy.data.objects.new(camera_data.name, camera_data)
    scene.collection.objects.link(camera)
    camera.location = center + [0, 0, width * 2.5]
    point_at(camera, center)
    scene.camera = camera
    for name, shift, gain, shade in (
        ("Warm key", (-1, 1, 1), 20, (1, 0.75, 0.60)),
        ("Cool rim", (1, 0.7, -0.9), 31, (0.53, 0.68, 1)),
        ("Diffuse fill", (0.6, -0.3, 1), 7, (0.84, 0.85, 1)),
    ):
        light = bpy.data.lights.new(name, "AREA")
        light.shape = "DISK"
        light.energy = gain * width**2
        light.size = width
        light.color = shade
        source = bpy.data.objects.new(name, light)
        scene.collection.objects.link(source)
        source.location = center + np.asarray(shift) * width
        point_at(source, center)
    scene["groom_packet_sha256"] = options["sha256"]
    bpy.ops.wm.save_as_mainfile(filepath=str(dest / "groom.blend"), check_existing=False)


if __name__ == "__main__":
    main()
