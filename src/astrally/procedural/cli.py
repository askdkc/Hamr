"""Procedural operations on the world harness. No operation grants production approval."""

from __future__ import annotations

import resource
import sys
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter

from astrally.direct.timeline import PHYSICS_HZ, RATES
from astrally.harness.runner import locked


def register(ops, main):
    from .revise import register as register_revision

    register_revision(ops, main)
    recover = ops.add_parser("checkout", help="Recover an editable recipe and its pinned assets")
    recover.set_defaults(func=main, procedural=True)
    recover.add_argument("world", type=Path)
    recover.add_argument("--out", "-o", type=Path, required=True)
    recover.add_argument(
        "--revision", help="Full compiled SHA-256. Default is the current revision."
    )
    verify = ops.add_parser("check-take", help="Recheck a saved World v2 still set or movie")
    verify.set_defaults(func=main, procedural=True)
    verify.add_argument("world", type=Path)
    verify.add_argument("take", type=Path)
    verify.add_argument(
        "--track",
        action="append",
        metavar="ID[@VERTEX]",
        help="Project a picked instance or local mesh vertex through every frame. Repeatable.",
    )
    for op, help_text in (
        ("generate", "Plan or compile an editable World v2 recipe"),
        ("explore", "Package a walkable local Three.js viewer"),
        ("simulate", "Audit fixed-step contacts and constraints"),
        ("query", "Read evaluated instance state at an absolute time"),
        ("inspect", "Render technical views at selected times"),
        ("render", "Render a technical shot and verify decoded picture and sound"),
        ("repair", "Rebuild invalid floor and train constraints in a new revision"),
    ):
        p = ops.add_parser(op, help=help_text)
        p.set_defaults(func=main, procedural=True)
        p.add_argument(
            "world",
            type=Path,
            help="Recipe JSON" if op in ("generate", "repair") else "Compiled directory",
        )
        if op == "generate":
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--plan", action="store_true")
            group.add_argument("--out", "-o", type=Path)
            p.add_argument("--coarse", action="store_true")
        elif op == "simulate":
            p.add_argument("--hz", type=int, default=PHYSICS_HZ)
            p.add_argument(
                "--school-sweep",
                choices=["cpu", "metal"],
                help="Sample every fish centre on the physics clock",
            )
        elif op == "query":
            p.add_argument("--time", type=float, default=0)
            p.add_argument("--camera")
            p.add_argument("--id")
            p.add_argument("--limit", type=int, default=20)
            p.add_argument("--near", nargs=3, type=float)
            p.add_argument("--radius", type=float, default=10)
        else:
            p.add_argument("--out", "-o", type=Path, required=op == "repair")
        if op == "explore":
            p.add_argument("--backend", choices=["webgpu", "webgl"], default="webgpu")
            p.add_argument("--three", type=Path, default=Path("build/preview/node_modules/three"))
        if op in ("inspect", "render"):
            p.add_argument(
                "--backend", choices=["cycles-metal", "cycles-cpu"], default="cycles-metal"
            )
            p.add_argument(
                "--resume",
                action="store_true",
                help="Continue an interrupted take with the same settings",
            )
            p.add_argument("--width", type=int, default=640)
            p.add_argument("--height", type=int, default=360)
            p.add_argument("--samples", type=int, default=8)
            p.add_argument(
                "--denoise",
                choices=["auto", "cpu", "off"],
                default="auto",
                help="Use the backend default, force CPU denoising, or disable it",
            )
            p.add_argument("--shutter", type=float, default=0.5)
            p.add_argument("--subsamples", type=int, default=1)
            p.add_argument("--fps", type=int, choices=RATES, default=24)
            views = p.add_mutually_exclusive_group()
            views.add_argument("--camera")
            if op == "inspect":
                views.add_argument("--all-views", action="store_true")
                views.add_argument(
                    "--view", type=Path, help="JSON from the explorer's Copy view button"
                )
                p.add_argument("--times", nargs="+", type=float)
            else:
                p.add_argument("--frames", type=int)
                plates = p.add_mutually_exclusive_group()
                plates.add_argument(
                    "--hybrid",
                    action="store_true",
                    help="Export depth and hidden body projections for direct hybrid",
                )
                plates.add_argument(
                    "--plates",
                    action="store_true",
                    help="Export calibrated Cycles color and depth for direct atlas",
                )


