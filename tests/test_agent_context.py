"""Exercise the actual agent input and compare every body with its source."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.docs.production import agent_context

ROOT = Path(__file__).resolve().parents[1]


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", *args], capture_output=True, text=True, timeout=20
    )


def test_agent_receives_every_skill_and_production_prompts() -> None:
    expected = {
        path.parent.name: path.read_text(encoding="utf-8")
        for path in (ROOT / ".agents/skills").glob("*/SKILL.md")
    }
    task = "ウォークスルーを改善する"
    receiver = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"
    run = cli("agent", "run", "--task", task, "--", sys.executable, "-c", receiver)
    assert run.returncode == 0, run.stderr
    payload = json.loads(run.stdout)
    assert payload["task"] == task
    assert "character_prompt" not in payload
    context = payload["agent_context"]
    credo = "DON'T BE LAZY. QUALITY IS MY SPIRIT."
    assert context["soul"] == (ROOT / "SOUL.md").read_text(encoding="utf-8")
    assert credo in context["soul"]
    assert json.dumps(context).count(credo) == 1
    assert "Keep the production credo internal" in context["instructions"]
    assert "On the third consecutive miss" in context["instructions"]
    assert "history-free subagent" in context["instructions"]
    for guide in (
        context["instructions"],
        context["skills"]["astrally-cg-production"],
        context["skills"]["blender-character-workflow"],
    ):
        assert "https://github.com/ahujasid/mcp-for-blender#quickstart" in guide
        assert "rust_blender_mcp" in guide
    assert context["skills"] == expected
    assert context["prompts"] == (ROOT / "docs/PhotorealWalkthrough.md").read_text(encoding="utf-8")
    assert context["camera_request"] == (ROOT / "docs/CameraRequest.md").read_text(encoding="utf-8")
    assert context["instructions"] == (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert context == json.loads(cli("agent", "context").stdout)
    assert context == json.loads(cli("world", "services").stdout)["agent_context"]


def test_japanimation_character_agent_receives_full_prompt() -> None:
    task = "主人公のアニメキャラクターを生成する"
    receiver = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"
    run = cli(
        "agent",
        "run",
        "--japanimation-character",
        "--task",
        task,
        "--",
        sys.executable,
        "-c",
        receiver,
    )
    assert run.returncode == 0, run.stderr
    payload = json.loads(run.stdout)
    assert payload["task"] == task
    prompt = ROOT / ".agents/skills/japanimation-workflow/references/character-prompt.md"
    assert payload["character_prompt"] == prompt.read_text(encoding="utf-8")


def test_agent_exit_and_missing_resources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = cli(
        "agent", "run", "--task", "test", "--", sys.executable, "-c", "raise SystemExit(7)"
    )
    assert result.returncode == 7
    assert cli("agent", "run", "--task", "test").returncode == 2
    monkeypatch.setattr("astrally.docs.production.production_root", lambda: tmp_path)
    (tmp_path / "AGENTS.md").write_text("test")
    with pytest.raises(FileNotFoundError, match="production skill"):
        agent_context()


def test_read_production_guides() -> None:
    context = agent_context()
    name = "astrally-cinematic-review"
    assert json.loads(cli("--json", "docs", "skills").stdout) == list(context["skills"])
    assert cli("docs", "skills", name).stdout == context["skills"][name]
    assert cli("docs", "prompts").stdout == context["prompts"]
    assert cli("docs", "prompts", "walkthrough").stdout == context["prompts"]
    assert cli("docs", "skills", "../unknown").returncode == 2


def test_camera_request_template() -> None:
    args = ("docs", "prompts", "camera")
    path = ROOT / "docs/CameraRequest.md"
    template = path.read_text(encoding="utf-8")
    assert cli(*args).stdout == template
    assert cli(*args, "--path").stdout.strip() == str(path)
    assert json.loads(cli("--json", *args).stdout) == {"path": str(path), "content": template}
    assert json.loads(cli("--json", *args, "--path").stdout) == {"path": str(path)}
    assert cli("docs", "prompts", "../unknown").returncode == 2


@pytest.mark.parametrize("mode", ["astrally-cg-production", "japanimation-workflow"])
def test_anime_studio_is_routed_from_both_production_modes(mode):
    studio = "astrally-anime-character-studio"
    receiver = "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())"
    flags = ["--japanimation-character"] if mode == "japanimation-workflow" else []
    result = cli("agent", "run", *flags, "--task", "Reconstruct a stylized head", "--",
                 sys.executable, "-c", receiver)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    skills = payload["agent_context"]["skills"]
    assert f"../{studio}/SKILL.md" in skills[mode]
    assert "docs/AnimeCharacterStudio.md" in skills[studio]
    guide = ROOT / "docs/AnimeCharacterStudio.md"
    assert guide.is_file()
    assert "AnimeCharacterStudio" in (ROOT / "setup.py").read_text(encoding="utf-8")
    assert not (ROOT / ".agents/skills" / studio / "scripts").exists()
    if flags:
        assert payload["character_prompt"]


@pytest.mark.parametrize(
    ("name", "guide"),
    [
        ("astrally-blender-anything", "FootageReconstruction.md"),
        ("astrally-cinematic-landscapes", "CinematicLandscapes.md"),
    ],
)
def test_background_workflows_are_routed_and_bundled(name, guide):
    result = cli("agent", "context")
    assert result.returncode == 0, result.stderr
    skills = json.loads(result.stdout)["skills"]
    for route in (
        "astrally-cg-production",
        "astrally-environment-production",
        "japanimation-workflow",
    ):
        assert f"../{name}/SKILL.md" in skills[route]
    assert guide in skills[name]
    listing = cli("docs", "skills", name, "--path")
    assert listing.returncode == 0, listing.stderr
    folder = Path(listing.stdout.strip()).parent
    assert (folder / "LICENSE").is_file()
    assert (folder / "UPSTREAM.md").is_file()
    assert (folder.parents[2] / "docs" / guide).is_file()


def test_city_starter_builds_an_editable_world(tmp_path):
    recipe = ROOT / "examples/procedural/cinematic-district.json"
    result = cli("world", "generate", str(recipe), "--coarse", "--out", str(tmp_path / "district"))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "district" / "manifest.json").is_file()
