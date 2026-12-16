"""Rasterize the rear depth of an actual rigid costume piece for sampled cape contact."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

from astrally.movie.project import read_json


def grid(ir, patch, parts, *, spacing=0.005, clearance=0.003):
    if ir.get("version") != "astrally.garment-construction/1":
        raise ValueError("expected a garment construction IR")
    if not (0.002 <= spacing <= 0.03 and 0.0 <= clearance <= 0.02):
        raise ValueError("backing spacing or clearance outside physical guardrails")
    samples = np.asarray(patch["vertices_m"], float)
    if samples.ndim != 2 or samples.shape[1] != 3 or not np.isfinite(samples).all():
        raise ValueError("expected finite cloth vertices")
    lo = np.floor((samples[:, :2].min(axis=0) - 0.045) / spacing) * spacing
    hi = np.ceil((samples[:, :2].max(axis=0) + 0.045) / spacing) * spacing
    nx, ny = (np.ceil((hi - lo) / spacing).astype(int) + 1).tolist()
    if nx * ny > 100_000:
        raise ValueError("backing raster exceeds sample budget")
    keys = set(parts)
    pieces = [p for p in ir["pieces"] if p["id"] in keys]
    if (
        not keys
        or {p["id"] for p in pieces} != keys
        or any(p["binding"] != "rigid" for p in pieces)
    ):
        raise ValueError("all selected backing IDs must be actual rigid pieces")
    z = np.full((ny, nx), np.inf, dtype=float)
    for piece in pieces:
        # Mesh authoring uses Blender's x/right, -Y/front, Z/up convention.
        mesh = np.asarray(piece["vertices"], float)[:, [0, 2, 1]] * [1.0, 1.0, -1.0]
        for face in piece["faces"]:
            if len(face) not in (3, 4):
                raise ValueError("expected indexed triangles or quads")
            for idx in (
                [face]
                if len(face) == 3
                else [[face[0], face[1], face[2]], [face[0], face[2], face[3]]]
            ):
                v = mesh[idx]
                if not np.isfinite(v).all():
                    raise ValueError("nonfinite rigid mesh")
                p, q, r = v[:, :2]
                matrix = np.column_stack([q - p, r - p])
                if abs(np.linalg.det(matrix)) < 1e-10:
                    continue
                lb = np.maximum(0, np.ceil((v[:, :2].min(axis=0) - lo) / spacing).astype(int) - 1)
                ub = np.minimum(
                    [nx - 1, ny - 1],
                    np.floor((v[:, :2].max(axis=0) - lo) / spacing).astype(int) + 1,
                )
                if any(lb > ub):
                    continue
                ix, iy = np.meshgrid(np.arange(lb[0], ub[0] + 1), np.arange(lb[1], ub[1] + 1))
                xy = lo + spacing * np.stack((ix, iy), axis=-1)
                uv = (xy - p) @ np.linalg.inv(matrix).T
                keep = (np.min(uv, axis=-1) >= -1e-8) & (uv.sum(axis=-1) <= 1 + 1e-8)
                if not np.any(keep):
                    continue
                values = (
                    v[0, 2] + uv[..., 0] * (v[1, 2] - v[0, 2]) + uv[..., 1] * (v[2, 2] - v[0, 2])
                )
                z[iy[keep], ix[keep]] = np.minimum(z[iy[keep], ix[keep]], values[keep])
    count = np.isfinite(z).sum()
    if count == 0:
        raise ValueError("no sampled overlap between rigid backing and cloth domain")
    return {
        "version": "astrally.cloth-backstop/1",
        "x0": float(lo[0]),
        "y0": float(lo[1]),
        "dx": spacing,
        "dy": spacing,
        "nx": nx,
        "ny": ny,
        "values_z_m": [float(v) if math.isfinite(v) else None for v in z.ravel()],
        "clearance_m": clearance,
    }


def command(args):
    try:
        result = grid(
            read_json(args.ir),
            read_json(args.patch),
            args.parts,
            spacing=args.spacing,
            clearance=args.clearance,
        )
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.write("\n")
        print(
            json.dumps(
                {
                    "backing": str(args.out),
                    "samples": len(result["values_z_m"]),
                    "solid": sum(v is not None for v in result["values_z_m"]),
                }
            )
        )
        return 0
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        print(f"astrally surface garment-backing: {exc}", file=sys.stderr)
        return 2


def register(ops):
    p = ops.add_parser(
        "garment-backing", help="Sample an actual rigid rear surface for cape safety"
    )
    p.add_argument("ir", type=Path)
    p.add_argument("patch", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--parts", nargs="+", required=True)
    p.add_argument("--spacing", type=float, default=0.005)
    p.add_argument("--clearance", type=float, default=0.003)
    p.set_defaults(func=command)
