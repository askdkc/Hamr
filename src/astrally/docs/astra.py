"""Select case-derived workflows from the bundled Astra skill."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

from astrally.docs.production import production_root

Card = dict[str, str]
Catalog = dict[str, Card]


def read_cards(path: Path) -> Catalog:
    """Read the same Markdown that agents can use without the CLI."""
    cards: Catalog = {}
    for block in path.read_text(encoding="utf-8").split("\n## ")[1:]:
        key, _, body = block.partition("\n")
        if not re.fullmatch("[a-z][a-z0-9-]*", key) or key in cards:
            raise ValueError(f"Invalid or repeated workflow ID: {key}")
        parts = body.strip().split("\n\n")
        fields = ("title", "cues", "use", "build", "check", "repair", "sources")
        if len(parts) != len(fields):
            raise ValueError(f"Incomplete workflow: {key}")
        card = dict(zip(fields, parts, strict=True))
        card["title"] = card["title"].strip("*")
        for field in ("cues", "use", "build", "check", "repair"):
            prefix = "Cues · " if field == "cues" else f"**{field.title()}** "
            if not card[field].startswith(prefix):
                raise ValueError(f"Missing {field} in {key}")
            card[field] = card[field].removeprefix(prefix).strip()
        if not all(card.values()) or "](https://" not in card["sources"]:
            raise ValueError(f"Missing content or source in {key}")
        cards[key] = card
    if not cards:
        raise ValueError(f"No workflows in {path}")
    return cards


def matches_cue(cue: str, text: str) -> bool:
    """Allow Three.js, Three JS and ThreeJS while keeping C++ and @handles literal."""
    term = cue.casefold()
    if not term.isascii():
        return term in text
    if "-" not in term and "." not in term and term not in text:
        return False
    pattern = r"[-.\s]*".join(re.escape(word) for word in re.split(r"[-.]", term))
    return re.search(rf"(?<![a-z0-9_]){pattern}(?![a-z0-9_])", text) is not None


@lru_cache(maxsize=64)
def _cues(key: str, words: str, sources: str) -> tuple[str, ...]:
    handles = re.findall(r"\[(@\w+)\]", sources)
    return tuple(dict.fromkeys([key, *words.split(), *handles]))


def search(cards: Catalog, query: str | None) -> Catalog:
    """Rank by distinct matching cues, keeping the index order for ties."""
    if query is not None and not query.strip():
        raise ValueError("Provide a search term or omit --search to list workflows")
    text = unicodedata.normalize("NFKC", query or "").casefold()
    hits: Catalog = {}
    for key, card in cards.items():
        cues = _cues(key, card["cues"], card["sources"])
        matches = [cue for cue in cues if text and matches_cue(cue, text)]
        if matches or query is None:
            hits[key] = {"title": card["title"], "match": " ".join(matches)}
    return dict(sorted(hits.items(), key=lambda item: -len(item[1]["match"].split())))


def select(cards: Catalog, ids: list[str]) -> Catalog:
    """Preserve the caller's priority and reject partial plans."""
    unknown = set(ids) - cards.keys()
    if unknown:
        raise ValueError(f"Unknown workflow: {', '.join(sorted(unknown))}")
    return {key: cards[key] for key in ids}


def render(cards: Catalog) -> str:
    lines = []
    for key, card in cards.items():
        if "match" in card:
            match = f" ({card['match']})" if card["match"] else ""
            lines.append(f"{key} — {card['title']}{match}")
        else:
            lines.append(f"## {key} — {card['title']}\n")
            for field in ("use", "build", "check", "repair"):
                lines.append(f"**{field.title()}** {card[field]}\n")
            lines.append(f"{card['sources']}\n")
    return "\n".join(lines).rstrip() or "No matching workflows."


def show(args: argparse.Namespace) -> int:
    try:
        path = production_root() / ".agents/skills/astra-workflows/references/workflows.md"
        cards = read_cards(path)
        result = select(cards, args.plan) if args.plan else search(cards, args.search)
        print(json.dumps(result, ensure_ascii=False) if args.json else render(result))
        return 0
    except (OSError, ValueError) as exc:
        error = json.dumps({"error": str(exc)}, ensure_ascii=False) if args.json else str(exc)
        print(error, file=sys.stderr)
        return 2


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("astra", help="Browse production techniques from Astra cases")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--search", help="Find workflows using English or Japanese cues")
    mode.add_argument("--plan", nargs="+", metavar="ID", help="Show selected methods and sources")
    parser.set_defaults(func=show)
