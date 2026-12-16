"""The macOS Codex sandbox must never start a Blender script, even for CPU work."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.blender_bridge import runner
from astrally.docs.production import production_root
from astrally.procedural.compiler import build
from astrally.procedural.render import render


@pytest.fixture
def seatbelt(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("CODEX_SANDBOX", "seatbelt")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch"))


@pytest.mark.parametrize("device", ["cpu", "metal"])
def test_worker_checks_host_before_launch(seatbelt, device):
    with pytest.raises(PermissionError, match="require_escalated"):
        runner.blender_worker("render.py", render=True, device=device)
    result = runner.run_inline_script("import bpy", env={"CODEX_SANDBOX": ""})
    assert not result.success and "require_escalated" in result.stderr


def test_other_platforms_and_network_only_restrictions(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("CODEX_SANDBOX", "seatbelt")
    runner.require_blender_access()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("CODEX_SANDBOX")
    monkeypatch.setenv("CODEX_SANDBOX_NETWORK_DISABLED", "1")
    runner.require_blender_access()


@pytest.mark.parametrize("backend", ["cycles-cpu", "cycles-metal"])
def test_blocked_render_leaves_take_path_unused(tmp_path, seatbelt, backend):
    recipe = tmp_path / "ground.json"
    recipe.write_text(
        json.dumps(
            dict(
                version="astrally.world/2",
                seed=9,
                duration=0.5,
                generators=dict(ground=dict(type="terrain.heightfield", size_m=40, relief_m=0)),
            )
        )
    )
    world, out = tmp_path / "world", tmp_path / "plates"
    build(recipe, world)
    with pytest.raises(PermissionError, match="require_escalated"):
        render(
            world,
            out,
            [dict(name="frame-000000", camera="main", time=0)],
            backend=backend,
            width=96,
            height=64,
            samples=2,
            shutter=0,
            subsamples=1,
            fps=24,
            plates=True,
        )
    assert not out.exists()


@pytest.mark.parametrize("args", [["--expr", "import bpy"], ["--astrally", "--tool", "qa_check"]])
def test_standalone_and_bundled_tools_reject_before_spawn(seatbelt, monkeypatch, args, capsys):
    import runpy

    script = production_root() / ".agents/skills/blender-core/scripts/run_in_blender.py"
    main = runpy.run_path(str(script))["main"]
    monkeypatch.setattr(sys, "argv", [str(script), *args])
    monkeypatch.setenv("BLENDER_EXE", str(Path(sys.executable).resolve()))
    assert main() == 2
    report = json.loads(capsys.readouterr().out)
    assert not report["ok"] and "require_escalated" in report["error"]
