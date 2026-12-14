"""Explicit source-body fitting path for catalog shoulder armor prototypes."""

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import read_json, sha256


def run(args):
    try:
        source = args.scene.resolve(strict=True)
        asset = read_json(args.asset)
        if asset["version"] != "astrally.master/1" or asset["source_sha256"] != sha256(source):
            raise ValueError("body must match the pinned Astrally master descriptor")
        body = asset["body"]
        if not isinstance(body, list) or not body or args.body not in body:
            raise ValueError("--body must select the torso mesh declared in the pinned body")
        frames = asset["poses"]
        if (
            not isinstance(frames, list)
            or not 1 <= len(frames) <= 30
            or any(type(f) is not int for f in frames)
            or len(set(frames)) != len(frames)
        ):
            raise ValueError("master needs 1–30 distinct declared integer pose frames")
        if not (math.isfinite(args.gap_mm) and 3 <= args.gap_mm <= 16):
            raise ValueError("shoulder clearance must be 3–16 mm")
        dest = args.output.absolute()
        if dest.exists() or dest.is_symlink():
            raise FileExistsError("choose a fresh directory")
        with TemporaryDirectory(dir=dest.parent, prefix=".shoulder-fit-") as tmp:
            root = Path(tmp)
            request = root / "request.json"
            request.write_text(
                json.dumps(
                    {
                        "scene": str(source),
                        "sha256": asset["source_sha256"],
                        "body_objects": body,
                        "body": args.body,
                        "rig": asset["rig"],
                        "arms": args.arms,
                        "frames": frames,
                        "gap_mm": args.gap_mm,
                        "render": args.render,
                    }
                )
            )
            logfile = root / "blender.log"
            cmd = [
                resolve_blender(args.blender),
                "-b",
                "--disable-autoexec",
                str(source),
                "-t",
                "4",
                "--python-exit-code",
                "1",
                *blender_worker(
                    Path(__file__).with_name("shoulder_fit_blender.py"),
                    str(request),
                    render=args.render,
                    device="metal",
                ),
            ]
            with logfile.open("w") as log:
                if subprocess.run(
                    cmd, stderr=subprocess.STDOUT, stdout=log, timeout=420
                ).returncode:
                    raise ValueError(logfile.read_text(errors="replace")[-3500:])
            request.unlink()
            proof = read_json(root / "evidence.json")
            if proof["reopened"] is not True or proof["scene_sha256"] != sha256(
                root / "shoulders.blend"
            ):
                raise ValueError("reopen proof missing")
            if args.render and (not proof["metal_devices"] or len(proof["renders"]) != 6):
                raise ValueError("Metal pair renders missing")
            dest.mkdir()
            try:
                for file in root.iterdir():
                    os.link(file, dest / file.name)
            except OSError:
                for file in root.iterdir():
                    (dest / file.name).unlink(missing_ok=True)
                dest.rmdir()
                raise
        print(json.dumps(proof, ensure_ascii=False, indent=2))
        return 0 if proof["sampled_pose_intersections_clear"] else 1
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as e:
        print(f"astrally surface shoulder-fit: {e}", file=sys.stderr)
        return 2


def register(ops):
    p = ops.add_parser(
        "shoulder-fit", help="Fit shoulder shells to a pinned rigged body, not a mannequin"
    )
    p.add_argument("scene", type=Path)
    p.add_argument("asset", type=Path)
    p.add_argument("-o", "--output", required=True, type=Path)
    p.add_argument("--body", required=True, help="Torso mesh name from the master descriptor")
    p.add_argument("--arms", required=True, nargs=2, metavar=("LEFT", "RIGHT"))
    p.add_argument("--gap-mm", type=float, default=8.0)
    p.add_argument("--blender")
    p.add_argument("--render", action="store_true", help="Require six Metal body/fitted views")
    p.set_defaults(func=run)
