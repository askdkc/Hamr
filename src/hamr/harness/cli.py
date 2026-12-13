"""Entry point for the editable-world creative toolset."""

import json
import subprocess
import sys
from pathlib import Path

from hamr.docs.production import agent_context
from hamr.production.board import checked

from .contracts import World
from .runner import ArtReview, Go, execute, plan, review, write
from .services import capabilities


def main(args):
    try:
        if args.op == "studio":
            from .studio import command

            data = command(args)
        elif args.op == "services":
            data = capabilities()
        elif args.op == "schema":
            data = {
                "world": World.model_json_schema(),
                "go": Go.model_json_schema(),
                "review": ArtReview.model_json_schema(),
            }
        elif args.op == "go":
            pin = checked(args.lock.resolve(strict=True)).digest
            if args.user.casefold() == "astra":
                raise ValueError("only the user can give GO")
            data = Go(
                version="astrally.board-go/1",
                board_sha256=pin,
                user=args.user,
                decision="go",
                note=args.note,
            ).model_dump()
            write(args.out, data)
        elif args.op == "plan":
            *_, data = plan(args.world.resolve(strict=True), args.technical, args.go)
        else:
            data = execute(
                args.world.resolve(strict=True),
                args.cache,
                args.technical,
                args.go,
                verify=args.op != "run",
            )
            if args.op == "review":
                data = review(data, args.astra_review, args.user_review)
                write(args.out, data)
        if args.op in ("services", "plan", "run"):
            data = {**data, "agent_context": agent_context()}
        print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as e:
        print(f"astrally world: {e}", file=sys.stderr)
        return 2


def register(sub):
    p = sub.add_parser("world", help="Compose editable 3D worlds and verified shots from one brief")
    ops = p.add_subparsers(dest="op", required=True)
    studio = ops.add_parser("studio", help="Light table, musical direction and screening")
    stages = studio.add_subparsers(dest="stage", required=True)
    for step in ("new", "proof", "take", "verify", "pack", "schema"):
        cmd = stages.add_parser(step)
        cmd.set_defaults(func=main)
        if step == "schema":
            continue
        if step == "pack":
            cmd.add_argument("table", type=Path)
            cmd.add_argument("take", type=Path)
        if step == "proof":
            cmd.add_argument("world", type=Path)
            cmd.add_argument("directions", type=Path)
        if step == "take":
            cmd.add_argument("table", type=Path)
            selection = cmd.add_mutually_exclusive_group(required=True)
            selection.add_argument("--look", help="Name from this table")
            selection.add_argument("--choice", type=Path, help="Selection exported by this table")
        cmd.add_argument("out", type=Path)
    for name in ("schema", "services", "go", "plan", "run", "verify", "review"):
        s = ops.add_parser(name)
        s.set_defaults(func=main)
        if name == "go":
            s.add_argument("lock", type=Path)
            s.add_argument("out", type=Path)
            s.add_argument("--user", required=True, help="The real user issuing this GO")
            s.add_argument("--note", required=True)
        elif name not in ("schema", "services"):
            s.add_argument("world", type=Path)
            s.add_argument(
                "--technical",
                action="store_true",
                help="Technical preview only; not an art approval",
            )
            s.add_argument("--go", type=Path, help="User's GO bound to the locked board digest")
            if name != "plan":
                s.add_argument("cache", type=Path)
            if name == "review":
                s.add_argument("--astra-review", type=Path, required=True)
                s.add_argument("--user-review", type=Path, required=True)
                s.add_argument("--out", type=Path, required=True)
