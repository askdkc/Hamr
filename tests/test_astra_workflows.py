"""Check case selection, provenance and fallback behavior through the public CLI."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.docs.astra import read_cards, search
from astrally.docs.production import production_root

FOLDER = production_root() / ".agents/skills/astra-workflows"
CARDS = FOLDER / "references/workflows.md"


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", "--json", "docs", "astra", *args],
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_skill_links_and_all_recipes_reachable() -> None:
    index = cli()
    assert index.returncode == 0, index.stderr
    ids = list(json.loads(index.stdout))
    links = re.findall(r"workflows\.md#([a-z-]+)", (FOLDER / "SKILL.md").read_text())
    assert sorted(ids) == sorted(links)
    response = cli("--plan", *ids)
    assert response.returncode == 0, response.stderr
    cards = json.loads(response.stdout)
    assert list(cards) == ids
    sources = "\n".join(card["sources"] for card in cards.values())
    posts = re.findall(r"\[@(\w+)\]\(https://x.com/(\w+)/status/(\d+)\)", sources)
    assert len({post for _, _, post in posts}) == 43
    assert all(label == handle for label, handle, _ in posts)
    recipes = re.findall(
        r"/blob/([0-9a-f]{40})/skills/gpt-6-3-astra-cases/recipes/([a-z0-9-]+)\.md", sources
    )
    assert len(recipes) == len(set(recipes)) == 25
    assert len({revision for revision, _ in recipes}) == 1
    assert recipes[0][0] in (FOLDER / "references/sources.md").read_text()


@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("Three.js station signs flicker", "route"),
        ("Z fighting and flickering panels", "route"),
        ("@norio", "route"),
        ("ThreeJS city sign", "route"),
        ("Three JS racing game", "play"),
        ("cinematic launch video", "edit"),
        ("@_mnat_", "sync"),
        ("single file", "package"),
        ("駅の看板がちらつく", "route"),
        ("C++ Metal offline frame export", "clock"),
        ("Ｂｌｅｎｄｅｒの図面から建築を復元", "archive"),
        ("雨雲の光の散乱を検証", "volume"),
        ("offline single-file HTML", "package"),
        ("UI theme switch", "control"),
        ("ナレーションと字幕の図解", "explain"),
        ("WebGPU racing game controls", "play"),
        ("music instrument audio sync", "sync"),
    ],
)
def test_relevant_workflow_ranks_first(query: str, first: str) -> None:
    matches = search(read_cards(CARDS), query)
    assert next(iter(matches)) == first


def test_no_accidental_selection_and_no_partial_results() -> None:
    cards = read_cards(CARDS)
    assert not search(cards, "build a credit calculator")
    assert not search(cards, "@norio_other")
    with pytest.raises(ValueError):
        search(cards, "　")
    bad = cli("--plan", "clock", "../invalid")
    assert bad.returncode == 2 and not bad.stdout
    assert "../invalid" in json.loads(bad.stderr)["error"]


def test_related_workflows_keep_selected_order_and_attribution() -> None:
    hit = cli("--search", "看板のちらつきと音声の同期")
    assert hit.returncode == 0 and set(json.loads(hit.stdout)) == {"route", "sync"}
    result = cli("--plan", "sync", "route", "sync")
    assert result.returncode == 0, result.stderr
    cards = json.loads(result.stdout)
    assert list(cards) == ["sync", "route"]
    assert "norio-871262.md" in cards["route"]["sources"]
    assert "norio-871262.md" not in cards["sync"]["sources"]
    assert all(card[key] for card in cards.values() for key in ("build", "check", "repair"))


def test_incomplete_or_duplicate_card_stops_loading(tmp_path: Path) -> None:
    text = CARDS.read_text(encoding="utf-8")
    path = tmp_path / "workflows.md"
    for damaged in (text + text, text.replace("**Repair**", "", 1), ""):
        path.write_text(damaged, encoding="utf-8")
        with pytest.raises(ValueError):
            read_cards(path)
