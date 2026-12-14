"""Compare a verified Cycles still with a matching native groom geometry preview."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from astrally.direct import shot
from astrally.movie.project import read_json, sha256


def review(cycles: Path, native: Path, out: Path):
    recipe, receipt = shot.verify(cycles)
    if recipe.backend != "blender" or recipe.yaw != [0.0]:
        raise ValueError("review needs a single, frontal Cycles reference")
    job = read_json(cycles / "job.json")
    worker = recipe.reference.resolve(Path(job["input"]).parent)
    framing = read_json(worker)
    native_proof = read_json(native / "proof.json")
    lineage = native_proof["ir"]
    expectations = (
        lineage.get("blender_worker_sha256") == sha256(worker),
        lineage.get("groom_ir_sha256") == framing["sha256"],
        lineage.get("lod") == framing["lodge"],
        lineage.get("deformed_groom_sha256") is None,
        (native_proof["width"], native_proof["height"]) == (recipe.width, recipe.height),
        native_proof["yaw_degrees"] == 0.0,
        native_proof["triangles"] == 0,
        native_proof["primitive"] == "round-linear-curve",
        native_proof["command_status"] == "completed",
    )
    if not all(expectations):
        raise ValueError(
            "native result does not match the exact Cycles camera, LOD and rest packet"
        )
    image = native / "groom.png"
    raster = native / "strand-ids.u32le"
    if (
        sha256(image) != native_proof["image_sha256"]
        or sha256(raster) != native_proof["strand_id_raster_sha256"]
    ):
        raise ValueError("native output changed after rendering")
    ids = np.fromfile(raster, dtype="<u4")
    if (
        len(ids) != recipe.width * recipe.height
        or np.count_nonzero(ids != np.uint32(0xFFFFFFFF)) != native_proof["hit_pixels"]
    ):
        raise ValueError("native hit mask fails its proof")
    with Image.open(cycles / "blender/000.png") as a, Image.open(image) as b:
        if a.size != b.size or a.size != (recipe.width, recipe.height):
            raise ValueError("rendered image dimensions differ")
        canvas = Image.new("RGB", (recipe.width * 2, recipe.height + 32), "#20202c")
        canvas.paste(a.convert("RGB"), (0, 0))
        canvas.paste(b.convert("RGB"), (recipe.width, 0))
    draw = ImageDraw.Draw(canvas)
    y = recipe.height + 8
    draw.text((14, y), f"Cycles {framing['model']} | optical reference", fill="#eee9fa")
    draw.text((recipe.width + 14, y), "Metal ray curves | geometry preview", fill="#eee9fa")
    out.mkdir(parents=True, exist_ok=False)
    png = out / "Astrally-Groom-Comparison.png"
    canvas.save(png)
    result = {
        "shared_groom_sha256": framing["sha256"],
        "worker_sha256": sha256(worker),
        "mode": framing["model"],
        "lod": lineage["lod"],
        "strand_count": native_proof["strand_count"],
        "cycles_device": receipt["device"],
        "metal_device": native_proof["device"],
        "native_curve_segments": native_proof["curve_segments"],
        "native_triangles": native_proof["triangles"],
        "native_hit_pixels": native_proof["hit_pixels"],
        "optical_parity_validated": False,
        "speedup_measured": False,
        "comparison_sha256": sha256(png),
        "comparison": str(png),
    }
    (out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def _run(args):
    try:
        result = review(
            args.cycles.resolve(strict=True), args.native.resolve(strict=True), args.out.resolve()
        )
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        print(f"astrally surface compare-groom: {exc}", file=sys.stderr)
        return 2


def register(ops):
    p = ops.add_parser(
        "compare-groom", help="Check paired camera/LOD/curve data and export a comparison"
    )
    p.add_argument("cycles", type=Path)
    p.add_argument("native", type=Path)
    p.add_argument("out", type=Path)
    p.set_defaults(func=_run)
