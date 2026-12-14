"""Build an editable contact proof; render through Astrally's GPU-only Cycles path."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrally.scripts.cycles_device import configure as configure_cycles  # noqa: E402
from astrally.surface.groom_blender import add_curves, hair_material, point_at  # noqa: E402
from astrally.surface.groom_ir import read_packet  # noqa: E402


def read(path, pin):
    p = Path(path)
    raw = p.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("contact Blender input changed")
    return raw


def main():
    root = Path(sys.argv[-1])
    options = json.loads((root / "worker.json").read_bytes())
    read(options["hair"], options["hair_sha256"])
    packet = read_packet(Path(options["hair"]))
    cloth0 = json.loads(read(options["cloth"], options["cloth_sha256"]))
    posed = json.loads(read(options["cloth_frame"], options["cloth_frame_sha256"]))
    vert = np.asarray(posed["vertices_m"])
    rest_hair = read_packet(Path(options["hair"]).with_name("hair-000.astrgroom"))
    low, high = (
        np.minimum(
            rest_hair.strands[..., :3].min(axis=(0, 1)), np.min(cloth0["vertices_m"], axis=0)
        ),
        np.maximum(
            rest_hair.strands[..., :3].max(axis=(0, 1)), np.max(cloth0["vertices_m"], axis=0)
        ),
    )
    center = (low + high) / 2
    extent = 1.45 * float(max(high - low))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    configure_cycles(s)
    s.cycles_curves.shape = "THICK"
    s.view_settings.view_transform = "Standard"
    s.world = bpy.data.worlds.new("Proof background")
    s.world.use_nodes = True
    bg = s.world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.038, 0.044, 0.069, 1)
    bg.inputs["Strength"].default_value = 0.5
    s["contact_mode"] = options["mode"]
    s["hair_packet_sha256"] = options["hair_sha256"]
    s["cloth_frame_sha256"] = options["cloth_frame_sha256"]
    surface = bpy.data.meshes.new("Contact cloth surface")
    surface.from_pydata(vert.tolist(), [], cloth0["triangles"])
    surface.update()
    obj = bpy.data.objects.new("Flexible cloth", surface)
    s.collection.objects.link(obj)
    for f in surface.polygons:
        f.use_smooth = True
    mat = bpy.data.materials.new("Contact proof violet satin")
    mat.use_nodes = True
    bs = mat.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (0.25, 0.078, 0.38, 1)
    bs.inputs["Roughness"].default_value = 0.38
    bs.inputs["Metallic"].default_value = 0.0
    bs.inputs["Sheen Weight"].default_value = 0.32
    obj.data.materials.append(mat)
    anchors = obj.vertex_groups.new(name="pinned")
    anchors.add(cloth0["pins"], 1, "REPLACE")
    strand = packet.strands.copy()
    # Magnified render radius only for legibility in the swatch proof. Positions,
    # simulation and raw packet radii are untouched and independently pinned.
    strand[..., 3] *= 2.0
    hair = add_curves(
        s,
        "Simulated guide descendants",
        strand,
        packet.strand_ids,
        packet.sim_ids[packet.render_parent],
        hair_material({"roughness": 0.29, "radial_roughness": 0.45}, "CHIANG"),
    )
    hair["preview_radius_multiplier"] = 2.0
    cd = bpy.data.cameras.new("Paired test camera")
    cd.type = "ORTHO"
    cd.ortho_scale = extent
    cd.clip_start = extent * 0.001
    cam = bpy.data.objects.new(cd.name, cd)
    s.collection.objects.link(cam)
    cam.location = center + np.array([1.28, 0.21, 1.78]) * extent
    point_at(cam, center)
    s.camera = cam
    for name, shift, power, col in (
        ("Softbox", (-0.8, 0.9, 1.3), 21.0, (1.0, 0.85, 0.75)),
        ("Blue rim", (0.80, 0.55, -0.75), 19.0, (0.55, 0.73, 1.0)),
        ("Front fill", (0.6, -0.75, 1.6), 8.0, (0.79, 0.85, 1.0)),
    ):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = power * extent**2
        ld.size = extent
        ld.color = col
        light = bpy.data.objects.new(name, ld)
        light.location = center + np.asarray(shift) * extent
        point_at(light, center)
        s.collection.objects.link(light)
    with (root / "camera.json").open("x") as stream:
        json.dump(dict(pivot=center.tolist(), ortho=extent), stream)
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "contact.blend"), check_existing=False)


if __name__ == "__main__":
    main()
