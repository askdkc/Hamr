"""Unified read-only discovery for Astrally's independent production catalogues."""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata

from astrally.eyes.curves import library as eyes_library
from astrally.production.catalog_eyes import entries as eye_designs
from astrally.production.eye_traces import records as eye_traces
from astrally.surface import catalog as surface

COLLECTIONS = ("surface", "pixar-research", "eye-design", "eye-observation", "eye-trace")
CATEGORIES = ("groom", "material", "garment", "eye", "research")


def fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def entries():
    def add(collection, key, category, name, evidence, record, route, renderer=None):
        return {
            "id": key,
            "name": name,
            "collection": collection,
            "category": category,
            "evidence": evidence,
            "renderer": renderer,
            "entry_point": route,
            "record": record,
        }

    for row in surface.templates():
        key, cat = row["id"], row["category"]
        route, renderer = {
            "groom": (
                ["astrally", "surface", "groom", "generate", "OUT", "--template", key],
                "shared curves, when supported",
            ),
            "material": (["astrally", "surface", "material", key, "OUT"], "Blender"),
            "garment": (
                ["astrally", "surface", "garment-mesh", key, "-o", "OUT"],
                "Blender (analytic fit)",
            ),
        }[cat]
        if cat == "groom" and row.get("representation") != "curves":
            route = ["astrally", "surface", "show", key]
            renderer = "author geometry and attachment; no curve auto-converter"
        yield add("surface", key, cat, row["name"], row["evidence"], row, route, renderer)
    for row in surface.pixar()["profiles"]:
        key = row["id"]
        yield add(
            "pixar-research",
            key,
            "research",
            row["name"],
            "research_proposal",
            row,
            ["astrally", "surface", "profile", key],
        )
    for row in eye_designs():
        key = row["id"]
        yield add(
            "eye-design",
            key,
            "eye",
            row["character"],
            "authored_approximation_not_measured",
            row,
            ["astrally", "eye-catalog", "build", "OUT", "--id", key],
            "Metal",
        )
    models, observations = eyes_library()
    for key, row in observations.items():
        yield add(
            "eye-observation",
            key,
            "eye",
            row["name"],
            "raster_trace_with_visibility_limits",
            {"observation": row, "model": models[key]},
            ["astrally", "eyes", "show", key],
            "Blender and Metal study",
        )
    for row in eye_traces():
        key = row["id"]
        yield add(
            "eye-trace",
            key,
            "eye",
            row["character"],
            "raster_trace_with_visibility_limits",
            row,
            ["astrally", "eye-catalog", "show-trace", key],
            "Metal",
        )


def inventory():
    result = list(entries())
    keys = [(r["collection"], fold(r["id"])) for r in result]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate ID in one catalogue collection")
    return result


def select(collection=None, category=None, query=None):
    words = fold(query).split() if query else []
    matches = []
    for item in inventory():
        if collection not in (None, item["collection"]) or category not in (None, item["category"]):
            continue
        index = fold(json.dumps(item, ensure_ascii=False))
        if all(word in index for word in words):
            title = fold(item["id"] + " " + item["name"])
            matches.append((sum(word in title for word in words), item))
    yield from (item for _, item in sorted(matches, key=lambda row: -row[0]))


def detail(key, collection=None):
    found = [i for i in select(collection) if fold(i["id"]) == fold(key)]
    if not found:
        raise ValueError(f"ID {key!r} not found; see astrally catalog list")
    if len(found) != 1:
        raise ValueError(f"ambiguous ID {key!r}; select --collection")
    return found[0]


def _summary(item):
    return {key: val for key, val in item.items() if key != "record"}


def command(args):
    try:
        if args.catalog_op == "show":
            output = detail(args.id, args.collection)
        elif args.catalog_op == "validate":
            base = surface.validate()
            count = {c: 0 for c in COLLECTIONS}
            for item in inventory():
                count[item["collection"]] += 1
            output = {"collections": count, "surface": base}
        else:
            output = [_summary(item) for item in select(args.collection, args.category, args.query)]
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"astrally catalog: {exc}", file=sys.stderr)
        return 2


def register(parsers: argparse._SubParsersAction) -> None:
    group = parsers.add_parser("catalog", help="Search the surface, research and eye catalogues")
    group.set_defaults(func=command)
    ops = group.add_subparsers(dest="catalog_op", required=True)
    ls = ops.add_parser("list", help="List indexed production IDs (JSON)")
    ls.add_argument("--collection", choices=COLLECTIONS)
    ls.add_argument("--category", choices=CATEGORIES)
    ls.add_argument("--query", help="Filter by words in names, IDs and source records")
    show = ops.add_parser("show", help="Show source record and the actual consumer command")
    show.add_argument("id")
    show.add_argument("--collection", choices=COLLECTIONS)
    ops.add_parser("validate", help="Verify source catalogs and count entries separately")
