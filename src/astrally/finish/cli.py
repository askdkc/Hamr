"""Lazy optional-dependency boundary for production finishing."""

import json
import subprocess
import sys
import wave
from pathlib import Path


def register(sub):
    group = sub.add_parser("finish", help="Paint, composite, conform and master editable shots")
    ops = group.add_subparsers(dest="operation", required=True)
    for name, help_text in [
        ("revise", "Apply frame edits to a fresh JSON recipe"),
        ("paint", "Bind ink regions to a scene palette"),
        ("render", "Render an edit to EXR, OTIO, subtitles and PCM stems"),
        ("deliver", "Encode and decode-check a full-resolution render"),
        ("verify", "Decode an existing delivery against its master"),
        ("cinema", "Build and verify a local SMPTE DCP"),
    ]:
        parser = ops.add_parser(name, help=help_text)
        parser.set_defaults(func=main)
        parser.add_argument("source", type=Path)
        parser.add_argument(
            "out",
            type=Path,
            help="New JSON file"
            if name == "revise"
            else ("Existing delivery" if name == "verify" else "New take directory"),
        )
        if name == "revise":
            parser.add_argument("--changes", required=True, type=Path)
        if name in ("paint", "render"):
            parser.add_argument("--reuse", type=Path)
        if name == "render":
            parser.add_argument("--proxy", action="store_true")
            parser.add_argument(
                "--estimate", action="store_true", help="Report raw space budgets without rendering"
            )
            parser.add_argument(
                "--checkpoint",
                type=Path,
                help="Recover and retain verified shot EXRs across interruptions",
            )
            parser.add_argument("--device", choices=["cpu", "metal"], default="cpu")
        if name == "deliver":
            from .profiles import PROFILES

            parser.add_argument("--profile", action="append", choices=list(PROFILES), required=True)
            parser.add_argument("--videotoolbox", action="store_true")
        if name == "cinema":
            parser.add_argument("--name", required=True)
            parser.add_argument("--ratio", required=True, choices=["185", "239"])


def main(args):
    try:
        if args.operation == "revise":
            from .revise import run

            result = run(args.source, args.out, args.changes)
        elif args.operation == "paint":
            from .paint import run

            result = run(args.source, args.out, args.reuse)
        elif args.operation == "render":
            from .render import estimate, run

            if args.estimate:
                result = estimate(args.source, args.out, args.proxy, args.checkpoint)
            else:
                result = run(
                    args.source, args.out, args.reuse, args.proxy, args.device, args.checkpoint
                )
        elif args.operation == "verify":
            from .delivery import verify

            result = verify(args.source, args.out)
        elif args.operation == "deliver":
            from .delivery import run

            result = run(args.source, args.out, args.profile, args.videotoolbox)
        else:
            from .cinema import run

            result = run(args.source, args.out, args.name, args.ratio)
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        RuntimeError,
        ImportError,
        OSError,
        subprocess.SubprocessError,
        wave.Error,
        EOFError,
    ) as exc:
        message = f"Install astrally[finish]: {exc}" if isinstance(exc, ImportError) else str(exc)
        print(
            json.dumps(dict(success=False, error=message), ensure_ascii=False)
            if args.json
            else message,
            file=sys.stderr,
        )
        return 2
    if args.json or not args.quiet:
        print(json.dumps(result, ensure_ascii=False, indent=None if args.json else 2))
    return 1 if result.get("unexpected") else 0
