"""Read the packaged production guides, or their originals in an editable checkout."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROMPTS = {
    "walkthrough": "PhotorealWalkthrough.md",
    "camera": "CameraRequest.md",
    "face": "PortraitTurntablePrompt.md",
}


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
        "prompts": (root / "docs" / PROMPTS["walkthrough"]).read_text(encoding="utf-8"),
        "camera_request": (root / "docs" / PROMPTS["camera"]).read_text(encoding="utf-8"),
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
            path = root / "docs" / PROMPTS[args.name]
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


def export_sakuga(args: argparse.Namespace) -> int:
    import shutil
    from tempfile import TemporaryDirectory

    base = production_root()
    package = Path(__file__).resolve().parents[1]
    try:
        dest = args.output
        if dest.exists() or dest.is_symlink():
            raise FileExistsError("Choose a new study directory")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as temp:
            root = Path(temp) / "study"
            (root / "docs").mkdir(parents=True)
            for path in (base / "docs").glob("Sakuga*.md"):
                shutil.copyfile(path, root / "docs" / path.name)
            tools = root / "tools"
            scripts = tools / "japanimation"
            scripts.mkdir(parents=True)
            for path in (base / "tools" / "japanimation").iterdir():
                if (
                    path.suffix in {".py", ".cpp", ".h", ".swift", ".sh", ".html", ".json"}
                    and not path.is_symlink()
                ):
                    shutil.copyfile(path, scripts / path.name)
            # Preserve relative C++ includes and the sources fingerprinted by lock_study.
            for folder, patterns in (
                ("production", ("curves.cpp",)),
                ("direct", ("*.py", "*.mm", "*.metal", "*.cpp")),
            ):
                target = root / "src" / "astrally" / folder
                target.mkdir(parents=True)
                for pattern in patterns:
                    for path in (package / folder).glob(pattern):
                        shutil.copyfile(path, target / path.name)
            root.rename(dest)
        guide = str(dest / "docs/SakugaTools.md")
        print(json.dumps({"guide": guide}) if args.json else guide)
        return 0
    except OSError as exc:
        print(f"astrally docs sakuga: {exc}", file=sys.stderr)
        return 1


def register(commands: argparse._SubParsersAction) -> None:
    from astrally.docs import astra, japanimation, scene, studio

    export = commands.add_parser(
        "sakuga", help="Copy Sakuga tools and study guides into a new directory"
    )
    export.add_argument("output", type=Path)
    export.set_defaults(func=export_sakuga)
    astra.register(commands)
    japanimation.register(commands)
    scene.register(commands)
    studio.register(commands)
    skills = commands.add_parser("skills", help="List production skills or read one by name")
    skills.add_argument("name", nargs="?")
    prompts = commands.add_parser("prompts", help="Read Japanese production prompts")
    prompts.add_argument(
        "name",
        nargs="?",
        choices=PROMPTS,
        default="walkthrough",
        help="Walkthrough (default), Blender camera, or turntable portrait prompt",
    )
    for command in (skills, prompts):
        command.add_argument("--path", action="store_true", help="Print file paths only")
        command.set_defaults(func=show)
