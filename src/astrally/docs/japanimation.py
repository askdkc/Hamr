"""Read the JAPANIMATION skill's linked Markdown cards from a checkout or a wheel."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

FIELDS = {
    "scenes": ("検索", "作画", "撮影", "再検査", "技法"),
    "techniques": ("検索", "使う時", "手順", "検査と修正", "出典"),
    "sources": ("該当箇所", "記録"),
}
LINKS = {"技法": "techniques", "出典": "sources"}
Card = dict[str, str]
Catalog = dict[str, Card]


def read_cards(folder: Path, kind: str) -> Catalog:
    """Each level-three heading is a stable link target and a selectable ID."""
    path = folder / f"{kind}.md"
    cards: Catalog = {}
    group = ""
    for block in re.split(r"(?=^#{2,3} )", path.read_text(encoding="utf-8"), flags=re.M):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines or lines[0].startswith("# "):
            continue
        if lines[0].startswith("## "):
            group = lines[0][3:]
            continue
        key = lines[0].removeprefix("### ")
        if not group or key in cards or not re.fullmatch("[a-z][a-z0-9-]*", key):
            raise ValueError(f"{path}: invalid or repeated ID {key}")
        if len(lines) != len(FIELDS[kind]) + 2 or not re.fullmatch(r"\*\*.+\*\*", lines[1]):
            raise ValueError(f"{path}#{key}: incomplete card")
        card = {"group": group, "title": lines[1][2:-2]}
        if kind == "sources":
            source = re.fullmatch(r"\[(.+)\]\((https?://\S+)\)", card["title"])
            if not source:
                raise ValueError(f"{path}#{key}: missing source link")
            card["title"], card["url"] = source.groups()
        for name, line in zip(FIELDS[kind], lines[2:], strict=True):
            label, _, value = line.partition("　")
            if label != f"- {name}" or not value.strip():
                raise ValueError(f"{path}#{key}: missing {name}")
            if name in LINKS:
                ids = re.findall(r"\[([a-z0-9-]+)\]", value)
                if value != " ".join(f"[{i}]({LINKS[name]}.md#{i})" for i in ids):
                    raise ValueError(f"{path}#{key}: invalid {name} links")
                value = " ".join(ids)
            card[name] = value
        cards[key] = card
    if not cards:
        raise ValueError(f"{path}: no cards")
    return cards


def related(cards: Catalog, field: str, targets: Catalog) -> Catalog:
    keys = dict.fromkeys(key for card in cards.values() for key in card[field].split())
    missing = keys.keys() - targets.keys()
    if missing:
        raise ValueError(f"{field}の参照先がありません　{', '.join(sorted(missing))}")
    return {key: targets[key] for key in keys}


def plan(folder: Path, ids: list[str]) -> dict[str, Catalog]:
    scenes, techniques, sources = (read_cards(folder, kind) for kind in FIELDS)
    unknown = set(ids) - scenes.keys() - techniques.keys()
    if unknown:
        raise ValueError(f"不明な場面・技法　{', '.join(sorted(unknown))}")
    selected = {key: scenes[key] for key in ids if key in scenes}
    methods = related(selected, "技法", techniques)
    methods.update({key: techniques[key] for key in ids if key in techniques})
    return {"scenes": selected, "techniques": methods, "sources": related(methods, "出典", sources)}


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def search(folder: Path, query: str | None) -> dict[str, Catalog]:
    """Suggest candidates only. Match Japanese cues in context and Latin IDs as words."""
    if query is not None and not query.strip():
        raise ValueError("検索語が空です")
    text = normalize(query or "")
    words = set(re.findall("[a-z0-9-]+", text))
    results: dict[str, Catalog] = {}
    for kind in ("scenes", "techniques"):
        hits: Catalog = {}
        for key, card in read_cards(folder, kind).items():
            cues = [key, card["title"], *card["検索"].split()]
            found = []
            for cue in cues:
                term = normalize(cue)
                if term in (words if term.isascii() else text):
                    found.append(cue)
            if not text or found:
                hits[key] = {"group": card["group"], "title": card["title"]}
                if found:
                    hits[key]["match"] = " ".join(dict.fromkeys(found))
        results[kind] = hits
    return results


def render(result: dict[str, Catalog]) -> str:
    output = []
    for kind, cards in result.items():
        if not cards:
            continue
        heading = {"scenes": "場面", "techniques": "技法", "sources": "出典"}[kind]
        output.append(f"## {heading}\n")
        for key, card in cards.items():
            title = card["title"]
            if "url" in card:
                title = f"[{title}]({card['url']})"
            if FIELDS[kind][0] not in card:
                match = f"（{card['match']}）" if "match" in card else ""
                output.append(f"- {key}　{title}{match}")
                continue
            output.append(f"### {key}　{title}\n")
            output.extend(f"- {name}　{card[name]}" for name in FIELDS[kind] if name != "検索")
            output.append("")
        output.append("")
    return "\n".join(output).strip() or "該当なし。別の検索語か一覧から選んでください。"


def show(args: argparse.Namespace) -> int:
    from astrally.docs.production import production_root

    try:
        folder = production_root() / ".agents/skills/japanimation-workflow/references"
        if args.plan:
            cards = plan(folder, args.plan)
            form = (folder / "cut.md").read_text(encoding="utf-8").partition("\n## ")[0].strip()
        else:
            cards = search(folder, args.search)
            form = ""
        if args.json:
            payload: dict[str, object] = dict(cards)
            if form:
                payload["template"] = form
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(f"{form}\n\n{render(cards)}" if form else render(cards))
        return 0
    except (OSError, ValueError) as exc:
        error = json.dumps({"error": str(exc)}, ensure_ascii=False) if args.json else str(exc)
        print(error, file=sys.stderr)
        return 2


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("japanimation", help="Browse anime scenes and techniques")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--search", help="Find scene cues in a Japanese cut description or ID")
    mode.add_argument("--plan", nargs="+", metavar="ID", help="Combine scene and technique IDs")
    parser.set_defaults(func=show)
