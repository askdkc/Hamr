"""List or derive a pinned editable JAPANIMATION head."""

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import sha256

HERE = Path(__file__).parent
DATA = HERE / "data"
FAMILY = "StudioHead/1"
IDS = tuple(f"J{i:02d}" for i in range(1, 11))
IDENTITY = (
    "Cheek",
    "Jaw",
    "Chin",
    "Length",
    "Nose",
    "Spacing",
    "Aperture",
    "Tilt",
    "LidArc",
    "Iris",
    "BrowArc",
    "MouthWidth",
)


def register(commands):
    p = commands.add_parser("faces", help="Inspect and derive JAPANIMATION face templates")
    sub = p.add_subparsers(dest="face_command", required=True)
    for op in ("list", "derive", "verify"):
        c = sub.add_parser(op)
        c.set_defaults(func=main)
        if op == "list":
            c.add_argument("--approved", action="store_true", help="Only show accepted revisions")
        if op == "derive":
            c.add_argument("template", choices=IDS)
            c.add_argument("--candidate", action="store_true", help="Allow unapproved design study")
            c.add_argument(
                "--above-shoulders",
                action="store_true",
                help="Fit a short cut to the Studio shoulder proxy",
            )
            c.add_argument(
                "--dialogue",
                action="store_true",
                help="Project animated lip loops onto the camera-facing cheek",
            )
            c.add_argument("--hair", choices=("A", "B", "none"), default="A")
            c.add_argument("--identity", metavar="NAME=VALUE", action="append", default=[])
            c.add_argument("--out", required=True, type=Path)


def read_asset(key, verify=True):
    if key not in IDS:
        raise ValueError("Unknown head template")
    asset = json.loads((DATA / (key + ".json")).read_text(encoding="utf-8"))
    if (
        asset["version"] != "astrally.face/1"
        or asset["family"] != FAMILY
        or asset["id"] != key
        or asset["status"] not in ("candidate", "approved")
        or not asset["revision"]
        or set(asset["hair"]["looks"]) != {"A", "B"}
    ):
        raise ValueError(f"Invalid identity or incompatible rig for {key}")
    if asset["status"] == "approved" and not asset.get("approved_by"):
        raise ValueError("Missing acceptance record")
    path = DATA / (key + ".blend")
    if not path.is_file() or path.is_symlink() or (verify and sha256(path) != asset["sha256"]):
        raise ValueError(f"Missing or changed Blender file for {key}")
    if verify:
        base = DATA / "Studio.blend"
        hair = HERE.parents[1] / "hair/data/Hair-Fur/CC0/Mint-Hair.blend"
        if sha256(base) != asset["studio"] or sha256(hair) != asset["hair"]["sha256"]:
            raise ValueError(f"Source change detected for {key}")
    return asset, path


def sliders(pairs):
    result = {}
    for pair in pairs:
        key, _, raw = pair.partition("=")
        if key not in IDENTITY or "ID." + key in result:
            raise ValueError(f"Unknown or duplicate identity control {key}")
        value = float(raw)
        if not math.isfinite(value) or abs(value) > 1:
            raise ValueError(f"{key} must be in [-1,1]")
        result["ID." + key] = value
    return result


def derive(args):
    spec, src = read_asset(args.template)
    if spec["status"] != "approved" and not args.candidate:
        raise ValueError("Art review pending. Use --candidate for a design study.")
    params = sliders(args.identity)
    out = args.out.absolute()
    if out.suffix != ".blend" or out.exists() or out.resolve().is_relative_to(DATA.resolve()):
        raise ValueError("Choose a fresh .blend outside the library")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as sandbox:
        dest = Path(sandbox) / "derived.blend"
        job = json.dumps(
            dict(
                id=spec["id"],
                family=FAMILY,
                sha256=spec["sha256"],
                hair=args.hair,
                dialogue=getattr(args, "dialogue", False),
                short=getattr(args, "above_shoulders", False),
                identity=params,
            )
        )
        run = subprocess.run(
            [
                resolve_blender(),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "-t",
                "4",
                "--python-exit-code",
                "1",
                *blender_worker(HERE / "derive.py", str(src), str(dest), job, device="cpu"),
            ],
            cwd=sandbox,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if run.returncode or not dest.is_file() or sha256(src) != spec["sha256"]:
            raise ValueError("Head derivation failed " + (run.stdout + run.stderr)[-1000:])
        os.link(dest, out)
    return dict(
        template=spec["id"],
        source=spec["sha256"],
        path=str(out),
        sha256=sha256(out),
        status="candidate",
        hair=args.hair,
        identity=params,
    )


def execute(args):
    if args.face_command == "derive":
        return derive(args)
    rows = []
    for key in IDS:
        spec, _ = read_asset(key, verify=args.face_command == "verify")
        if getattr(args, "approved", False) and spec["status"] != "approved":
            continue
        rows.append(
            dict(
                id=key,
                name=spec["design"]["name"],
                status=spec["status"],
                revision=spec["revision"],
                hair={k: v["source"] for k, v in spec["hair"]["looks"].items()},
                sha256=spec["sha256"],
            )
        )
    return dict(
        family=FAMILY,
        identity=IDENTITY,
        templates=rows,
        verified_hashes=args.face_command == "verify",
    )


def main(args: argparse.Namespace) -> int:
    try:
        print(json.dumps(execute(args), ensure_ascii=False, indent=None if args.json else 2))
        return 0
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)}) if args.json else str(exc), file=sys.stderr)
        return 2
