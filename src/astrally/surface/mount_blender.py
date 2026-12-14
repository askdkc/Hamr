"""Blender subprocess: mount the exact shared groom in the fit scene."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrally.surface.groom_blender import add_curves, apply_scalp, hair_material  # noqa: E402
from astrally.surface.groom_ir import lod, read_packet  # noqa: E402


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def positions(x):
    return np.asarray(x)[..., [0, 2, 1]] * [1.0, -1.0, 1.0]


def apply_contact(contact, scale):
    obj = bpy.data.objects.get(contact["object"])
    if obj is None or obj.type != "MESH" or obj.library or obj.data.library:
        raise ValueError("missing editable garment object in mapped contact pose")
    if obj.data.shape_keys:
        raise ValueError("cannot apply a sampled patch over existing shape keys")
    base = positions(contact["start_ir_m"]) / scale
    frame = positions(contact["frame_ir_m"]) / scale
    ids = contact["mesh_indices"]
    if any(i >= len(obj.data.vertices) for i in ids):
        raise ValueError("contact map exceeds garment vertex count")
    positions_now = np.array([tuple(obj.matrix_world @ obj.data.vertices[i].co) for i in ids])
    if not np.allclose(positions_now, base, rtol=0, atol=2e-5 / scale):
        raise ValueError("source garment world vertices do not match the mapped rest patch")
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    local = obj.matrix_world.inverted_safe()
    for i, x in zip(ids, frame, strict=True):
        obj.data.vertices[i].co = local @ Vector(x)
    obj.data.update()
    return {
        "object": obj.name,
        "indices": len(ids),
        "frame": contact["frame"],
        "max_delta_m": float(np.linalg.norm(frame - base, axis=1).max() * scale),
    }


def run(control):
    job = json.loads(control.read_bytes())
    if sha(job["scene"]) != job["scene_sha256"]:
        raise ValueError("the source scene changed")
    bpy.ops.wm.open_mainfile(filepath=job["scene"], load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    scale = float(scene.unit_settings.scale_length)
    if not 1e-6 <= scale <= 1000:
        raise ValueError("invalid authored scene unit scale")
    contact = job["contact"]
    frame_report = apply_contact(contact, scale) if contact else None
    source = contact["packet"] if contact else job["packet"]
    pin = contact["packet_sha256"] if contact else job["packet_sha256"]
    if sha(source) != pin:
        raise ValueError("groom packet changed")
    packet = read_packet(Path(source))
    selected = lod(packet, job["lod"])
    posed = packet.strands[selected].copy()
    posed[..., :3] = (positions(posed[..., :3]) + job["origin_blender_m"]) / scale
    posed[..., 3] /= scale
    mat = hair_material(job["profile"], job["fiber_model"])
    node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_HAIR_PRINCIPLED")
    if node.model != job["fiber_model"]:
        raise ValueError("hair material model unavailable")
    obj = add_curves(
        scene,
        "Astrally Mounted Groom",
        posed,
        packet.strand_ids[selected],
        packet.sim_ids[packet.render_parent[selected]],
        mat,
    )
    apply_scalp(obj, job.get("scalp"), selected, packet)
    obj["groom_sha256"] = pin
    name = obj.name
    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    scene.cycles_curves.shape = "THICK"
    target = control.parent / "mounted.blend"
    has_camera = scene.camera is not None
    bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True, relative_remap=False)
    bpy.ops.wm.open_mainfile(filepath=str(target), load_ui=False, use_scripts=False)
    restored = bpy.data.objects[name]
    ids = np.empty(len(posed), dtype=np.int32)
    restored.data.attributes["astrally_id_bits"].data.foreach_get("value", ids)
    if len(restored.data.curves) != len(posed) or not np.array_equal(
        ids.view(np.uint32), packet.strand_ids[selected]
    ):
        raise ValueError("the editable mounted groom did not survive reopen")
    (control.parent / "mounted.json").write_text(
        json.dumps(
            dict(
                version="astrally.surface-mount/1",
                groom_sha256=pin,
                source_scene_sha256=job["scene_sha256"],
                strands=len(posed),
                fiber_model=job["fiber_model"],
                contact=frame_report,
                has_camera=has_camera,
                reopened=True,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
