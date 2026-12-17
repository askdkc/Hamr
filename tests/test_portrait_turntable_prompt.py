"""The face workflow exposes the packaged, read-only portrait prompt."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    ).stdout


def test_face_prompt_routes_from_production_skill():
    args = ("docs", "prompts", "face")
    payload = json.loads(cli("--json", *args))
    prompt = Path(payload["path"])
    assert prompt.name == "PortraitTurntablePrompt.md"
    assert payload["content"] == prompt.read_text(encoding="utf-8")
    assert cli(*args) == payload["content"]
    assert cli(*args, "--path").strip() == str(prompt)
    assert prompt.parent.parent == ROOT or (prompt.parent.parent / ".agents/skills").is_dir()
    assert "astrally docs prompts face" in cli("docs", "skills", "astrally-cg-production")
    assert "Never run orbit generation" in payload["content"]
    assert "base, face-HD and final-HD" in payload["content"]
    assert "do not upload subject imagery" in payload["content"]
    context = json.loads(cli("agent", "context"))
    assert "astrally docs prompts face" in context["skills"]["astrally-cg-production"]
    assert payload["content"] not in context.values()
