"""Test the actual production handoff and the packaged shot guidance."""

import argparse
import json
import subprocess
import sys

import pytest

from astrally.docs.production import production_root
from astrally.docs.scene import catalog, scene_skills
from astrally.harness import cli


def run(*args):
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", *args], capture_output=True, text=True, timeout=20
    )


def test_shot_scope_and_reference_selection():
    shots = {
        "s1": "夜の会話。マイクを持ち替える",
        "s2": "NIGHT chase",
        "s3": "reaction to a transaction",
        "s4": "リアクション",
        "s5": "ＭＶ",
    }
    result = scene_skills(shots)
    assert result["shots"] == {
        "s1": ["dialogue", "night"],
        "s2": ["action", "night"],
        "s3": ["general"],
        "s4": ["comedy"],
        "s5": ["stage"],
    }
    assert set(result["applications"]) == {
        "dialogue",
        "night",
        "action",
        "general",
        "comedy",
        "stage",
    }
    assert result["rigging"]["shots"] == ["s1"]
    root = production_root() / ".agents/skills"
    for name, file, value in [
        ("astrally-rigging", "performance.md", result["rigging"]["guide"]),
        ("astrally-cinematography", "essence.md", result["essence"]),
    ]:
        assert value == (root / name / "references" / file).read_text().strip()
    assert "rigging" not in scene_skills({"land": "aerial landscape"})


@pytest.mark.parametrize(
    "direction,genre",
    [
        ("close up", "intimate"),
        ("霧の中のホラー", "suspense"),
        ("建築の内覧", "walkthrough"),
        ("海岸を空撮", "landscape"),
        ("商品の接写", "product"),
    ],
)
def test_single_scene(direction, genre):
    result = scene_skills({"s": direction})
    assert result["shots"]["s"] == [genre]
    assert list(result["applications"]) == [genre]
    assert catalog()[genre].body in result["applications"][genre]


def test_agent_receives_automatic_selection_and_explicit_override():
    task = "夜の会話"
    echo = ("--", sys.executable, "-c", "import sys; print(sys.stdin.read())")
    auto = run("agent", "run", "--task", task, *echo)
    assert auto.returncode == 0, auto.stderr
    payload = json.loads(auto.stdout)
    assert payload["task"] == task
    assert payload["scene_skills"] == scene_skills({"task": task})
    assert {"astrally-cinematography", "astrally-rigging"} <= payload["agent_context"][
        "skills"
    ].keys()
    options = ("--task", task, "--genre", "stage", "--genre", "stage", "--genre", "action")
    override = run("agent", "run", *options, *echo)
    brief = json.loads(override.stdout)["scene_skills"]
    assert brief["shots"]["task"] == ["stage", "action"]
    assert brief == json.loads(run("--json", "docs", "scene", *options).stdout)
    assert set(json.loads(run("--json", "docs", "scene").stdout)) == set(catalog())
    bad = run("agent", "run", "--task", task, "--genre", "../missing", *echo)
    assert bad.returncode == 2 and not bad.stdout and "Unknown genre" in bad.stderr


@pytest.mark.parametrize("op", ["plan", "run"])
def test_world_cli_keeps_guidance_out_of_plan(monkeypatch, tmp_path, capsys, op):
    original = {"intent": {"wide": "ウォークスルー", "close": "夜の告白"}}
    monkeypatch.setattr(cli, "plan", lambda *_: (original,))
    monkeypatch.setattr(cli, "execute", lambda *_, **kwargs: original)
    args = argparse.Namespace(op=op, world=tmp_path, cache=tmp_path, technical=True, go=None)
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert "scene_skills" not in original
    assert result["scene_skills"]["shots"] == {
        "wide": ["walkthrough"],
        "close": ["intimate", "night"],
    }
