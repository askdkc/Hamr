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

from astrally.surface.fibers import parameter  # noqa: E402
from astrally.surface.groom_ir import lod, read_packet  # noqa: E402


def attribute(curves, key, kind, domain, data):
    attr = curves.attributes.new(key, kind, domain)
    attr.data.foreach_set("value", np.ascontiguousarray(data).ravel())


def add_curves(scene, name, packet, ids, parents=None, material=None, visible=True):
    count, points, _ = packet.shape
    g = bpy.data.hair_curves.new(name)
    g.add_curves([points] * count)
    g.position_data.foreach_set("vector", np.ascontiguousarray(packet[..., :3]).ravel())
    attribute(g, "radius", "FLOAT", "POINT", packet[..., 3])
    attribute(g, "root_to_tip", "FLOAT", "POINT", parameter(packet[..., :3]).astype(np.float32))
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


def apply_scalp(obj, scalp, selected, packet):
    if not scalp:
        return
    path = Path(scalp["path"])
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != scalp["sha256"]:
        raise ValueError("changed root attributes")
    fields = scalp["fields"]
    data = np.frombuffer(payload, "<f4").reshape(len(packet.strands), len(fields))[selected]
    for name, column in zip(fields, data.T, strict=True):
        if name in ("part", "triangle"):
            attribute(obj.data, name, "INT", "CURVE", column.astype(np.int32))
        else:
            attribute(obj.data, name, "FLOAT", "CURVE", column)
    guide = packet.render_parent[selected]
    attribute(obj.data, "clump_id", "INT", "CURVE", packet.sim_ids[guide].view(np.int32))
    tree = obj.data.materials[0].node_tree
    bsdf = next(n for n in tree.nodes if n.type == "BSDF_HAIR_PRINCIPLED")
    bsdf.parametrization = "MELANIN"
    bsdf.location = (360, 0)
    tree.nodes.get("Material Output").location = (680, 0)

    def source(name, y):
        node = tree.nodes.new("ShaderNodeAttribute")
        node.attribute_name = name
        node.location = (-800, y)
        return node.outputs["Fac"]

    def op(kind, a, b, x, y):
        node = tree.nodes.new("ShaderNodeMath")
        node.operation = kind
        node.location = (x, y)
        tree.links.new(a, node.inputs[0])
        if isinstance(b, (int, float)):
            node.inputs[1].default_value = b
        else:
            tree.links.new(b, node.inputs[1])
        return node.outputs[0]

    along = source("root_to_tip", 400)
    for name, y in (("melanin", 150), ("roughness", -250)):
        start = source(name, y)
        change = op("SUBTRACT", start, scalp["tip_" + name], -590, y)
        amount = op("MULTIPLY", change, along, -380, y)
        value = op("SUBTRACT", start, amount, -170, y)
        if name == "roughness":
            loss = op("MULTIPLY", source("wetness", -540), -0.55, -380, -540)
            scale = op("ADD", loss, 1.0, -170, -540)
            value = op("MULTIPLY", value, scale, 40, y)
        tree.links.new(value, bsdf.inputs[name.title()])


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
    apply_scalp(g, options.get("scalp"), chosen, data)
    if options.get("motion"):
        from astrally.surface import groom_motion_blender

        offsets = groom_motion_blender.bind(scene, data, chosen, options)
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
    saved = str(dest / "groom.blend")
    bpy.ops.wm.save_as_mainfile(filepath=saved, check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False)
    curves = bpy.context.scene.objects["Render strands"].data
    if len(curves.curves) != len(chosen) or "root_to_tip" not in curves.attributes:
        raise ValueError("missing editable groom data after reopen")
    if options.get("scalp"):
        mat = curves.materials[0]
        bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_HAIR_PRINCIPLED")
        if (
            bsdf.model != hue
            or not bsdf.inputs["Melanin"].is_linked
            or not bsdf.inputs["Roughness"].is_linked
            or any(name not in curves.attributes for name in options["scalp"]["fields"])
        ):
            raise ValueError("scalp map binding lost after reopen")
    if options.get("motion"):
        groom_motion_blender.check(dest, data, chosen, offsets)


if __name__ == "__main__":
    main()
