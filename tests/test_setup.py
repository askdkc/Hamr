"""Exercise the bootstrap and session launcher without installing system tools."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nset -eu\n" + body)
    path.chmod(0o755)


def test_standalone_and_local_setup(tmp_path):
    folder = tmp_path / "New project"
    folder.mkdir()
    installer = shutil.copy(ROOT / "setup.sh", folder)
    script(folder / "uname", "echo 'Darwin arm64'")
    script(
        folder / "git",
        """test "$1" = clone
test "$2" = https://github.com/askdkc/astrally.git
mkdir "$3"
mkdir "$3/tools"
cp setup.sh "$3/"
cp builder "$3/tools/setup-macos.sh"
""",
    )
    script(folder / "builder", 'echo "$0" "$@"')
    env = dict(os.environ, PATH=f"{folder}:{os.environ['PATH']}")
    checkout = folder / "astrally"
    for path in (installer, checkout / "setup.sh"):
        output = subprocess.check_output(
            ["sh", path, "--skip-brew", "--extras"], cwd=folder, text=True, env=env
        )
        assert output.strip() == f"{checkout}/tools/setup-macos.sh --skip-brew --extras"


def test_codex_uses_checkout_tools(tmp_path):
    checkout = tmp_path / "CG Production"
    tools = checkout / "tools"
    tools.mkdir(parents=True)
    launcher = shutil.copy(ROOT / "tools/astrally-codex", tools)
    command = checkout / ".venv/bin/astrally"
    script(command, "exit 0")
    script(tmp_path / "codex", 'pwd; command -v astrally; printf "%s\\n" "$@"')
    result = subprocess.check_output(
        [launcher, "mcp", "get", "astrally"],
        cwd=tmp_path,
        env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"),
        text=True,
    ).splitlines()
    assert result[:3] == [str(checkout), str(command), "-c"]
    assert f'command="{command}"' in result[3]
    assert f'["mcp", "--root", "{checkout}"]' in result[3]
    assert result[4:] == ["mcp", "get", "astrally"]
