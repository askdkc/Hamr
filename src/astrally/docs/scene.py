"""Select shot-specific craft notes without modifying locked production inputs."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass

from astrally.docs.astra import matches_cue
from astrally.docs.production import production_root

RIG_CUES = (
    "リグ",
    "リギング",
    "持ち替え",
    "握り",
    "重心移動",
    "接地",
    "着地",
    "足滑り",
    "支持足",
    "ウェイト塗り",
    "表情",
    "瞬き",
    "rig",
    "rigging",
    "skinning",
    "foot-plant",
    "hand-off",
    "IK",
    "FK",
    "foot sliding",
    "facial animation",
)


@dataclass(frozen=True)
class Genre:
    title: str
    cues: tuple[str, ...]
    body: str


def _reference(skill: str, name: str) -> str:
    path = production_root() / ".agents" / "skills" / skill / "references" / name
    if path.resolve() != path:
        raise ValueError(f"Linked scene reference: {path}")
    return path.read_text(encoding="utf-8").strip()


def catalog() -> dict[str, Genre]:
    source = _reference("astrally-cinematography", "scenes.md")
    entries = {}
    for block in source.split("\n## ")[1:]:
        heading, cues, body = block.split("\n", 2)
        key, _, title = heading.partition(" ")
        words = cues.split()
        if (
            not re.fullmatch("[a-z][a-z0-9-]*", key)
            or key in entries
            or not title
            or words[:1] != ["手掛かり"]
            or not body.strip()
        ):
            raise ValueError(f"Invalid scene entry: {heading}")
        entries[key] = Genre(title, tuple(words[1:]), body.strip())
    if "general" not in entries:
        raise ValueError("Missing general scene guidance")
    return entries


def _select(entries: dict[str, Genre], text: str) -> list[str]:
    # リアクション (reaction) contains アクション (action).
    action_text = text.replace("リアクション", "")
    return [
        key
        for key, entry in entries.items()
        if any(matches_cue(cue, action_text if key == "action" else text) for cue in entry.cues)
    ] or ["general"]


def scene_skills(shots: dict[str, str], genres: list[str] | None = None) -> dict:
    """Share the research and each selected application once across the cut."""
    entries = catalog()
    explicit = list(dict.fromkeys(genres or []))
    for key in explicit:
        if key not in entries:
            raise ValueError(f"Unknown genre: {key}. List genres with astrally docs scene.")
    selections = {}
    applications = {}
    rig_shots = []
    for shot, direction in shots.items():
        text = unicodedata.normalize("NFKC", direction).casefold()
        selected = explicit or _select(entries, text)
        if any(matches_cue(cue, text) for cue in RIG_CUES):
            rig_shots.append(shot)
        selections[shot] = selected
        for key in selected:
            entry = entries[key]
            applications[key] = f"## {entry.title}\n\n{entry.body}"
    result = {
        "skill": "astrally-cinematography",
        "shots": selections,
        "essence": _reference("astrally-cinematography", "essence.md"),
        "applications": applications,
    }
    if rig_shots:
        result["rigging"] = {
            "skill": "astrally-rigging",
            "shots": rig_shots,
            "guide": _reference("astrally-rigging", "performance.md"),
        }
    return result


def show(args: argparse.Namespace) -> int:
    try:
        if args.task or args.genre:
            result = scene_skills({"task": args.task}, args.genre)
            output = "\n\n".join([result["essence"], *result["applications"].values()])
            if "rigging" in result:
                output += "\n\n" + result["rigging"]["guide"]
        else:
            result = {key: entry.title for key, entry in catalog().items()}
            output = "\n".join(f"{key} — {title}" for key, title in result.items())
        print(json.dumps(result, ensure_ascii=False) if args.json else output)
        return 0
    except (OSError, ValueError) as exc:
        error = json.dumps({"error": str(exc)}, ensure_ascii=False) if args.json else str(exc)
        print(error, file=sys.stderr)
        return 2


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("scene", help="List genres or read shot-specific cinematography")
    parser.add_argument("--task", default="", help="Select from a Japanese or English direction")
    parser.add_argument("--genre", action="append", help="Override automatic selection, repeatable")
    parser.set_defaults(func=show)
