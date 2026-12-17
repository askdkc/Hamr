"""Astrally direct production subcommands. Defer engine imports until invoked."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


def _shutter(parser: argparse.ArgumentParser, default: int) -> None:
    parser.add_argument(
        "--shutter",
        type=float,
        default=default,
        help=f"Exposure in degrees (0–360, default {default})",
    )
    parser.add_argument(
        "--shutter-backend",
        choices=("auto", "metal", "mlx", "cpu"),
        default="auto",
        help="Use Metal on macOS when available, or require a specific backend",
    )


def _sequence(parser: argparse.ArgumentParser, frames: str) -> None:
    parser.set_defaults(func=main)
    parser.add_argument("frames", type=Path, help=frames)
    parser.add_argument("out", type=Path, help="New take directory")
    clock = parser.add_mutually_exclusive_group(required=True)
    clock.add_argument("--fps", type=int, help="Timeline rate for a standalone sequence")
    clock.add_argument("--edit", type=Path, help="Japanimation cut.json with pinned camera and fps")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Camera and pin root")
    parser.add_argument("--cut", type=int, action="append", default=[], help="Absolute shot start")


def register(sub: argparse._SubParsersAction[Any]) -> None:
    group = sub.add_parser("direct", help="Render authored shots or compare Metal and Cycles takes")
    ops = group.add_subparsers(dest="operation", required=True)
    events = ops.add_parser("review-events", help="Locate source changes and review edit windows")
    events.set_defaults(func=main)
    events.add_argument("plan", type=Path)
    events.add_argument("out", type=Path, help="New evidence directory")
    events.add_argument("--frames", type=Path, help="Edited frame-NNNNNN.png sequence")
    events.add_argument("--sources", type=Path, help="Source PNG directories by source ID")
    events.add_argument("--stills", type=Path, help="Reference sheets named frame-NNNNNN.jpg")
    events.add_argument("--compare", type=Path, help="Second PNG sequence at compare_fps")
    cut = ops.add_parser(
        "cut-report",
        help="Check a cut for line stability, contact, colour, layout and background motion",
    )
    cut.set_defaults(func=main)
    cut.add_argument("take", type=Path, nargs="?", help="Take directory (optional with --checks)")
    cut.add_argument(
        "--checks",
        type=Path,
        help="Cut clock, blocking, occlusion, pan, artwork, alignment or asset checks (JSON)",
    )
    cut.add_argument(
        "--require-alignment-pass",
        action="store_true",
        help="Return unsuccessful status if strict alignment does not pass; keep its evidence",
    )
    cut.add_argument("--out", type=Path, help="New evidence directory for --checks")
    cut.add_argument("--reference", type=Path, help="Matching reference take for RGB error")
    cut.add_argument("--clip", type=Path)
    cut.add_argument("--baseline", type=Path)
    cut.add_argument("--roi", type=int, nargs=4)
    tween = ops.add_parser("inbetween", help="Fill Japanimation keyframe gaps with RIFE")
    _sequence(tween, "Directory of sparse frame-NNNNNN.png artwork on the input timeline")
    tween.add_argument(
        "--character",
        metavar="ID",
        help="Require this character's approved ideal cels in KEYS/character.json",
    )
    tween.add_argument(
        "--on",
        type=int,
        choices=(1, 2, 3),
        default=1,
        help="Expose each drawing for N output frames, restarting at every key",
    )
    tween.add_argument(
        "--timing",
        type=Path,
        help="JSON mapping input keys to successive exposure lengths (1–3 output frames)",
    )
    tween.add_argument("--reuse", type=Path, help="Reuse matching verified pairs from a prior take")
    tween.add_argument(
        "--batch",
        action="store_true",
        help="Group equal RIFE intervals (requires rife-metal --batch)",
    )
    rate = tween.add_mutually_exclusive_group()
    rate.add_argument("--factor", type=int, default=1, help="Integer fps multiplier (default 1)")
    rate.add_argument("--output-fps", type=int, help="Sample at this rate, e.g. 24 to 60 fps")
    tween.add_argument(
        "--hold",
        type=int,
        action="append",
        default=[],
        help="Hold this input key until the next key (repeatable)",
    )
    tween.add_argument("--backend", choices=("metal", "mlx"), default="metal")
    tween.add_argument("--tier", choices=("hq", "balanced", "fast"), default="hq")
    tween.add_argument("--model", type=Path, help="Override the installed .rmw model")
    tween.add_argument("--rife-metal", type=Path, help="Override the rife-metal executable")
    parts = ops.add_parser(
        "parts", help="Separate a pinned drawing into editable parts and rig bindings"
    )
    parts.set_defaults(func=main)
    parts.add_argument("recipe", type=Path)
    parts.add_argument("out", type=Path)
    world = ops.add_parser("world", help="Simulate a JAPANIMATION shot before drawing")
    world.set_defaults(func=main)
    world.add_argument("recipe", type=Path, help="World, staging and camera tracks in world.json")
    world.add_argument("out", type=Path, help="New world take directory")
    world.add_argument("--edit", type=Path, help="Pinned single-shot cut.json")
    world.add_argument("--project", type=Path, default=Path.cwd())
    world.add_argument("--reuse", type=Path, help="Reuse matching hair and cloth from a world take")
    world.add_argument("--guides", action="store_true", help="Write transparent drawing guides")
    world.add_argument(
        "--device", choices=("cpu", "native", "metal"), default="cpu", help="Contact solver"
    )
    v3 = ops.add_parser("continuous", help="Bidirectional strokes on evaluated Blender geometry")
    v3.set_defaults(func=main)
    v3.add_argument("recipe", type=Path)
    v3.add_argument("out", type=Path)
    v3.add_argument("--geometry", type=Path, required=True)
    v3.add_argument("--world", type=Path, required=True)
    v3.add_argument("--native", type=int, choices=(60, 120), default=60)
    v3.add_argument("--device", choices=("cpu", "metal"), default="cpu")
    v3.add_argument(
        "--frames-only",
        action="store_true",
        help="Write PNGs and reports without geometry or appearance archives",
    )
    v3.add_argument(
        "--fast-export",
        action="store_true",
        help="Native registration and lossless ISA-L NPZ encoding",
    )
    v3.add_argument(
        "--coherent", action="store_true", help="Experimental interval strokes and registered paint"
    )
    v3.add_argument(
        "--trusted-flow-library",
        type=Path,
        help="Load a trusted local Metal field bridge (native code)",
    )
    v3.add_argument("--flow-model", type=Path, help="Local RIFE v4.25 RMW checkpoint")
    v3.add_argument(
        "--paint-profile", type=Path, help="Pinned material palette and optional elbow contour"
    )
    v3.add_argument("--events", type=Path)
    v3.add_argument("--corrections", type=Path, help="Per-stroke control edits at motion ticks")
    sakuga = ops.add_parser("sakuga", help="Draw pinned character meshes from a native world")
    sakuga.set_defaults(func=main)
    sakuga.add_argument("recipe", type=Path)
    sakuga.add_argument("out", type=Path)
    sakuga.add_argument("--world", type=Path, required=True, help="Native 120 Hz stage")
    sakuga.add_argument("--native", type=int, choices=(60, 120), default=60)
    sakuga.add_argument("--temporal", choices=("cpu", "metal"))
    motion = ops.add_parser("motion", help="Sample a layered Japanimation rig at delivery fps")
    motion.set_defaults(func=main)
    motion.add_argument(
        "--dialogue", type=Path, help="Frame-aligned vowel intervals and approved mouth cels"
    )
    motion.add_argument("recipe", type=Path, help="Character motion.json")
    motion.add_argument("out", type=Path, help="New RGBA review take directory")
    for command in (world, motion):
        command.add_argument(
            "--native",
            dest="output_fps",
            nargs="?",
            type=int,
            const=60,
            choices=(24, 30, 60, 120),
            help="Sample on a 120 Hz clock (default 60 fps)",
        )
    motion.add_argument(
        "--world", type=Path, help="Bind independent roots to projected world joints"
    )
    motion.add_argument(
        "--temporal", action="store_true", help="Write part IDs, motion, depth and ink masks"
    )
    motion.add_argument("--edit", type=Path, help="Pinned single-shot Japanimation cut.json")
    motion.add_argument("--project", type=Path, default=Path.cwd(), help="Camera and pin root")
    motion.add_argument(
        "--guides-only", action="store_true", help="Preflight hair geometry without painting frames"
    )
    temporal = ops.add_parser(
        "temporal-quality", help="Check part motion, ink and visible reprojection residuals"
    )
    temporal.set_defaults(func=main)
    temporal.add_argument("take", type=Path)
    quality = ops.add_parser(
        "hair-quality", help="Measure motion-compensated hair detail across one shot"
    )
    quality.set_defaults(func=main)
    quality.add_argument("clip", type=Path)
    quality.add_argument("--roi", nargs=4, type=int, metavar=("X", "Y", "W", "H"), required=True)
    quality.add_argument("--baseline", type=Path, help="Same shot and clock before the change")
    quality.add_argument("--fps", type=int, required=True)
    quality.add_argument("--frames", type=int, required=True)
    atlas = ops.add_parser("atlas", help="Reconstruct static backgrounds from Cycles views")
    atlas.set_defaults(func=main)
    atlas.add_argument("layout", type=Path, help="Calibrated plate folder containing layout.json")
    atlas.add_argument("out", type=Path, help="New point cloud and view review directory")
    atlas.add_argument("--views", type=int, default=4, help="Maximum source views (1–128)")
    atlas.add_argument(
        "--holdout",
        type=int,
        action="append",
        default=[],
        help="Reserve an absolute frame for validation only (repeatable)",
    )
    hybrid = ops.add_parser("hybrid", help="Composite registered RGBA takes with Cycles plates")
    hybrid.set_defaults(func=main)
    hybrid.add_argument("recipe", type=Path, help="Japanimation hybrid.json")
    hybrid.add_argument("out", type=Path, nargs="?", help="New review take directory")
    hybrid.add_argument(
        "--lock-inputs", action="store_true", help="Record reviewed inputs without compositing"
    )
    hybrid.add_argument("--edit", type=Path, help="Pinned Japanimation cut.json")
    hybrid.add_argument("--project", type=Path, default=Path.cwd(), help="Camera and pin root")
    hybrid.add_argument("--reuse", type=Path, help="Recheck and reuse unchanged frames from a take")
    smooth = ops.add_parser("smooth", help="Expose Japanimation frames and verify a new MOV take")
    _sequence(smooth, "Finished frame-NNNNNN.png composites")
    smooth.add_argument("--protect", type=Path, help="Grayscale masks, white protects ink")
    smooth.add_argument("--audio", type=Path, help="Exact-duration 16-bit PCM WAV for this range")
    _shutter(smooth, 90)
    vfx = ops.add_parser("check-vfx", help="Compare native 60/120 fps takes")
    vfx.set_defaults(func=main)
    vfx.add_argument("take60", type=Path)
    vfx.add_argument("take120", type=Path)
    vfx.add_argument("--png", action="store_true", help="Use plain frame-NNNNNN.png directories")
    vfx.add_argument("--max-pulse", type=float, help="Maximum local luma pulse in 8-bit codes")
    motion = ops.add_parser(
        "reference-motion", help="Stage unarmed humanoid reference motion for C++ and Metal"
    )
    motion.set_defaults(func=main)
    motion.add_argument("project", type=Path, help="New ozz project directory")
    motion.add_argument(
        "--profile",
        choices=("weight-shift", "lower-and-rise", "low-settle", "ground-transition"),
        required=True,
    )
    motion.add_argument("--fps", type=int, choices=(24, 30, 60, 120), default=60)
    motion.add_argument(
        "--mesh", type=Path, help="Target bind mesh; omit all target inputs for mannequin"
    )
    motion.add_argument("--rig", type=Path, help="Unanimated ozz target bind rig and skin weights")
    motion.add_argument("--joint-map", type=Path, help="Target semantic joint-name to index JSON")
    sandbox = ops.add_parser("sandbox", help="Author a local C++ / Metal scene or effect")
    actions = sandbox.add_subparsers(dest="action", required=True)
    for name in ("init", "run"):
        action = actions.add_parser(name)
        action.set_defaults(func=main)
        action.add_argument("project", type=Path)
        if name == "init":
            action.add_argument("--mesh", type=Path, help="ozz bind mesh in world-mesh/1 format")
            action.add_argument("--rig", type=Path, help="ozz joint tracks and vertex weights")
            action.add_argument(
                "--template",
                choices=("default", "ocean", "vfx", "ozz", "night-shift", "cpp-3d-styles"),
                default="default",
            )
        if name == "run":
            action.add_argument("out", type=Path)
            _shutter(action, 0)
            action.add_argument("--shot", help="Named shot from edit.json")
            action.add_argument("--frame", type=int, help="Zero-based frame in the shot or edit")
            action.add_argument("--plates", type=Path, help="Directory of frame-NNNNNN.png inputs")
            action.add_argument(
                "--trust-source",
                required=True,
                action="store_true",
                help="Execute reviewed native code with your user permissions",
            )
    preview = ops.add_parser("preview", help="Export an offline Three.js .astrmesh preview")
    preview.set_defaults(func=main)
    preview.add_argument("recipe", type=Path)
    preview.add_argument("out", type=Path, help="New standalone .html file")
    preview.add_argument(
        "--three",
        type=Path,
        default=Path("build/preview/node_modules/three"),
        help="Local three@0.187.0 package directory",
    )
    produce = ops.add_parser("render", help="Render an authored shot as PNG frames and H.264")
    produce.set_defaults(func=main)
    produce.add_argument("recipe", type=Path)
    produce.add_argument("out", type=Path)
    produce.add_argument(
        "--backend", choices=("metal", "blender"), help="Pin the recipe backend (default blender)"
    )
    audit = ops.add_parser(
        "check-render", help="Recheck inputs, device evidence, frames and decoded movie"
    )
    audit.set_defaults(func=main)
    audit.add_argument("run", type=Path)
    schema = ops.add_parser("render-schema", help="Show the authored shot contract")
    schema.set_defaults(func=main)
    pair = ops.add_parser(
        "compare-renders", help="Compare two independent shots against one art brief"
    )
    pair.set_defaults(func=main)
    pair.add_argument("metal", type=Path)
    pair.add_argument("blender", type=Path)
    pair.add_argument("out", type=Path)
    pair.add_argument("--assessment", type=Path)
    actor = ops.add_parser(
        "character", help="Compare evaluated character geometry on native Metal and Cycles Metal"
    )
    actor.set_defaults(func=main)
    actor.add_argument("stage", choices=["export", "metal", "cycles", "verify"])
    actor.add_argument("run", type=Path)
    actor.add_argument("--scene", type=Path)
    actor.add_argument("--recipe", type=Path)
    for name in ("init", "schema", "probe", "mock", "decide", "finish", "verify"):
        op = ops.add_parser(name)
        op.set_defaults(func=main)
        if name == "init":
            action.add_argument("--mesh", type=Path, help="ozz bind mesh in world-mesh/1 format")
            action.add_argument("--rig", type=Path, help="ozz joint tracks and vertex weights")
            op.add_argument("out", type=Path)
        if name == "mock":
            op.add_argument("scene", type=Path)
            op.add_argument("out", type=Path)
            op.add_argument(
                "--only",
                choices=["metal", "cycles"],
                help="Isolated diagnostic. Ineligible for selection.",
            )
        if name in {"decide", "finish", "verify"}:
            op.add_argument("run", type=Path)
        if name == "decide":
            op.add_argument("assessment", type=Path)
        if name == "finish":
            _shutter(op, 0)


def main(args: argparse.Namespace) -> int:
    from . import workflow
    from .backends import native, save
    from .scene import Scene, example

    try:
        op = args.operation
        result: dict[str, Any]
        if op == "inbetween":
            from . import rife

            result = rife.command(args)
        elif op == "parts":
            from . import parts

            result = parts.command(args)
        elif op == "world":
            from . import world

            result = world.command(args)
        elif op == "continuous":
            from . import continuous

            result = continuous.command(args)
        elif op == "sakuga":
            from . import sakuga

            result = sakuga.command(args)
        elif op == "motion":
            from . import motion

            result = motion.command(args)
        elif op == "review-events":
            from . import event_review

            result = event_review.command(args)
            print(json.dumps(result, indent=2))
            comparison = result["clock_comparison"]
            return 1 if comparison and comparison["mismatched"] else 0
        elif op == "cut-report":
            from . import cut_report

            result = cut_report.command(args)
            if args.require_alignment_pass and result["alignment"]["status"] != "pass":
                print(json.dumps(result, indent=2, ensure_ascii=False))
                return 1
        elif op == "temporal-quality":
            from .temporal_quality import measure

            result = measure(args.take)
        elif op == "hair-quality":
            from . import hair_quality

            result = hair_quality.command(args)
        elif op == "atlas":
            from . import atlas

            result = atlas.command(args)
        elif op == "hybrid":
            from . import hybrid

            result = hybrid.command(args)
        elif op == "smooth":
            from . import smooth

            result = smooth.command(args)
        elif op == "preview":
            from . import preview

            result = preview.export(args.recipe.resolve(strict=True), args.out, args.three)
        elif op == "check-vfx":
            from . import vfx

            result = vfx.check(args.take60, args.take120, args.max_pulse, png=args.png)
            print(json.dumps(result, indent=2))
            return 0 if result["within_limits"] else 1
        elif op == "reference-motion":
            from . import reference_motion

            result = reference_motion.command(args)
        elif op == "sandbox":
            from . import sandbox

            result = sandbox.command(args)
        elif op in {"render", "render-schema", "check-render", "compare-renders"}:
            from . import shot

            result = shot.command(args)
        elif op == "character":
            from .character import run

            result = run(args)
        elif op == "init":
            args.out.mkdir(parents=True, exist_ok=False)
            save(args.out / "scene.json", example().model_dump())
            result = {"scene": str(args.out / "scene.json")}
        elif op == "schema":
            result = {
                "scene": Scene.model_json_schema(),
                "review": workflow.Review.model_json_schema(),
            }
        elif op == "probe":
            result = native()
        elif op == "mock":
            result = workflow.mock(args.scene.resolve(), args.out.resolve(), args.only)
        elif op == "decide":
            result = workflow.decide(args.run.resolve(), args.assessment.resolve())
        elif op == "finish":
            result = workflow.finish(args.run.resolve(), args.shutter, args.shutter_backend)
        else:
            result = workflow.verify(args.run.resolve())
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"astrally direct: {exc}", file=sys.stderr)
        return 1