def _captures(args, world, camera):
    from .audio import assemble
    from .observe import sample_count, simulate
    from .render import render

    out = args.out or args.world / args.op
    override = None
    if args.op == "inspect" and args.view:
        from astrally.harness.contracts import Camera
        from astrally.movie.project import read_json

        snapshot = read_json(args.view)
        override = Camera.model_validate(snapshot["camera"]).model_dump()
        times = args.times or [float(snapshot["seconds"])]
        jobs = [dict(name=f"view-{i:03d}", camera="__view", time=t) for i, t in enumerate(times)]
    elif args.op == "inspect":
        cameras = list(world["cameras"]) if args.all_views else [camera]
        times = args.times or [0, world["duration"] * 0.5, world["duration"]]
        jobs = [
            dict(name=f"{c}-{i:03d}", camera=c, time=t)
            for c in cameras
            for i, t in enumerate(times)
        ]
    else:
        count = (
            args.frames if args.frames is not None else sample_count(world["duration"], args.fps)
        )
        if (
            not 1 <= count <= sample_count(world["duration"], args.fps)
            or args.width % 2
            or args.height % 2
        ):
            raise ValueError("expected frames inside timeline and even movie dimensions")
        jobs = [dict(name=f"frame-{i:06d}", camera=camera, time=i / args.fps) for i in range(count)]
    if out.is_symlink() or (out.exists() and not args.resume):
        raise ValueError("choose a fresh output directory")
    result = render(
        args.world,
        out,
        jobs,
        backend=args.backend,
        width=args.width,
        height=args.height,
        samples=args.samples,
        shutter=args.shutter,
        subsamples=args.subsamples,
        fps=args.fps,
        hybrid=getattr(args, "hybrid", False),
        plates=getattr(args, "plates", False),
        override=override,
        resume=args.resume,
        denoise=args.denoise,
    )
    result.update(audit=simulate(world), visual_review="pending", release=False)
    if args.op == "render":
        result["decoded"] = assemble(
            world, camera, out, len(jobs), args.fps, args.width, args.height
        )
        result["movie"] = str(out / "film.mov")
    from .checkpoints import publish

    publish(out / "report.json", result)
    return result


def command(args):
    from .compiler import build, load, load_query
    from .observe import query, repair, simulate

    if args.op == "revise":
        from . import revise

        return revise.command(args)
    start = perf_counter()
    root = args.world
    if args.op == "checkout":
        from .revisions import checkout

        return checkout(root, args.out, args.revision)
    if args.op == "repair":
        return repair(root, args.out)
    if args.op == "generate" and args.plan:
        return build(root, detail=not args.coarse)
    if args.op == "check-take":
        from .verification import verify

        data = verify(root, args.take, args.track)
    elif args.op == "generate":
        args.out.mkdir(parents=True, exist_ok=True)
        with locked(args.out):
            data = build(root, args.out, detail=not args.coarse)
    else:
        if not (root / "manifest.json").is_file():
            raise ValueError("expected a compiled world directory")
        # An atomic manifest points to immutable cells. Read-only operations may
        # inspect that snapshot even during an offline render or on a read-only volume.
        with nullcontext() if args.op in ("simulate", "query") else locked(root):
            world = load_query(root) if args.op == "query" else load(root)
            camera = getattr(args, "camera", None) or (
                "main" if "main" in world["cameras"] else next(iter(world["cameras"]))
            )
            if args.op == "simulate":
                data = simulate(world, args.hz)
                if args.school_sweep:
                    from .sweep import sweep

                    data["schools"] = sweep(root, world, args.hz, args.school_sweep)
            elif args.op == "query":
                data = query(
                    root,
                    world,
                    args.time,
                    camera,
                    limit=args.limit,
                    object_id=args.id,
                    near=args.near,
                    radius=args.radius,
                )
            elif args.op == "explore":
                from .explore import export

                data = export(root, args.out or root, args.three, args.backend)
            else:
                data = _captures(args, world, camera)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return dict(
        **data,
        command_seconds=perf_counter() - start,
        host_peak_rss_bytes=peak if sys.platform == "darwin" else peak * 1024,
    )
