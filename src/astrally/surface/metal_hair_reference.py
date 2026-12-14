"""Verified pairing against actual Cycles Metal, not a CPU fallback."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import read_json, sha256


def compare(native: Path, scene_dir: Path, out: Path, samples: int) -> dict:
    proof_path = native / "proof.json"
    evidence = read_json(proof_path)
    worker = scene_dir / "worker.json"
    pair = read_json(worker)
    src_recipe = read_json(scene_dir / "blender.json")
    source = src_recipe["source"]["scene"]
    scene = scene_dir / "groom.blend"
    pinned = evidence["ir"]
    hair = evidence.get("hair", {}).get("configuration")
    black_native = native / "groom.png"
    if not (
        evidence["command_status"] == "completed"
        and evidence["triangles"] == 0
        and evidence["primitive"] in {"round-linear-curve", "round-catmull-rom-curve"}
        and evidence.get("hair_model") in {"chiang-direct", "huang-inspired-direct"}
        and evidence["yaw_degrees"] == 0.0
        and evidence["width"] == evidence["height"]
        and hair
        and hair["lobes"] == "all"
        and pinned["blender_worker_sha256"] == sha256(worker)
        and pair["sha256"] == (pinned.get("deformed_groom_sha256") or pinned["groom_ir_sha256"])
        and source["file"] == scene.name
        and source["sha256"] == sha256(scene)
        and sha256(black_native) == evidence["image_sha256"]
    ):
        raise ValueError("comparison requires a pinned front-facing native hair result and scene")
    if not 1 <= samples <= 128:
        raise ValueError("Cycles sample count outside [1,128]")
    out.mkdir(parents=True, exist_ok=False)
    req = out / "request.json"
    request = {
        "hair": hair,
        "framing": pair["framing"],
        "packet_sha256": pair["sha256"],
        "strand_count": evidence["strand_count"],
        "dimensions": [evidence["width"], evidence["height"]],
        "cycles_samples": samples,
        "native_proof_sha256": sha256(proof_path),
        "native_primitive": evidence["primitive"],
        "cycles_input_scene_sha256": sha256(scene),
    }
    req.write_text(json.dumps(request, indent=2) + "\n")
    entry = Path(__file__).with_name("metal_hair_reference_blender.py")
    cmd = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        str(scene),
        "--python-exit-code",
        "13",
        *blender_worker(entry, str(req), str(out), render=True, device="metal"),
    ]
    with (out / "cycles.log").open("xb") as log:
        proc = subprocess.run(cmd, stderr=subprocess.STDOUT, stdout=log, timeout=300, check=False)
    if proc.returncode:
        raise RuntimeError("Cycles Metal hair reference failed; inspect cycles.log")
    result = read_json(out / "cycles-proof.json")
    if (
        result["cycles_device_type"] != "METAL"
        or not result["devices"]
        or result["packet_sha256"] != pair["sha256"]
        or result["strand_count"] != evidence["strand_count"]
        or result["dimensions"] != request["dimensions"]
    ):
        raise RuntimeError("Cycles reference receipt does not match the pair")
    cy = out / "cycles.png"
    with Image.open(cy) as f, Image.open(black_native) as g:
        if f.size != g.size or list(f.size) != request["dimensions"]:
            raise ValueError("actual images differ in dimensions")
        a, b = f.convert("RGB"), g.convert("RGB")
    width, height = a.size
    aa, bb = np.asarray(a, dtype="float32"), np.asarray(b, dtype="float32")
    combined = Image.new("RGB", (2 * width, height + 42), "#222137")
    combined.paste(a, (0, 0))
    combined.paste(b, (width, 0))
    d = ImageDraw.Draw(combined)
    d.text((12, height + 9), f"Cycles {result['cycles_material_model']} | single directional light")
    mode = hair.get("transport", "direct")
    d.text((width + 12, height + 9), f"Metal {hair['model']} / {mode} | same view")
    combined.save(out / "Astrally-Hair-Scattering-Comparison.png")
    ma, mb = (np.max(q, axis=2) >= 3.0 for q in (aa, bb))
    union = ma | mb
    if hair["light_power"] > 0 and (not ma.any() or not mb.any()):
        raise ValueError("positive-light comparison failed: no lit hair in one output")
    result.update(
        lit_pixel_union=int(union.sum()),
        lit_mask_iou=float((ma & mb).sum() / union.sum()) if union.any() else None,
        lit_union_rgb_mae_8bit=float(np.abs(aa[union] - bb[union]).mean()) if union.any() else None,
        comparison_sha256=sha256(out / "Astrally-Hair-Scattering-Comparison.png"),
        cycles_image_sha256=sha256(cy),
        native_image_sha256=sha256(black_native),
        display_rgb_mae_8bit=float(np.abs(aa - bb).mean()),
        optical_parity_validated=False,
    )
    (out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def run(args):
    try:
        result = compare(
            args.native.resolve(strict=True),
            args.blender.resolve(strict=True),
            args.out.resolve(),
            args.samples,
        )
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"astrally surface hair-reference: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


def register(ops: argparse._SubParsersAction) -> None:
    p = ops.add_parser(
        "hair-reference", help="Render a direction-/camera-matched Cycles Metal hair reference"
    )
    p.set_defaults(func=run)
    p.add_argument("native", type=Path, help="Completed physical Metal curve render")
    p.add_argument(
        "blender", type=Path, help="Groom Blender scene folder referenced by --match-blender"
    )
    p.add_argument("out", type=Path)
    p.add_argument("--samples", type=int, default=32, metavar="1..128")
