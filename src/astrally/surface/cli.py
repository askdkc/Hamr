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
    fiber_cli,
    garment_backing,
    garment_mesher,
    garments,
    groom_ir,
    hair_cloth,
    master,
    materials,
    metal_curves,
    mount,
    native_materials,
    prepare,
    report,
    shoulder_fit,
    textures,
)


def _master(args):
    if args.action == "init":
        draft = master.template(args.id, custom=args.custom)
        draft.check(args.file.parent)
        with args.file.open("x", encoding="utf-8") as stream:
            stream.write(draft.model_dump_json(indent=2, exclude_unset=True) + "\n")
        return {"file": str(args.file), **draft.report()}
    record = master.load(args.file)
    if args.action == "mtlx":
        return master.export_mtlx(record, args.out)
    return record.report()


def _entry(args):
    try:
        cmd = args.surface_op
        if cmd == "validate":
            result = catalog.validate()
        elif cmd == "master":
            result = _master(args)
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
    physical = ops.add_parser("master", help="Manage physical material data and evidence")
    actions = physical.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init", help="Create a new editable material record")
    init.add_argument("id")
    init.add_argument("file", type=Path)
    init.add_argument("--custom", action="store_true", help="Start without an atlas seed")
    actions.add_parser("check", help="Check units, provenance and observations").add_argument(
        "file", type=Path
    )
    export = actions.add_parser("mtlx", help="Export an approximate OpenPBR Surface material")
    export.add_argument("file", type=Path)
    export.add_argument("out", type=Path)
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
    fiber_cli.register(ops)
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
