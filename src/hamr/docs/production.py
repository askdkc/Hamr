"""Read the packaged production guides, or their originals in an editable checkout."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def production_root() -> Path:
    module = Path(__file__).resolve()
    bundle = module.parent / "production"
    if bundle.is_dir():
        return bundle
    if module.parents[2].name == "src" and (module.parents[3] / "pyproject.toml").is_file():
        return module.parents[3]
    raise FileNotFoundError("Astrally production resources are missing from the installation")


def skill_paths(root: Path) -> dict[str, Path]:
    names = Path(__file__).with_name("skills.txt").read_text(encoding="utf-8").splitlines()
    skills = {name: root / ".agents" / "skills" / name / "SKILL.md" for name in names}
    for path in skills.values():
        if not path.is_file() or path.resolve() != path:
            raise FileNotFoundError(f"Missing or linked production skill: {path}")
    return skills


def agent_context() -> dict[str, object]:
    """Return one complete production briefing, independent of render and review receipts."""
    root = production_root()
    return {
        "version": "astrally.agent-context/1",
        "instructions": (root / "AGENTS.md").read_text(encoding="utf-8"),
        "skills": {
            name: path.read_text(encoding="utf-8") for name, path in skill_paths(root).items()
        },
        "soul": (root / "SOUL.md").read_text(encoding="utf-8"),
        "prompts": (root / "docs/PhotorealWalkthrough.md").read_text(encoding="utf-8"),
    }


def show(args: argparse.Namespace) -> int:
    try:
        root = production_root()
        if args.docs_command == "skills":
            skills = skill_paths(root)
            if args.name is None:
                names = [str(p) for p in skills.values()] if args.path else list(skills)
                print(json.dumps(names, ensure_ascii=False) if args.json else "\n".join(names))
                return 0
            if args.name not in skills:
                raise ValueError(f"Unknown skill: {args.name}. Run astrally docs skills.")
            path = skills[args.name]
        else:
            path = root / "docs" / "PhotorealWalkthrough.md"
        content = path.read_text(encoding="utf-8")
        if args.json:
            result = {"path": str(path)}
            if not args.path:
                result["content"] = content
            print(json.dumps(result, ensure_ascii=False))
        elif args.path:
            print(path)
        else:
            print(content, end="")
        return 0
    except (OSError, ValueError) as exc:
        error = json.dumps({"error": str(exc)}) if args.json else str(exc)
        print(error, file=sys.stderr)
        return 2


def register(commands: argparse._SubParsersAction) -> None:
    skills = commands.add_parser("skills", help="List production skills or read one by name")
    skills.add_argument("name", nargs="?")
    prompts = commands.add_parser("prompts", help="Read the two Japanese walkthrough prompts")
    for command in (skills, prompts):
        command.add_argument("--path", action="store_true", help="Print file paths only")
        command.set_defaults(func=show)
