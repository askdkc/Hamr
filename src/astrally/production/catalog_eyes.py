"""Native eye relief templates from the supplied Eye Geometry Atlas, not measured meshes."""

from __future__ import annotations

import argparse
import json
import math
import sys
from importlib.resources import files
from pathlib import Path

import numpy as np

from astrally.direct.astrmesh import write_pose
from astrally.movie.project import sha256

from .eye_traces import records as trace_records
from .eye_traces import template as trace_template

N = 161
U = np.linspace(0.0, 1.0, N)
PALE = np.array([0.97, 0.94, 0.97])


def entries():
    return json.loads(
        files("astrally.production").joinpath("data/eye-catalog-v1.json").read_bytes()
    )["entries"]


def ledge(aperture, name):
    if name + "_trace" in aperture:
        x, y = np.asarray(aperture[name + "_trace"]).T
        return np.interp(U, x, y)
    pts = []
    t = np.linspace(0.0, 1.0, 129)[:, None]
    basis = np.hstack([(1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3])
    for i, segment in enumerate(aperture[name + "_beziers"]):
        pts.extend((basis @ np.asarray(segment))[int(i > 0) :])
    x, y = np.asarray(pts).T
    if np.any(np.diff(x) <= 0) or not np.allclose([x[0], x[-1]], [0.0, 1.0]):
        raise ValueError("catalog lid is not monotonic from medial to temporal")
    return np.interp(U, x, y)


def rgb(hex_value):
    return np.frombuffer(bytes.fromhex(hex_value.removeprefix("#")), np.uint8) / 255


class Mesh:
    def __init__(self):
        self.points, self.faces, self.colors = [], [], []

    def strip(self, x, y0, y1, z, color, origin, scale=1.0):
        color_at = color if callable(color) else lambda y: np.broadcast_to(color, (len(y), 3))
        ox, oy = origin
        p = np.stack(
            [
                np.column_stack((ox + x * scale, oy + y * scale, z - 0.05 * (x - 0.5) ** 2))
                for y in (y0, y1)
            ],
            axis=1,
        )
        c = np.stack([color_at(y) for y in (y0, y1)], axis=1)
        for k in np.flatnonzero((y1[:-1] - y0[:-1] > 1e-8) | (y1[1:] - y0[1:] > 1e-8)):
            j = len(self.points)
            self.points.extend([p[k, 0], p[k, 1], p[k + 1, 0], p[k + 1, 1]])
            self.faces.extend([[j, j + 1, j + 2, 4], [j + 1, j + 3, j + 2, 4]])
            self.colors.extend(
                [[c[k, 0], c[k, 1], c[k + 1, 0]], [c[k, 1], c[k + 1, 1], c[k + 1, 0]]]
            )

    def lash_triangle(self, points, z, color, origin):
        ox, oy = origin
        j = len(self.points)
        self.points.extend((x + ox, y + oy, z - 0.05 * (x - 0.5) ** 2) for x, y in points)
        self.faces.append([j, j + 1, j + 2, 4])
        self.colors.append([color, color, color])

    def rim_wall(self, x, y, tint, origin):
        ox, oy = origin
        for k in range(len(x) - 1):
            a, b = x[k : k + 2]
            c, d = y[k : k + 2]
            za, zb = (0.012 - 0.05 * (v - 0.5) ** 2 for v in (a, b))
            j = len(self.points)
            self.points.extend(
                (
                    (ox + a, oy + c, za),
                    (ox + a, oy + c, za - 0.05),
                    (ox + b, oy + d, zb),
                    (ox + b, oy + d, zb - 0.05),
                )
            )
            self.faces.extend(((j, j + 1, j + 2, 4), (j + 1, j + 3, j + 2, 4)))
            self.colors.extend(([tint] * 3, [tint] * 3))

    def write(self, path):
        normals = np.broadcast_to([0.0, 0.0, 1.0], (len(self.faces), 3, 3))
        return write_pose(path, self.points, self.faces, normals, self.colors)


def add_eye(mesh, entry, origin=(0.0, 0.0), blink=0.0, lower_lashes=0, mask_insert=False):
    aperture, iris, line = (entry[k] for k in ("aperture", "iris", "eyeliner"))
    a, b = ledge(aperture, "upper"), ledge(aperture, "lower")
    if np.max(a - b) > 1e-6:
        raise ValueError("catalog eyelids cross")
    close = 0.24 * a + 0.76 * b
    a, b = (a * (1 - blink) + close * blink, b * (1 - blink) + close * blink)
    dark = rgb(line["color"])
    seat = -0.18 if mask_insert else 0.0
    if mask_insert:
        # The plate is larger than the opening. Do not fake occlusion by pre-clipping it;
        # opaque shell triangles (with a literal hole) supply off-axis occlusion.
        skin = rgb("#e8c2b6")
        mesh.strip(U, np.full(N, -1.18), a, 0.012, skin, origin)
        mesh.strip(U, b, np.full(N, 1.18), 0.012, skin, origin)
        for ends in ((-0.68, 0.0), (1.0, 1.68)):
            wing = np.linspace(*ends, 81)
            mesh.strip(wing, np.full(81, -1.18), np.full(81, 1.18), 0.012, skin, origin)
        mesh.rim_wall(U, a, rgb("#bd938d"), origin)
        mesh.rim_wall(U, b, rgb("#bd938d"), origin)
        plate = np.linspace(-0.36, 1.36, 201)
        mesh.strip(plate, np.full(201, -0.97), np.full(201, 0.97), seat, PALE, origin)
        fill_top, fill_bottom = np.full(N, -0.97), np.full(N, 0.97)
    else:
        mesh.strip(U, a, b, 0.0, PALE, origin)
        fill_top, fill_bottom = a, b
    cx, cy = iris["center"]
    w = iris["width_over_aperture_width"] / 2
    h = iris["height_over_aperture_height"] * aperture["height_over_width"] / 2

    def mark(x, y, rx, ry, z, color):
        u = (U - x) / rx
        ext = ry * np.sqrt(np.maximum(0.0, 1.0 - u * u))
        lo, hi = np.maximum(fill_top, y - ext), np.minimum(fill_bottom, y + ext)
        mesh.strip(U, lo, np.maximum(lo, hi), z + seat, color, origin)

    top, bottom = (rgb(iris[k]) for k in ("top_color", "bottom_color"))
    rim = iris["limbal_ring_width_fraction"]
    mark(cx, cy, w, h, 0.012, top * 0.67)
    mark(
        cx,
        cy,
        w * (1 - rim),
        h * (1 - rim),
        0.024,
        lambda y: top + np.clip((y - cy + h) / (2 * h), 0.0, 1.0)[:, None] * (bottom - top),
    )

    def clipped(lo, hi, z, color):
        ext = h * np.sqrt(np.maximum(0.0, 1.0 - ((U - cx) / w) ** 2))
        lo = np.maximum.reduce((fill_top, lo, cy - ext))
        hi = np.minimum.reduce((fill_bottom, hi, cy + ext))
        mesh.strip(U, lo, np.maximum(lo, hi), z + seat, color, origin)

    def polygon(points, z, color):
        edges = list(zip(points, np.roll(points, -1, axis=0), strict=True))
        hits = []
        for u in U:
            ys = []
            for (x1, y1), (x2, y2) in edges:
                if min(x1, x2) <= u < max(x1, x2):
                    ys.append(y1 + (u - x1) / (x2 - x1) * (y2 - y1))
            hits.append(sorted(ys))
        # Fill each vertical span; collapsed ends do not cover the lid.
        for band in range(max(map(len, hits)) // 2):
            lo, hi = np.array(
                [ys[2 * band : 2 * band + 2] if len(ys) > 2 * band else [cy, cy] for ys in hits]
            ).T
            clipped(lo, hi, z, color)

    def ring(rx, ry, size, z, color):
        u = (U - cx) / rx
        outer = ry * np.sqrt(np.maximum(0.0, 1.0 - u * u))
        inner = (ry - size) * np.sqrt(np.maximum(0.0, 1.0 - ((U - cx) / (rx - size)) ** 2))
        clipped(cy - outer, cy - inner, z, color)
        clipped(cy + inner, cy + outer, z, color)

    if iris["radial_fibers"]:
        for j in range(44):
            theta = j * math.tau / 44
            length = 0.62 + 0.13 * math.sin(j * 5.7)
            start = np.array([cx + w * length * math.cos(theta), cy + h * length * math.sin(theta)])
            stop = np.array(
                [cx + w * 0.93 * math.cos(theta + 0.025), cy + h * 0.93 * math.sin(theta + 0.025)]
            )
            d = stop - start
            offset = np.array([-d[1], d[0]]) * (0.0035 / np.linalg.norm(d))
            polygon(
                np.array([start - offset, stop - offset, stop + offset, start + offset]),
                0.028,
                top * 0.45 + bottom * 0.55,
            )

    pr, ph = w * iris["pupil_width_fraction"], h * iris["pupil_height_fraction"]
    motif = iris["pattern"]
    ink = rgb("#191521")
    if motif in {"star6", "diamond", "clover"}:
        n = {"star6": 12, "diamond": 4, "clover": 64}[motif]
        theta = np.arange(n) * math.tau / n - np.pi / 2
        if motif == "star6":
            r = np.where(np.arange(n) % 2 == 0, 1.0, 0.22)
            pigment = ink
        elif motif == "clover":
            r = 0.73 + 0.27 * np.cos(4 * theta)
            pigment = rgb("#d0e6bd")
        else:
            r = 1.0
            pigment = rgb(iris.get("motif_color", "#e3d391"))
        polygon(
            np.column_stack((cx + pr * r * np.cos(theta), cy + ph * r * np.sin(theta))),
            0.036,
            pigment,
        )
    else:
        mark(cx, cy, pr, ph, 0.036, top if motif == "oval_ring" else ink)
        if motif == "oval_ring":
            ring(pr, ph, 0.009, 0.040, rgb("#8ddbe3" if entry["id"] == "G07" else "#e8e0ca"))
        if motif in {"rings", "tomoe3"}:
            pigment = rgb("#b44b37") if entry["id"] == "A14" else top
            for ratio in (0.43, 0.78):
                ring(w * ratio, h * ratio, 0.007, 0.040, pigment)
        if motif == "tomoe3":
            for theta in np.arange(3) * math.tau / 3:
                mark(
                    cx + w * 0.65 * math.cos(theta),
                    cy + h * 0.65 * math.sin(theta),
                    0.023,
                    0.023,
                    0.045,
                    ink,
                )
    for glint in iris["highlights"]:
        mark(
            cx + w * glint["u"],
            cy + h * glint["v"],
            w * glint["rx"],
            h * glint["ry"],
            0.048,
            PALE * glint["opacity"] + top * (1 - glint["opacity"]),
        )
    # Thin nasal line; most width is toward the temporal quarter, not a uniform oval stroke.
    upper = line["upper_width_over_aperture_width"]
    lower = line["lower_width_over_aperture_width"]
    tapered = np.sin(np.pi * U) ** 0.42
    weight = tapered * (0.13 + 0.87 * U**0.8)
    if "upper_stroke" in line:
        for side, lid, open_lid in (
            ("upper", a, ledge(aperture, "upper")),
            ("lower", b, ledge(aperture, "lower")),
        ):
            x, w = np.asarray(line[side + "_stroke"]).T
            stroke = np.interp(U, x, w)
            low, high = (lid - stroke, lid) if side == "upper" else (lid, lid + stroke)
            mesh.strip(U, low, high, 0.06 if side == "upper" else 0.061, dark, origin)
            for triangle in line[side + "_lashes"]:
                shifted = [(x, y + np.interp(x, U, lid - open_lid)) for x, y in triangle]
                mesh.lash_triangle(shifted, 0.074, dark, origin)
                # Root samples may be a few source pixels away from the interpolated
                # shell opening. Weld the root only; retain the measured free tip.
                p, q = shifted[:2]
                r1, r2 = [
                    (min(1.0, max(0.0, px)), float(np.interp(px, U, lid))) for px, _ in (p, q)
                ]
                mesh.lash_triangle([p, q, r2], 0.073, dark, origin)
                mesh.lash_triangle([p, r2, r1], 0.073, dark, origin)
    else:
        mesh.strip(U, a - upper * weight * 0.82, a + upper * weight * 0.18, 0.06, dark, origin)
        mesh.strip(U, b - lower * tapered * 0.15, b + lower * tapered * 0.85, 0.061, dark, origin)

    def lashes(count, edge, below):
        for i in range(count):
            u0 = 0.72 + 0.22 * i / max(1, count - 1)
            y0 = np.interp(u0, U, edge)
            t = np.linspace(0, 1, 18)
            x = u0 + (0.05 + 0.008 * i) * t
            dy = (0.069 if below else -0.123) * (1 - 0.071 * i)
            y = y0 + dy * t + (0.02 if below else 0.044) * t * t
            thick = (lower * 0.68 if below else upper * 0.4) * (1 - t) ** 1.25
            mesh.strip(x, y - thick, y + thick, 0.074, dark, origin)

    lashes(line["outer_lash_count"], a, False)
    # The source has lower eyeliner width, not a count of lower lashes. Never infer evidence.
    lashes(lower_lashes, b, True)


def build(out, selected, blink, lower_lashes, traced=False, *, mask_insert=False, yaw=None):
    traces = (
        [trace_template(row) for row in trace_records()] if traced or selected is not None else []
    )
    values = traces if traced else entries() + traces
    if selected is not None:
        values = [e for e in values if e["id"] == selected]
    if not values:
        raise ValueError(f"unknown catalog ID: {selected}")
    if not 1 <= len(blink) <= 48 or not all(math.isfinite(b) and 0 <= b <= 1 for b in blink):
        raise ValueError("expected 1 to 48 blink weights in [0, 1]")
    if not 0 <= lower_lashes <= 6:
        raise ValueError("lower lashes must be 0 to 6")
    if mask_insert and (selected is None or "upper_trace" not in values[0]["aperture"]):
        raise ValueError("mask insert requires a single image-trace ID")
    if yaw is not None and (
        len(yaw) != len(blink) or not all(math.isfinite(x) and abs(x) <= 60 for x in yaw)
    ):
        raise ValueError("provide one angle in [-60,60] per pose")
    atlas = selected is None
    # Stable row-major grid, one eye per tile, five columns. Extra margin protects lashes.
    width, height, units = (1440, 1440, 7.2) if atlas else (640, 480, 1.08)
    layout = (
        [
            (
                e["id"],
                (i % 5 - 2) * 1.38 - 0.5,
                (i // 5 - (math.ceil(len(values) / 5) - 1) / 2) * 1.16,
            )
            for i, e in enumerate(values)
        ]
        if atlas
        else [(selected, -0.5, 0.0)]
    )
    if mask_insert:
        width, height, units = 768, 672, 2.8
    intent = {
        "source": [
            "image_trace" if "upper_trace" in v["aperture"] else "supplied_atlas_v1" for v in values
        ],
        "scope": "frontal relief; measured raster traces and authored templates are distinct",
        "unsupported": [
            "corneal refraction",
            "face fitting",
        ],
        "lower_lashes_override": lower_lashes,
        "blink": blink,
        "layering": "cut-face-shell / rear iris plate" if mask_insert else "eye relief",
        "layout": [dict(id=key, x=x, y=y) for key, x, y in layout],
        "entries": values,
    }
    trace_grid = atlas and traced
    open_bounds = {}
    if trace_grid:
        for entry in values:
            local = Mesh()
            add_eye(local, entry, lower_lashes=lower_lashes)
            p = np.asarray(local.points)[:, :2]
            low, high = p.min(axis=0), p.max(axis=0)
            scale = min(1.0, *([1.16, 0.96] / (high - low)))
            open_bounds[entry["id"]] = ((low + high) / 2, scale)

    out.mkdir(parents=True, exist_ok=False)
    ref = out / "intent.json"
    ref.write_text(json.dumps(intent, indent=2, ensure_ascii=False), encoding="utf-8")
    poses = []
    for i, weight in enumerate(blink):
        mesh = Mesh()
        for entry, (_, x, y) in zip(values, layout, strict=True):
            if trace_grid:
                tile = Mesh()
                add_eye(tile, entry, (0.0, 0.0), weight, lower_lashes)
                center, scale = open_bounds[entry["id"]]
                points = np.asarray(tile.points)
                points[:, :2] = (points[:, :2] - center) * scale + [x + 0.5, y]
                offset = len(mesh.points)
                mesh.points.extend(points.tolist())
                mesh.faces.extend((np.asarray(tile.faces) + [offset, offset, offset, 0]).tolist())
                mesh.colors.extend(tile.colors)
            else:
                add_eye(mesh, entry, (x, y), weight, lower_lashes, mask_insert)
        path = out / f"eye-{i:02d}.astrmesh"
        poses.append(dict(file=path.name, sha256=mesh.write(path)))
    recipe = {
        "version": "astrally.render/1",
        "backend": "metal",
        "reference": {"file": ref.name, "sha256": sha256(ref)},
        "direction": "Orthographic palette-neutral eye relief",
        "origin": "Catalog contours, ink layers and iris relief; see intent.json for provenance",
        "source": {
            "kind": "astrmesh/1",
            "poses": poses,
            "center": [0.0, 0.0, 0.0],
            "height_units": units,
            "depth_units": 4.0,
        },
        "width": width,
        "height": height,
        "fps": 12,
        "pivot": [0.0, 0.0, 0.0],
        "yaw": yaw if yaw is not None else [0.0] * len(blink),
    }
    recipe_path = out / "metal.json"
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding="utf-8")
    return {"recipe": str(recipe_path), "templates": len(values), "poses": len(poses)}


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("eye-catalog", help="Build native Metal templates from the supplied atlas")
    p.set_defaults(func=main)
    ops = p.add_subparsers(dest="catalog_op", required=True)
    ops.add_parser("list", help="List authored IDs and separate raster-trace IDs")
    show = ops.add_parser("show-trace", help="Show source pixels, lashes and provenance")
    show.add_argument("trace_id")
    verify = ops.add_parser("verify-traces", help="Check local source images, hashes and crops")
    verify.add_argument("root", type=Path, help="Directory containing the evidence output tree")
    verify.add_argument("ids", nargs="*", help="Trace IDs (default: all)")
    make = ops.add_parser("build", help="Build one template or the complete Metal contact sheet")
    make.add_argument("out", type=Path)
    make.add_argument("--id", help="e.g. A01 or G09; omit for a 26-template contact sheet")
    make.add_argument("--image-traces", action="store_true", help="Build only raster-traced eyes")
    make.add_argument("--blink", nargs="+", type=float, default=[0.0])
    make.add_argument("--lower-lashes", type=int, default=0)
    make.add_argument(
        "--mask-insert",
        action="store_true",
        help="Cut a real shell opening and place eye on a rear plate",
    )
    make.add_argument("--yaw", nargs="+", type=float, help="One view angle per pose")


def main(args: argparse.Namespace) -> int:
    try:
        if args.catalog_op == "list":
            for item in entries() + [trace_template(row) for row in trace_records()]:
                print(item["id"], item["character"], item["family"], sep="\t")
        elif args.catalog_op == "verify-traces":
            from .eye_traces import verify_sources

            print(
                json.dumps(
                    verify_sources(args.root, args.ids or None), ensure_ascii=False, indent=2
                )
            )
        elif args.catalog_op == "show-trace":
            raw = next((row for row in trace_records() if row["id"] == args.trace_id), None)
            if raw is None:
                raise ValueError(f"unknown image trace: {args.trace_id}")
            print(json.dumps(raw, ensure_ascii=False, indent=2))
        else:
            print(
                json.dumps(
                    build(
                        args.out.resolve(),
                        args.id,
                        args.blink,
                        args.lower_lashes,
                        args.image_traces,
                        mask_insert=args.mask_insert,
                        yaw=args.yaw,
                    )
                )
            )
        return 0
    except (ValueError, OSError) as exc:
        print(f"astrally eye-catalog: {exc}", file=sys.stderr)
        return 2
