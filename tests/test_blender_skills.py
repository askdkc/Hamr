"""Check the installed tool catalog and invocation without a Blender process."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.docs.production import agent_context, production_root


def invoke(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", "blender", *args],
        env={**os.environ, **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_catalog_and_workflow() -> None:
    context = agent_context()
    skills = context["skills"]
    workflow = skills["astrally-blender-workflow"]
    assert "https://github.com/EL4CTEO/blender-skills" in workflow
    assert "rust_blender_mcp" in workflow
    assert "blender-workflow-recipes" in skills
    for project in (
        "mikedh/trimesh",
        "hjwdzh/QuadriFlow",
        "specoolar/Blender-BakeLab2",
        "makehumancommunity/makehuman",
        "sentfromspacevr/robust-weight-transfer",
        "shteeve3d/blender-wiggle-2",
    ):
        assert f"https://github.com/{project}/" in workflow
    result = invoke("--list")
    assert result.returncode == 0, result.stderr
    tools = json.loads(result.stdout)["tools"]
    assert len(tools) == 45
    assert tools["camera_frame"] == "blender-camera-framing"
    root = production_root() / ".agents/skills"
    assert (root / "blender-core/LICENSE").is_file()
    assert (
        root / "blender-addon-development/assets/addon_template/blender_manifest.toml"
    ).is_file()
    for tool, name in tools.items():
        assert name in skills
        assert (root / name / "scripts" / f"{tool}.py").is_file()
    assert invoke("--list", "--empty").returncode == 2
    unknown = invoke("--tool", "unknown")
    assert unknown.returncode == 2 and not json.loads(unknown.stdout)["ok"]


def test_invalid_override_never_falls_back_to_a_real_install(tmp_path: Path) -> None:
    result = invoke("--tool", "env_report", BLENDER_PATH=str(tmp_path / "missing"))
    assert result.returncode == 2 and "executable not found" in result.stderr


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell stub")
def test_command_forwarding_and_rejected_check(tmp_path: Path) -> None:
    fake = tmp_path / "fake blender"
    fake.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$@" > "$LOG"\n'
        """echo '@@JSON@@{"ok":true,"pass":false}'\n"""
    )
    fake.chmod(0o700)
    log = tmp_path / "log"
    result = invoke(
        "--blend",
        "model r01.blend",
        "--tool",
        "qa_check",
        "--require-pass",
        "--",
        "--objects",
        "Body",
        "Shirt",
        BLENDER_PATH=str(fake),
        CODEX_SANDBOX="",  # Simulate a permitted launch of the shell stub.
        LOG=str(log),
        ASTRALLY_CYCLES_DEVICE="auto",
    )
    assert result.returncode == 3, (result.stdout, result.stderr)
    assert json.loads(result.stdout) == {"ok": True, "pass": False}
    args = log.read_text().splitlines()
    assert "model r01.blend" in args
    assert Path(args[args.index("-P") + 1]).name == "qa_check.py"
    rest = args[args.index("--") + 1 :]
    if sys.platform == "darwin":
        assert rest[:2] == ["--cycles-device", "METAL"]
        rest = rest[2:]
    assert rest == ["--objects", "Body", "Shirt"]


@pytest.mark.blender
@pytest.mark.skipif(os.environ.get("RUN_BLENDER") != "1", reason="requires Blender")
def test_factory_camera_pass_and_crop() -> None:
    args = [
        "--tool",
        "camera_frame",
        "--require-pass",
        "--",
        "--objects",
        "Cube",
        "--camera",
        "Camera",
        "--frames",
        "1-24",
    ]
    original = invoke(*args)
    assert original.returncode == 0, (original.stdout, original.stderr)
    assert json.loads(original.stdout)["samples"] == 24
    crop = invoke(*args, "--safe", "0.45", "0.45", "0.55", "0.55")
    assert crop.returncode == 3 and json.loads(crop.stdout)["failed_count"] == 24
