"""Bind one reviewed brief to the actual catalog consumers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from astrally.movie.project import read_json, sha256

from . import catalog, garment_mesher, garments, groom_ir, materials


def _save(path, body):
    with path.open("x", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def prepare(brief, out, guides, *, with_blender=False, garment_fits=None):
    selection = catalog.plan(brief)
    layers = {item["id"]: item for item in selection["layers"]}
    if not guides.keys() <= layers.keys() or any(layers[k]["category"] != "groom" for k in guides):
        raise ValueError("each guide file must identify one groom layer in the brief")

    garment_fits = garment_fits or {}
    if not garment_fits.keys() <= layers.keys() or any(
        layers[k]["category"] != "garment" for k in garment_fits
    ):
        raise ValueError("each fit file must identify a garment layer in the brief")
    fits = {
        k: (garment_mesher.Fit.model_validate(read_json(file)), sha256(file))
        for k, file in garment_fits.items()
    }
    jobs = []
    for item in selection["layers"]:
        k = item["id"]
        record = catalog.get(item["template"])
        record["parameters"] = item["parameters_original_units"]
        cat = item["category"]
        if cat == "material":
            compiled = materials.recipe(record)
            jobs.append((k, cat, record, compiled))
        elif cat == "garment":
            compiled = garments.construction_plan(record["id"], parameters=record["parameters"])
            compiled["based_on"] = record
            if k in fits and item["overrides"]:
                raise ValueError(
                    "use the fit file for sizing; construction overrides need authored geometry"
                )
            jobs.append((k, cat, record, compiled))
        else:
            file = guides.get(k)
            if file is None:
                jobs.append((k, "author_guides", record, None))
            else:
                groom_ir.normalize_profile(record)
                if not file.is_file():
                    raise ValueError(f"missing authored guide file: {file}")
                jobs.append((k, cat, record, file))

    out.mkdir(parents=True, exist_ok=False)
    receipt = {
        "version": "astrally.surface-production/1",
        "brief_sha256": selection["brief_sha256"],
        "catalog_pins": selection["catalog_pins"],
        "products": [],
        "approved": False,
    }
    _save(out / "handoff.json", selection)
    for layer, cat, record, payload in jobs:
        root = out / layer
        root.mkdir()
        product = {"layer": layer, "category": cat, "catalog_id": record["id"]}
        if cat == "material":
            path = root / "material.json"
            _save(path, payload)
            product.update(status="recipe", file=str(path.relative_to(out)), sha256=sha256(path))
            if with_blender:
                result = materials.build_materials(
                    [record], ids=[record["id"]], out=root / "blender"
                )
                product.update(
                    status="editable_blender",
                    scene=str((root / "blender" / "materials.blend").relative_to(out)),
                    scene_sha256=result["result_sha256"],
                )
        elif cat == "garment":
            path = root / "construction.json"
            _save(path, payload)
            product.update(
                status="needs_fitted_geometry", file=str(path.relative_to(out)), sha256=sha256(path)
            )
            if layer in fits:
                fit, signature = fits[layer]
                actual = garment_mesher.create(
                    record["id"],
                    fit,
                    root / "mesh",
                    blender=None,
                    render=False,
                    angles=[0.0],
                    pixels=640,
                )
                obj = root / "mesh" / "costume.blend"
                product.update(
                    status="editable_analytic_garment",
                    scene=str(obj.relative_to(out)),
                    scene_sha256=sha256(obj),
                    fit_sha256=signature,
                    verified_parts=len(actual["verified_pieces"]),
                )
        elif cat == "groom":
            profile = root / "profile.json"
            _save(profile, record)
            meta = groom_ir.build(
                argparse.Namespace(
                    profile=profile,
                    template=None,
                    guides=payload,
                    styles=12,
                    sim_guides=48,
                    strands=768,
                    phase=0.0,
                    out=root / "shared",
                )
            )
            groom_ir.verified(root / "shared")
            product.update(
                status="shared_curve_packet",
                packet=str((root / "shared" / meta["packet"]).relative_to(out)),
                packet_sha256=meta["sha256"],
            )
        else:
            path = root / "seed.json"
            _save(path, record)
            product.update(
                status="needs_authored_geometry",
                file=str(path.relative_to(out)),
                sha256=sha256(path),
            )
        receipt["products"].append(product)
    _save(out / "receipt.json", receipt)
    return receipt


def _command(args):
    try:
        guides = {}
        for value in args.guides:
            key, eq, path = value.partition("=")
            if not eq or not key or not path or key in guides:
                raise ValueError("use one --guide LAYER=PATH per selected groom")
            guides[key] = Path(path).resolve(strict=True)
        fits = {}
        for value in args.garment_fits:
            key, eq, path = value.partition("=")
            if not eq or not key or not path or key in fits:
                raise ValueError("use one --garment-fit LAYER=PATH per selected garment")
            fits[key] = Path(path).resolve(strict=True)
        result = prepare(
            args.brief.resolve(strict=True),
            args.out.resolve(),
            guides,
            with_blender=args.blender_materials,
            garment_fits=fits,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        print(f"astrally surface prepare: {exc}", file=sys.stderr)
        return 2


def register(ops):
    p = ops.add_parser("prepare", help="Build recipes and opted-in assets from one surface brief")
    p.set_defaults(func=_command)
    p.add_argument("brief", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--guide", action="append", default=[], dest="guides", metavar="LAYER=PATH")
    p.add_argument("--blender-materials", action="store_true")
    p.add_argument(
        "--garment-fit",
        action="append",
        default=[],
        dest="garment_fits",
        metavar="LAYER=PATH",
        help="Build a garment from explicit sizing without claiming source likeness",
    )
