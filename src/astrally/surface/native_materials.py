"""Opt-in native GPU swatches for the surface atlas; no CPU render fallback."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image, ImageCms, ImageDraw, ImageFont

from astrally.movie.project import sha256

from . import catalog
from .materials import recipe

BASE = Path(__file__).resolve().parent
HOST = BASE / "native_materials.mm"
SHADER = BASE / "native_materials.metal"
MODE = {
    k: i
    for i, k in enumerate(
        ("smooth", "plain", "twill", "knit", "satin", "crepe", "brocade", "pile", "grain", "brush")
    )
}
DEFAULT = (
    "silk_satin",
    "latex_polished",
    "lycra_shiny",
    "velvet",
    "brocade",
    "brushed_steel",
    "fleece",
    "chiffon",
)


def packet(records, *, tile=192, warp_deg=0.0, span_mm=10.0, same_color=None, map_flags=0):
    """Versioned binary packet of catalogue-derived linear GPU parameters."""
    count = len(records)
    if not (1 <= count <= 32) or type(tile) is not int or not 96 <= tile <= 480:
        raise ValueError("select 1–32 materials and a tile size of 96–480")
    if not -360 <= warp_deg <= 360 or not 1 < span_mm <= 100:
        raise ValueError("warp rotation or millimetre preview span is out of bounds")
    cols = min(count, 4 if count <= 8 else 6)
    width, height = cols * tile, ((count + cols - 1) // cols) * tile
    if width * height > 5_000_000:
        raise ValueError("native swatches exceed five megapixels; reduce tile size")
    if len({r["id"] for r in records}) != count:
        raise ValueError("pick unique materials")
    if (
        type(map_flags) is not int
        or not 0 <= map_flags <= 15
        or (map_flags & 8 and not map_flags & 4)
    ):
        raise ValueError("unknown native texture flags")
    if map_flags & 1 and same_color is not None:
        raise ValueError("use either an albedo map or a controlled same colour")
    common = catalog.srgb_linear(same_color) if same_color is not None else None
    header = struct.pack(
        "<8s4I4f",
        b"ASTSW001",
        tile,
        cols,
        count,
        map_flags,
        math.radians(warp_deg),
        span_mm,
        0.0,
        0.0,
    )
    result = [header]
    for r in records:
        p = recipe(r)["parameters"]
        result.append(
            struct.pack(
                "<16f",
                *(common if common is not None else p["base_color_linear"]),
                p["roughness"],
                p["anisotropy"],
                p["metallic"],
                p["ior"] or 1.5,
                p["sheen_weight"],
                p["weave_pitch_mm"],
                p["bump_height_mm"],
                p["coat_weight"],
                p["coat_roughness"],
                MODE[p["weave"]],
                p["sheen_roughness"],
                p["thin_translucency_artist"],
                0.0,
            )
        )
    return b"".join(result), (width, height), cols


def texture_packet(maps, normal_format):
    """Decode bounded 8-bit maps; pixel addressing and colour sampling are GPU-side."""
    from hashlib import sha256 as digest

    if normal_format not in ("opengl", "directx"):
        raise ValueError("normal-format must be opengl or directx")
    kinds = ("albedo", "roughness", "normal")
    if set(maps) - set(kinds):
        raise ValueError("unknown native texture type")
    parts = [b"ASTMAP01"]
    flags = 0
    evidence = {}
    for index, kind in enumerate(kinds):
        if kind not in maps:
            continue
        f = Path(maps[kind])
        if f.stat().st_size > 32_000_000:
            raise ValueError(f"{kind} texture exceeds 32 MB")
        raw = f.read_bytes()
        with Image.open(BytesIO(raw)) as img:
            if (
                img.format not in {"PNG", "JPEG", "WEBP"}
                or img.mode not in {"RGB", "RGBA", "L", "LA", "P"}
                or getattr(img, "n_frames", 1) != 1
            ):
                raise ValueError(f"{kind} texture needs a still 8-bit PNG, JPEG or WebP")
            w, h = img.size
            if min(w, h) < 1 or max(w, h) > 4096 or w * h > 4_000_000:
                raise ValueError(f"{kind} texture is outside the 4 megapixel budget")
            if kind == "albedo" and (icc := img.info.get("icc_profile")):
                try:
                    colour = ImageCms.profileToProfile(
                        img.convert("RGB"),
                        BytesIO(icc),
                        ImageCms.createProfile("sRGB"),
                        outputMode="RGB",
                    )
                except ImageCms.PyCMSError as exc:
                    raise ValueError("unreadable albedo ICC profile") from exc
                image = colour.convert("RGBA")
            else:
                image = img.convert("RGBA")
            parts.extend((struct.pack("<II", w, h), image.tobytes()))
        flags |= 1 << index
        evidence[kind] = {
            "sha256": digest(raw).hexdigest(),
            "width": w,
            "height": h,
            "gpu_format": "rgba8unorm-srgb" if kind == "albedo" else "rgba8unorm",
        }
    if normal_format == "directx":
        if "normal" not in maps:
            raise ValueError("directx format requires a normal map")
        flags |= 8
    return b"".join(parts), flags, evidence


def _run(cmd, timeout=60):
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-2500:].strip() or "native Metal material host failed")
    return proc.stdout


def render(
    out: Path,
    records,
    *,
    tile=192,
    warp_deg=0.0,
    span_mm=10.0,
    same_color=None,
    maps=None,
    normal_format="opengl",
):
    """Render an analytic sphere board; GPU does all geometry and shading."""
    map_payload, flags, map_evidence = texture_packet(maps or {}, normal_format)
    raw, size, cols = packet(
        records,
        tile=tile,
        warp_deg=warp_deg,
        span_mm=span_mm,
        same_color=same_color,
        map_flags=flags,
    )
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"choose a fresh output directory: {out}")
    if sys.platform != "darwin":
        raise RuntimeError("native Metal swatches require macOS")
    clang = shutil.which("clang++")
    if not clang:
        raise RuntimeError("native Metal swatches require the local clang++ toolchain")
    with TemporaryDirectory(prefix="astrally-native-materials-") as scratch:
        directory = Path(scratch)
        exe, inp, pix = (directory / name for name in ("render", "swatch.bin", "rgba"))
        inp.write_bytes(raw)
        _run(
            [
                clang,
                "-std=c++20",
                "-O2",
                "-fobjc-arc",
                "-framework",
                "Foundation",
                "-framework",
                "Metal",
                str(HOST),
                "-o",
                str(exe),
            ]
        )
        command = [str(exe), str(SHADER), str(inp), str(pix)]
        if flags:
            map_file = directory / "maps.bin"
            map_file.write_bytes(map_payload)
            command.append(str(map_file))
        result = json.loads(_run(command))
        if (
            result.get("backend") != "native-metal-compute"
            or not result.get("device")
            or result.get("command_status") != "completed"
            or (result.get("width"), result.get("height")) != size
            or result.get("threads") != size[0] * size[1]
            or result.get("map_flags") != flags
        ):
            raise RuntimeError("Metal swatch hardware proof did not match this packet")
        pixel_data = pix.read_bytes()
        if len(pixel_data) != size[0] * size[1] * 4:
            raise RuntimeError("wrong Metal swatch readback length")
        image = Image.frombytes("RGBA", size, pixel_data).convert("RGB")
        if image.getextrema() == ((0, 0), (0, 0), (0, 0)):
            raise RuntimeError("Metal swatch GPU returned an empty frame")
        # Presentation text only. Every sphere pixel comes from the Metal byte readback.
        sheet = image.copy()
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default()
        for i, row in enumerate(records):
            x, y = (i % cols) * tile, (i // cols) * tile
            draw.text((x + 8, y + tile - 21), row["id"], fill="#e2e3ef", font=font)
        out.mkdir(parents=True, exist_ok=False)
        image.save(out / "raw.png")
        sheet.save(out / "swatches.png")
        result.update(
            mode="procedural sphere and approximate layered microfacet shading; no measured BSDF",
            material_ids=[r["id"] for r in records],
            material_families=[r["parameters"]["weave"] for r in records],
            same_color_srgb=same_color,
            native_texture_maps=map_evidence,
            normal_format=normal_format if "normal" in map_evidence else None,
            uv="rotated planar sphere projection; top-left map origin; mipmapped repeat",
            warp_deg=warp_deg,
            span_mm=span_mm,
            tile=tile,
            cols=cols,
            host_sha256=sha256(HOST),
            shader_sha256=sha256(SHADER),
            raw_png_sha256=sha256(out / "raw.png"),
        )
        (out / "proof.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def command(args):
    try:
        ids = args.ids or DEFAULT
        records = catalog.templates("material") if ids == ["all"] else [catalog.get(x) for x in ids]
        result = render(
            args.out,
            records,
            tile=args.tile,
            warp_deg=args.warp_deg,
            span_mm=args.span_mm,
            same_color=args.same_color,
            maps={
                name: path
                for name in ("albedo", "roughness", "normal")
                if (path := getattr(args, name + "_map")) is not None
            },
            normal_format=args.normal_format,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"astrally surface metal-swatches: {exc}", file=sys.stderr)
        return 2


def register(ops: argparse._SubParsersAction[Any]) -> None:
    p = ops.add_parser("metal-swatches", help="Render the surface atlas on a native Metal device")
    p.add_argument("out", type=Path)
    p.add_argument("--ids", nargs="+", help="Atlas material IDs, or all")
    p.add_argument("--tile", type=int, default=192)
    p.add_argument("--warp-deg", type=float, default=0.0)
    p.add_argument("--span-mm", type=float, default=10.0)
    p.add_argument("--same-color", help="Controlled matching sRGB colour, e.g. '#756790'")
    p.add_argument("--albedo-map", type=Path, help="8-bit sRGB RGB texture")
    p.add_argument("--roughness-map", type=Path, help="8-bit linear texture; red is roughness")
    p.add_argument("--normal-map", type=Path, help="8-bit raw tangent normal RGB")
    p.add_argument("--normal-format", choices=("opengl", "directx"), default="opengl")
    p.set_defaults(func=command)
