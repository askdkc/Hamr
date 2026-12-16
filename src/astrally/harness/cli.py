"""Entry point for the editable-world creative toolset."""

import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from astrally.docs.production import agent_context
from astrally.docs.scene import scene_skills
from astrally.movie.project import read_json
from astrally.production.board import checked, require_character_art

from .comparison import compare
from .contracts import World
from .direction import cues, preview_cues
from .runner import ArtReview, Go, execute, plan, review, write
from .services import capabilities


def main(args):
    try:
        if getattr(args, "procedural", False):
            from astrally.procedural.cli import command

            data = command(args)
        elif args.op == "studio":
            from .studio import command

            data = command(args)
        elif args.op == "compare":
            data = compare(args.original, args.preview, args.out, args.step, args.offset)
        elif args.op == "services":
            data = capabilities()
        elif args.op == "cues":
            if args.preview:
                data = preview_cues(args.world, args.preview, args.notes, args.new_notes)
            elif args.notes or args.new_notes:
                raise ValueError("cut notes require --preview")
            else:
                data = cues(World.model_validate(read_json(args.world)))
        elif args.op == "schema":
            from astrally.procedural.schema import WorldV2

            data = {
                "world": World.model_json_schema(),
                "world_v2": WorldV2.model_json_schema(),
                "go": Go.model_json_schema(),
                "review": ArtReview.model_json_schema(),
            }
        elif args.op == "go":
            state = checked(args.lock.resolve(strict=True))
            require_character_art(state.board)
            pin = state.digest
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
        if args.op in ("plan", "run") and "intent" in data:
            data["scene_skills"] = scene_skills(data["intent"])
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
    from astrally.procedural.cli import register as register_procedural

    register_procedural(ops, main)
    check = ops.add_parser("compare", help="Check a step against the original video")
    check.set_defaults(func=main)
    check.add_argument("original", type=Path)
    check.add_argument("preview", type=Path)
    check.add_argument("out", type=Path)
    check.add_argument("--step", required=True)
    check.add_argument("--offset", type=Fraction, default=Fraction(0), help="Start in seconds")
    sheet = ops.add_parser(
        "cues", help="Read story beats, cut frames and sound cues before rendering"
    )
    sheet.add_argument("world", type=Path)
    sheet.add_argument("--preview", type=Path, help="Check a local cut against the edit clock")
    notes = sheet.add_mutually_exclusive_group()
    notes.add_argument("--new-notes", type=Path, help="Create an empty note file for this preview")
    notes.add_argument("--notes", type=Path, help="Map this preview's notes onto the shot list")
    sheet.set_defaults(func=main)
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
