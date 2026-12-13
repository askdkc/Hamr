"""Astrally's surface master catalog, shared assets and production entry points."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import (
    catalog,
    compare,
    contact_review,
    dynamics,
    garment_backing,
    garment_mesher,
    garments,
    groom_ir,
    hair_cloth,
    materials,
    metal_curves,
    mount,
    native_materials,
    prepare,
    report,
    shoulder_fit,
    textures,
)


def _entry(args):
    try:
        cmd = args.surface_op
        if cmd == "validate":
            result = catalog.validate()
        elif cmd == "list":
            result = [
                {"id": r["id"], "category": r["category"], "name": r["name"]}
                for r in catalog.templates(args.category)
            ]
        elif cmd == "show":
            result = catalog.get(args.template)
        elif cmd == "profile":
            result = catalog.profile(args.profile) if args.profile else catalog.pixar()
        elif cmd == "brief-example":
            result = catalog.example()
        elif cmd == "report":
            result = report.build(args.out)
        elif cmd == "plan":
            result = catalog.plan(args.brief.resolve(strict=True))
            if args.out:
                with args.out.open("x", encoding="utf-8") as stream:
                    json.dump(result, stream, ensure_ascii=False, indent=2)
                    stream.write("\n")
        else:
            raise ValueError("unknown surface operation")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"astrally surface: {exc}", file=sys.stderr)
        return 2


def register(parsers: argparse._SubParsersAction) -> None:
    surface = parsers.add_parser("surface", help="Browse and build character surface layers")
    ops = surface.add_subparsers(dest="surface_op", required=True)
    ops.add_parser("validate", help="Verify catalog pins, cross-references and color space")
    ls = ops.add_parser("list", help="List the 69 design templates")
    ls.add_argument("--category", choices=catalog.CATEGORIES)
    ops.add_parser("show", help="Show a design seed").add_argument("template")
    ops.add_parser("profile", help="Show the separate Pixar research records").add_argument(
        "profile", nargs="?"
    )
    ops.add_parser("brief-example", help="Print a versioned surface brief")
    plan = ops.add_parser("plan", help="Resolve references, source IDs and SI parameters")
    plan.add_argument("brief", type=Path)
    plan.add_argument("-o", "--out", type=Path)
    ops.add_parser("report", help="Export an offline preview catalog").add_argument(
        "out", type=Path
    )
    surface.set_defaults(func=_entry)
    prepare.register(ops)
    compare.register(ops)
    contact_review.register(ops)
    dynamics.register(ops)
    groom_ir.register(ops)
    hair_cloth.register(ops)
    garments.register(ops)
    garment_mesher.register(ops)
    shoulder_fit.register(ops)
    garment_backing.register(ops)
    materials.register_materials(ops, catalog.atlas)
    metal_curves.register(ops)
    mount.register(ops)
    native_materials.register(ops)
    textures.register(ops)
