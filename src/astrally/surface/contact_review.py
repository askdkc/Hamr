"""Numerical control gate distinguishing reciprocal contact from coincident movement."""

from __future__ import annotations

import json
import sys

import numpy as np

from astrally.movie.project import read_json

from . import groom_ir


def compare(two_way, hair_only, off):
    from . import hair_cloth

    roots = (two_way, hair_only, off)
    receipts = tuple(hair_cloth.verify(x) for x in roots)
    if tuple(r["mode"] for r in receipts) != ("two-way", "hair-only", "off"):
        raise ValueError("provide two-way, hair-only and off runs in that order")

    def settings(r):
        return {k: v for k, v in r["solver_options"].items() if k != "mode"}

    anchor = receipts[0]
    for r in receipts[1:]:
        if (
            r["source_sha256"] != anchor["source_sha256"]
            or r["cloth_sha256"] != anchor["cloth_sha256"]
            or r["solver_device"] != anchor["solver_device"]
            or settings(r) != settings(anchor)
            or len(r["frames"]) != len(anchor["frames"])
        ):
            raise ValueError("controls need identical rest geometry, timing and device")

    def read_cloth(root, n):
        return np.asarray(read_json(root / f"cloth-{n:03}.json")["vertices_m"])

    def read_hair(root, n):
        return groom_ir.read_packet(root / f"hair-{n:03}.astrgroom").sim_guides[..., :3]

    def dist(a, b):
        return float(np.linalg.norm(a - b, axis=-1).max())

    peaks = {
        "cloth_two_way_vs_off_m": 0.0,
        "cloth_hair_only_vs_off_m": 0.0,
        "hair_two_way_vs_off_m": 0.0,
        "hair_two_way_vs_hair_only_m": 0.0,
    }
    for n in range(len(anchor["frames"])):
        a, b, c = [read_cloth(x, n) for x in roots]
        h1, h2, h3 = [read_hair(x, n) for x in roots]
        for key, val in zip(
            peaks, [dist(a, c), dist(b, c), dist(h1, h3), dist(h1, h2)], strict=True
        ):
            peaks[key] = max(peaks[key], val)
    contacts = [sum(f["contacts"] for f in r["frames"]) for r in receipts]
    tol = 1e-5
    result = {
        "proof_scope": "visible-control intent, not character-wide collision clearance",
        "mode_contacts": dict(zip(("two-way", "hair-only", "off"), contacts, strict=True)),
        "solver_device": anchor["solver_device"],
        "frame_count": len(anchor["frames"]),
        "source_sha256": anchor["source_sha256"],
        "cloth_sha256": anchor["cloth_sha256"],
        "tolerance_m": tol,
        **peaks,
        "reciprocal_contact_observed": bool(
            contacts[0] > 0
            and contacts[1] > 0
            and contacts[2] == 0
            and peaks["cloth_two_way_vs_off_m"] > tol
            and peaks["cloth_hair_only_vs_off_m"] <= tol
            and peaks["hair_two_way_vs_off_m"] > tol
            and peaks["hair_two_way_vs_hair_only_m"] > tol
        ),
    }
    return result


def main(args):
    try:
        result = compare(args.two_way, args.hair_only, args.off)
        print(json.dumps(result, indent=2))
        return 0 if result["reciprocal_contact_observed"] else 3
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        print(f"astrally surface compare-contact: {exc}", file=sys.stderr)
        return 2


def register(ops):
    from pathlib import Path

    p = ops.add_parser("compare-contact", help="Verify two-way, one-way and zero-contact controls")
    p.add_argument("two_way", type=Path)
    p.add_argument("hair_only", type=Path)
    p.add_argument("off", type=Path)
    p.set_defaults(func=main)
