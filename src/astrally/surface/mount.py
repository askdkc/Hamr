"""Mount an editable shared groom and optional coupled cloth frame into an authored scene."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import fingerprint, read_json, sha256

from . import groom_ir, scalp


def frame_inputs(run, mapping, frame, initial_sha):
    from . import hair_cloth

    if run is None and mapping is None and frame is None:
        return None
    if run is None or mapping is None or frame is None:
        raise ValueError("provide --cloth-run, --patch-map and --frame together")
    result = hair_cloth.verify(run)
    if result["source_sha256"] != initial_sha or not 0 <= frame < len(result["frames"]):
        raise ValueError("cloth run has a different untouched groom or invalid frame")
    links = read_json(mapping)
    if links.get("version") != "astrally.contact-cloth-mapping/1":
        raise ValueError("expected versioned garment contact mapping")
    cloth = run / "cloth.json"
    if links["patch_sha256"] != sha256(cloth):
        # The solver may reserialize the JSON. Verify the original adjacent patch's byte
        # pin and the full semantic record, including triangles and pin membership.
        suffix = ".mapping.json"
        if not mapping.name.endswith(suffix):
            raise ValueError("expected the generated .mapping.json alongside its cloth file")
        original = mapping.with_name(mapping.name.removesuffix(suffix) + ".json")
        if (
            not original.is_file()
            or links["patch_sha256"] != sha256(original)
            or fingerprint(read_json(original)) != fingerprint(read_json(cloth))
        ):
            raise ValueError("patch map does not match contact run's exact cloth topology")
    start = read_json(cloth)["vertices_m"]
    moving = read_json(run / f"cloth-{frame:03}.json")["vertices_m"]
    indices = links["vertex_ordinals_to_mesh"]
    if (
        len(indices) != len(start)
        or len(moving) != len(start)
        or any(type(i) is not int or i < 0 for i in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("invalid contact patch vertex mapping")
    packet = run / f"hair-{frame:03}.astrgroom"
    return {
        "packet": str(packet),
        "packet_sha256": sha256(packet),
        "object": links["blender_object"],
        "mesh_indices": indices,
        "start_ir_m": start,
        "frame_ir_m": moving,
        "frame": frame,
        "contact_result_sha256": sha256(run / "result.json"),
        "mapping_sha256": sha256(mapping),
    }


def assemble(
    scene,
    groom,
    out,
    *,
    origin=(0.0, 0.0, 0.0),
    lod="near",
    model="HUANG",
    cloth_run=None,
    patch_map=None,
    frame=None,
    samples=24,
):
    if scene.suffix != ".blend" or not scene.is_file():
        raise ValueError("expected an authored Blender scene")
    if len(origin) != 3 or not all(math.isfinite(v) and abs(v) <= 20 for v in origin):
        raise ValueError("expected finite XYZ origin within 20 metres")
    profile, _, path = groom_ir.verified(groom)
    pin = sha256(scene)
    contact = frame_inputs(cloth_run, patch_map, frame, profile["sha256"])
    if contact and any(origin):
        raise ValueError("a solved garment contact packet is in world metres; origin must be zero")
    job = {
        "scene": str(scene),
        "scene_sha256": pin,
        "packet": str(path.resolve()),
        "packet_sha256": profile["sha256"],
        "origin_blender_m": list(origin),
        "lod": lod,
        "profile": profile["profile"],
        "scalp": scalp.control(groom, profile),
        "fiber_model": model,
        "contact": contact,
    }
    out.mkdir(parents=True, exist_ok=False)
    control = out / "mount.json"
    control.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n")
    worker = Path(__file__).with_name("mount_blender.py")
    cmd = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "2",
        "--python-exit-code",
        "1",
        *blender_worker(
            worker,
            str(control),
        ),
    ]
    with (out / "blender.log").open("x") as log:
        status = subprocess.run(
            cmd,
            env={**os.environ, "PYTHONPATH": str(worker.parents[2])},
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=120,
        )
    if status.returncode:
        raise RuntimeError(f"Blender could not mount the packet; see {out / 'blender.log'}")
    if sha256(scene) != pin or sha256(path) != profile["sha256"]:
        raise ValueError("source scene or groom changed during assembly")
    proof = read_json(out / "mounted.json")
    p = out / "mounted.blend"
    proof["scene_sha256"] = sha256(p)
    (out / "mounted.json").write_text(json.dumps(proof, indent=2) + "\n")
    if proof["has_camera"]:
        recipe = {
            "version": "astrally.render/1",
            "backend": "blender",
            "reference": {"file": control.name, "sha256": sha256(control)},
            "source": {
                "kind": "blend",
                "scene": {"file": p.name, "sha256": sha256(p)},
                "samples": samples,
            },
            "width": 960,
            "height": 960,
            "fps": 12,
            "pivot": [0, 0, 0],
            "yaw": [0.0],
            "direction": "Authored scene and mounted groom, scene camera",
            "origin": "Existing fit scene plus pinned Astrally shared groom packet",
        }
        (out / "render.json").write_text(json.dumps(recipe, indent=2) + "\n")
    return proof


def command(args):
    try:
        result = assemble(
            args.scene.resolve(strict=True),
            args.groom.resolve(strict=True),
            args.out.resolve(),
            origin=args.origin,
            lod=args.lod,
            model=args.model,
            cloth_run=args.cloth_run,
            patch_map=args.patch_map,
            frame=args.frame,
            samples=args.samples,
        )
        print(json.dumps(result, indent=2))
        return 0
    except (
        ValueError,
        TypeError,
        OSError,
        RuntimeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"astrally surface mount-groom: {exc}", file=sys.stderr)
        return 2


def register(ops):
    p = ops.add_parser(
        "mount-groom", help="Add shared groom or contact pose to an authored fit scene"
    )
    p.add_argument("scene", type=Path)
    p.add_argument("groom", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--origin", type=float, nargs=3, default=(0.0, 0.0, 0.0))
    p.add_argument("--lod", choices=("near", "mid", "far"), default="near")
    p.add_argument("--model", choices=("CHIANG", "HUANG"), default="HUANG")
    p.add_argument("--samples", type=int, choices=range(1, 65), default=24)
    p.add_argument("--cloth-run", type=Path)
    p.add_argument("--patch-map", type=Path)
    p.add_argument("--frame", type=int)
    p.set_defaults(func=command)
