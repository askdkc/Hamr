"""Checksum-pinned PBR texture sets for one UV-mapped editable Blender surface."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import read_json, sha256

from . import catalog, materials

MAPS = {
    "base_color": "sRGB",
    "roughness": "Non-Color",
    "metallic": "Non-Color",
    "normal": "Non-Color",
    "height": "Non-Color",
    "sheen": "Non-Color",
    "thread_mask": "Non-Color",
    "direction": "Non-Color",
    "opacity": "Non-Color",
    "transmission": "Non-Color",
    "fuzz_density": "Non-Color",
    "wear": "Non-Color",
    "strain": "Non-Color",
}
MAX_PIXELS = 40_000_000


def load_maps(path):
    raw = read_json(path)
    if raw.get("version") != "astrally.surface-maps/1" or set(raw) - {
        "version",
        "maps",
        "height_mm",
        "normal_strength",
        "normal_y",
    }:
        raise ValueError("use astrally.surface-maps/1 with version, maps and optional controls")
    maps = raw.get("maps")
    if not isinstance(maps, dict) or not maps or not maps.keys() <= MAPS.keys():
        raise ValueError("invalid or empty texture channels")
    height = raw.get("height_mm", 0.06)
    normal = raw.get("normal_strength", 1.0)
    normal_y = raw.get("normal_y", "opengl")
    for key, value, limit in (("height_mm", height, 4.0), ("normal_strength", normal, 2.0)):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= limit:
            raise ValueError(f"invalid {key}")
    if normal_y not in {"opengl", "directx"}:
        raise ValueError("normal_y must be opengl or directx")
    validated = {}
    pixels = 0
    for kind, ref in maps.items():
        if not isinstance(ref, dict) or set(ref) != {"file", "sha256"}:
            raise ValueError(f"texture {kind} needs file and sha256")
        p = catalog.resolve_path(path.parent, ref["file"], ref["sha256"]).resolve()
        with Image.open(p) as src:
            # Restrict the shared texture path to inspected nonanimated image data.
            if src.format not in {"PNG", "JPEG", "TIFF"} or getattr(src, "n_frames", 1) != 1:
                raise ValueError(f"{kind}: expected a still PNG, JPEG or TIFF")
            if src.width < 4 or src.height < 4 or max(src.size) > 8192:
                raise ValueError(f"{kind}: unusable map dimensions")
            pixels += src.width * src.height
            if pixels > MAX_PIXELS:
                raise ValueError("texture set exceeds total pixel budget")
            if kind == "normal" and src.mode not in ("RGB", "RGBA"):
                raise ValueError("tangent-space normal map requires RGB")
            src.load()
            dim = list(src.size)
        validated[kind] = {
            "path": str(p),
            "sha256": ref["sha256"],
            "intent": MAPS[kind],
            "size": dim,
        }
    return {"maps": validated, "height_mm": height, "normal_strength": normal, "normal_y": normal_y}


def apply(scene, obj, slot, matid, maps, out, uv, span, *, render=False, samples=24):
    if scene.suffix != ".blend" or not scene.is_file():
        raise ValueError("an existing authored .blend is required")
    if not obj or not uv:
        raise ValueError("an explicit object and UV layer name are required")
    if not 0 <= slot <= 255 or not 4 <= samples <= 128:
        raise ValueError("invalid mesh slot or sample budget")
    checked = load_maps(maps)
    recipe = materials.recipe(catalog.get(matid), uv_span=span, uv_map=uv)
    if "thread_mask" in checked["maps"] and recipe["parameters"]["weave"] != "brocade":
        raise ValueError("thread_mask requires a brocade stack")
    source_sha = sha256(scene)
    out.mkdir(parents=True, exist_ok=False)
    request = {
        "scene": str(scene),
        "scene_sha256": source_sha,
        "object": obj,
        "slot": slot,
        "recipe": recipe,
        "texture_set_sha256": sha256(maps),
        "textures": checked,
        "render": render,
        "samples": samples,
    }
    job = out / "texture-request.json"
    job.write_text(json.dumps(request, ensure_ascii=False, indent=2))
    worker = Path(__file__).with_name("textures_blender.py")
    cmd = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "2",
        "--python-exit-code",
        "1",
        *blender_worker(worker, str(job), render=render, device="metal"),
    ]
    with (out / "blender.log").open("x") as log:
        proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=150)
    if proc.returncode:
        raise RuntimeError(f"texture material failed; see {out / 'blender.log'}")
    if sha256(scene) != source_sha or any(
        sha256(Path(e["path"])) != e["sha256"] for e in checked["maps"].values()
    ):
        raise RuntimeError("source scene or textures changed during the build")
    data = read_json(out / "manifest.json")
    data["blend_sha256"] = sha256(out / "textured.blend")
    if render:
        if not data["devices"]:
            raise RuntimeError("render has no Metal device evidence")
        png = out / "textured.png"
        data["preview_sha256"] = sha256(png)
        with Image.open(png) as frame:
            frame.load()
    (out / "manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return data


def _run(args):
    try:
        result = apply(
            args.scene.resolve(strict=True),
            args.object,
            args.slot,
            args.material,
            args.maps.resolve(strict=True),
            args.out.resolve(),
            args.uv,
            args.uv_span,
            render=args.render,
            samples=args.samples,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"astrally surface texture: {exc}", file=sys.stderr)
        return 2


def register(ops):
    p = ops.add_parser("texture", help="Apply pinned texture maps to an authored mesh and UV set")
    p.set_defaults(func=_run)
    p.add_argument("scene", type=Path)
    p.add_argument("object")
    p.add_argument("material")
    p.add_argument("maps", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--slot", type=int, default=0)
    p.add_argument("--uv", required=True)
    p.add_argument(
        "--uv-span", type=float, nargs=2, default=(100.0, 100.0), metavar=("U_MM", "V_MM")
    )
    p.add_argument(
        "--render", action="store_true", help="Render the authored camera with Cycles Metal"
    )
    p.add_argument("--samples", type=int, default=24)
