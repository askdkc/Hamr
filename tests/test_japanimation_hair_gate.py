"""Production handoffs must route visible-hair cuts through the lock gate."""
from pathlib import Path
import json
import subprocess
import sys


def test_hair_gate_is_delivered_by_agent_context_and_docs():
    root = Path(__file__).resolve().parents[1]
    package = Path(__import__("astrally").__file__).resolve()
    env_root = package.parents[1]
    prefix = [sys.executable, "-m", "astrally.cli"]
    payload = json.loads(subprocess.check_output(
        [*prefix, "agent", "context"], cwd=env_root, text=True,
    ))
    skills = payload["skills"]
    for name in ("japanimation-workflow", "astrally-hair-coherence"):
        body = subprocess.check_output([*prefix, "docs", "skills", name], cwd=env_root, text=True)
        assert body == skills[name]
        assert "docs/JAPANIMATION-WORKFLOW.md#hair-lock-gate" in body
    workflow = skills["japanimation-workflow"]
    assert "For every cut with visible hair" in workflow
    assert "unreviewed frames block handoff" in workflow
    document = (root / "docs/JAPANIMATION-WORKFLOW.md").read_text()
    assert document.count('id="hair-lock-gate"') == 1
    assert "実際に書き出したカットの全コマ" in document
    assert "surface motion simulate" in document and "surface metal-curves" in document
