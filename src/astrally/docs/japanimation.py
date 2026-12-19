"""Read the JAPANIMATION skill's linked Markdown cards from a checkout or a wheel."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

REFERENCES = Path(".agents/skills/japanimation-workflow/references")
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


def source_matches(folder: Path, query: str) -> Catalog:
    """Search titles and locators, keeping short IDs and Latin words unambiguous."""
    term = normalize(query.strip())
    if not term:
        raise ValueError("出典の検索語が空です")
    words = set(re.findall("[a-z0-9-]+", term))
    hits = {}
    pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])" if term.isascii() else re.escape(term)
    for key, card in read_cards(folder, "sources").items():
        title = normalize(card["title"] + " " + card["該当箇所"])
        works = re.findall("『([^』]+)』", title)
        names = [work.partition("~")[0].strip() for work in works]
        in_query = any(
            len(name) >= 3 and (name in words if name.isascii() else name in term) for name in names
        )
        if key in words or re.search(pattern, title) or in_query:
            hits[key] = card
    return hits


def from_source(folder: Path, query: str) -> dict[str, Catalog]:
    """Reverse direct references only. A matching scene is a candidate, not evidence."""
    sources = source_matches(folder, query)
    if not sources:
        raise ValueError(f"該当する出典がありません　{query}")
    techniques = read_cards(folder, "techniques")
    scenes = read_cards(folder, "scenes")
    methods = {
        key: card for key, card in techniques.items() if sources.keys() & set(card["出典"].split())
    }
    candidates = {}
    for key, card in scenes.items():
        matches = [m for m in card["技法"].split() if m in methods]
        if matches:
            candidates[key] = {"title": card["title"], "match": " ".join(matches)}
    return {"sources": sources, "techniques": methods, "scenes": candidates}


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
                if term.isascii():
                    matched = term in words
                elif term[0].isdigit():
                    matched = re.search(r"(?<![0-9])" + re.escape(term), text) is not None
                else:
                    matched = term in text
                if matched:
                    found.append(cue)
            if not text or found:
                hits[key] = {"group": card["group"], "title": card["title"]}
                if found:
                    hits[key]["match"] = " ".join(dict.fromkeys(found))
        results[kind] = hits
    if len(text.strip()) >= 2 and (sources := source_matches(folder, text)):
        results["sources"] = sources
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


def plan_template(folder: Path, ids: list[str]) -> str:
    """Put the character worksheet before any accompanying cut sheet."""
    character_ids = {"character-modeling", "model-sheet"}
    forms = []
    if character_ids.intersection(ids):
        guide = (folder / "character-modeling.md").read_text(encoding="utf-8")
        _, _, body = guide.partition("```markdown\n")
        sheet, closing, _ = body.partition("\n```")
        if not closing or not sheet.strip():
            raise ValueError("キャラクター設定指示書のひな形がありません")
        forms.append(sheet.strip())
    if set(ids) - character_ids:
        cut = (folder / "cut.md").read_text(encoding="utf-8")
        forms.append(cut.partition("\n## ")[0].strip())
    return "\n\n".join(forms)


def character_prompt(folder: Path) -> str:
    """Read the complete task for the character artist without Markdown conversion."""
    path = folder / "character-prompt.md"
    if path.is_symlink():
        raise ValueError(f"Linked character prompt: {path}")
    prompt = path.read_text(encoding="utf-8")
    if not prompt.strip():
        raise ValueError("キャラクター生成の作業指示が空です")
    return prompt


def lookup(
    folder: Path,
    *,
    ids: list[str] | None = None,
    query: str | None = None,
    source: str | None = None,
) -> tuple[dict[str, Catalog], dict[str, str]]:
    """Return cards and the documents to hand to the production agent."""
    if sum(value is not None for value in (ids, query, source)) > 1:
        raise ValueError("Choose only one of plan, search or source")
    if source is not None:
        return from_source(folder, source), {}
    if ids is not None:
        cards = plan(folder, ids)
        documents = {"template": plan_template(folder, ids)}
        if "character-modeling" in cards["scenes"]:
            documents["character_prompt"] = character_prompt(folder)
        return cards, documents
    return search(folder, query), {}


def show(args: argparse.Namespace) -> int:
    from astrally.docs.production import production_root

    try:
        if getattr(args,"director_brief",None) is not None:
            from astrally.production.director_packet import compile_packet
            packet=compile_packet(json.loads(args.director_brief.read_text(encoding="utf-8")))
            print(json.dumps(packet,ensure_ascii=False,indent=2))
            return 0
        cards, documents = lookup(
            production_root() / REFERENCES, ids=args.plan, query=args.search, source=args.source
        )
        if args.json:
            print(json.dumps({**cards, **documents}, ensure_ascii=False))
        else:
            if "template" in documents:
                print(documents["template"], end="\n\n")
            print(render(cards))
            if "character_prompt" in documents:
                print("\n## キャラクター生成AIへの作業指示（全文）\n")
                print(documents["character_prompt"])
        return 0
    except (OSError, ValueError) as exc:
        error = json.dumps({"error": str(exc)}, ensure_ascii=False) if args.json else str(exc)
        print(error, file=sys.stderr)
        return 2


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("japanimation", help="Browse anime scenes and techniques")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--director-brief", type=Path, metavar="BRIEF_JSON",
                      help="Compile one locked directing brief into separate creation handoffs")
    mode.add_argument("--search", help="Find scene cues in a Japanese cut description or ID")
    mode.add_argument("--source", help="Trace a source ID, title or topic to methods and scenes")
    mode.add_argument("--plan", nargs="+", metavar="ID", help="Combine scene and technique IDs")
    parser.set_defaults(func=show)
