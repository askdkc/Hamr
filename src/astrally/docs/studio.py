"""Check the evidence for matched wire, clay and beauty review images."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

from PIL import Image

from astrally.docs.production import production_root
from astrally.docs.character_gate import assess

PASSES = ("wire", "clay", "beauty")
CLOCK = ("camera", "frame", "fps", "seed", "exposure_ev", "input_sha256")
SHA256 = re.compile(r"[0-9a-f]{64}")


def _capture_key(entry):
    if not isinstance(entry, dict) or not all(k in entry for k in CLOCK):
        raise ValueError("Each pass needs a complete capture key")
    camera, frame, fps, seed, ev, digest = (entry[k] for k in CLOCK)
    if not isinstance(camera, str) or not camera.strip():
        raise ValueError("Camera ID must be nonempty")
    if type(frame) is not int or frame < 0 or type(seed) is not int:
        raise ValueError("Frame must be nonnegative and seed must be an integer")
    if not isinstance(fps, str) or not re.fullmatch(r"[1-9][0-9]*(/[1-9][0-9]*)?", fps):
        raise ValueError("FPS must be an exact positive integer or fraction string")
    if type(ev) not in (int, float) or not math.isfinite(ev):
        raise ValueError("Exposure must be finite")
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        raise ValueError("Invalid input SHA-256")
    return camera, frame, Fraction(fps), seed, ev, digest


def _image(root, entry):
    name = entry.get("path")
    digest = entry.get("sha256")
    if not isinstance(name, str) or not name or not isinstance(digest, str) or not SHA256.fullmatch(digest):
        raise ValueError("Each pass needs a relative PNG path and SHA-256")
    rel = Path(name)
    if rel.is_absolute() or ".." in rel.parts or rel.suffix.lower() != ".png":
        raise ValueError(f"Invalid proof path: {name}")
    p = root / rel
    if p.resolve() != p or not p.is_file():
        raise ValueError(f"Missing or linked proof file: {name}")
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Proof digest mismatch: {name}")
    with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
        im.load()
        return p, im.size


def _producer_index(captures):
    if not isinstance(captures,dict) or captures.get("version")!="astrally.blender-captures/1":
        raise ValueError("Unsupported renderer capture ledger")
    rows=captures.get("captures")
    if not isinstance(rows,list) or not rows:
        raise ValueError("Missing renderer captures")
    by_digest={}
    for row in rows:
        key=_capture_key(row)
        digest=row.get("sha256")
        phase=row.get("pass")
        camera_state=row.get("camera_state_sha256")
        if (not isinstance(digest,str) or not SHA256.fullmatch(digest) or digest in by_digest
                or phase not in PASSES or not isinstance(camera_state,str)
                or not SHA256.fullmatch(camera_state)):
            raise ValueError("Invalid or ambiguous renderer capture record")
        by_digest[digest]=(key,phase,camera_state)
    return by_digest


def _verify_capture_group(items, keys, produced):
    states=set()
    for role,key in zip(PASSES,keys,strict=True):
        found=produced.get(items[role]["sha256"])
        if found is None or found[:2]!=(key,role):
            raise ValueError(f"{role}: renderer capture doesn't match declared frame, input or pass")
        states.add(found[2])
    if len(states)!=1:
        raise ValueError("Renderer capture camera matrices or optics differ")


def audit(root, manifest, captures=None):
    """Verify declared capture identity and image evidence, not picture quality."""
    if not isinstance(manifest, dict) or manifest.get("version") != "astrally.studio-proof/1":
        raise ValueError("Unsupported studio proof version")
    shots = manifest.get("shots")
    if not isinstance(shots, dict) or not shots:
        raise ValueError("At least one named moment is required")
    root = root.resolve()
    produced = None if captures is None else _producer_index(captures)
    verified = 0
    used = set()
    for name, items in shots.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(items, dict) or set(items) != set(PASSES):
            raise ValueError(f"{name}: provide wire, clay and beauty")
        keys = [_capture_key(items[p]) for p in PASSES]
        if len(set(keys)) != 1:
            raise ValueError(f"{name}: camera, frame, FPS, seed, exposure or input mismatch")
        evidence = [_image(root, items[p]) for p in PASSES]
        paths, sizes = zip(*evidence, strict=True)
        if len(set(paths)) != len(PASSES) or used.intersection(paths):
            raise ValueError(f"{name}: a proof file was reused")
        if len(set(sizes)) != 1:
            raise ValueError(f"{name}: image sizes differ")
        if produced is not None:
            _verify_capture_group(items, keys, produced)
        used.update(paths)
        verified += len(PASSES)
    report = {"matched_shots": len(shots), "verified_images": verified, "visual_approval": "pending"}
    if produced is not None:
        report["renderer_capture_matches"] = verified
    return report


def show(args):
    try:
        trace = getattr(args, "motion_trace", None)
        if trace is not None:
            from astrally.production.art_direction_motion import observe
            try:
                rows = json.loads(trace.read_text(encoding="utf-8"))
                if not isinstance(rows,list) or not rows:
                    raise ValueError("Expected a nonempty list of observations")
                print(json.dumps(observe(rows)))
            except (KeyError,TypeError,ZeroDivisionError) as exc:
                raise ValueError(f"Invalid motion observations: {exc}") from exc
            return 0
        captures = getattr(args, "captures", None)
        if captures is not None and args.check is None:
            raise ValueError("--captures requires --check")
        if getattr(args, "character_gate", None) is not None:
            p = args.character_gate
            report = assess(p.parent, json.loads(p.read_text(encoding="utf-8")))
            print(json.dumps(report))
            return 0 if report["ready_for_director"] else 2
        if args.check is None:
            print((production_root() / "docs/CG-Studio-Production.md").read_text(encoding="utf-8"), end="")
        else:
            p = args.check
            records = json.loads(captures.read_text(encoding="utf-8")) if captures is not None else None
            print(json.dumps(audit(p.parent, json.loads(p.read_text(encoding="utf-8")), records)))
        return 0
    except (OSError, ValueError, OverflowError, Image.DecompressionBombError) as exc:
        print(f"astrally docs studio: {exc}", file=sys.stderr)
        return 2


def register(commands):
    parser = commands.add_parser("studio", help="Open the CG studio production guide or verify a matched proof")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", type=Path, metavar="PROOF_JSON",
                      help="Verify matched wire, clay and beauty PNGs")
    mode.add_argument("--character-gate", type=Path, metavar="REVIEW_JSON",
                      help="Block a character candidate with incomplete or regressed visual review")
    mode.add_argument("--motion-trace", type=Path, metavar="OBSERVATIONS_JSON",
                      help="Measure a visible secondary motion in head-relative screen coordinates")
    parser.add_argument("--captures", type=Path, metavar="LEDGER_JSON", help="Check against Blender-emitted captures")
    parser.set_defaults(func=show)
