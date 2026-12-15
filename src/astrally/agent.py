"""Pass Astrally's production instructions to a caller-selected agent over stdin."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

from astrally.docs import japanimation
from astrally.docs.production import agent_context, production_root
from astrally.docs.scene import scene_skills


def dispatch(args: argparse.Namespace) -> int:
    try:
        context = agent_context()
        if args.action == "context":
            print(json.dumps(context, ensure_ascii=False))
            return 0
        command = args.program
        if command[:1] == ["--"]:
            command = command[1:]
        if not command:
            raise ValueError("Supply an agent command after --")
        payload = {
            "agent_context": context,
            "task": args.task,
            "scene_skills": scene_skills({"task": args.task}, args.genre),
        }
        if args.japanimation_character:
            payload["character_prompt"] = japanimation.character_prompt(
                production_root() / japanimation.REFERENCES
            )
        # Only the user-supplied argv is executable. Task and skill text are UTF-8 data.
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode()
        return subprocess.run(command, input=data, check=False).returncode
    except (ValueError, OSError) as exc:
        print(f"astrally agent: {exc}", file=sys.stderr)
        return 2


def register(commands: argparse._SubParsersAction) -> None:
    agent = commands.add_parser("agent", help="Hand all production skills to an agent")
    actions = agent.add_subparsers(dest="action", required=True)
    context = actions.add_parser(
        "context", help="Print production instructions, SOUL, skills and prompts as JSON"
    )
    context.set_defaults(func=dispatch)
    run = actions.add_parser("run", help="Start an explicit agent with the complete brief on stdin")
    run.add_argument("--task", required=True, help="Production request for the agent")
    run.add_argument(
        "--japanimation-character",
        action="store_true",
        help="Include the full JAPANIMATION avatar production prompt for this character",
    )
    run.add_argument("--genre", action="append", help="Override scene selection, repeatable")
    run.add_argument("program", nargs=argparse.REMAINDER, help="-- PROGRAM [ARG ...]")
    run.set_defaults(func=dispatch)
