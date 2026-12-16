"""Exercise CLI dispatch without starting Blender or touching real preferences."""

import io
import sys
from pathlib import Path

import pytest

from astrally import cli
from astrally.blender_bridge.runner import resolve_blender


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    choice = tmp_path / "astrally" / "blender-mcp"
    launches = []

    def check(_args):
        launches.append(resolve_blender("fake-blender"))
        assert resolve_blender("fake-blender") == launches[-1]
        return 0

    monkeypatch.setattr(cli, "cmd_check_env", check)
    errors = Terminal()

    def run(*args, answer="", tty=True):
        stream = Terminal(answer) if tty else io.StringIO(answer)
        monkeypatch.setattr(sys, "stderr", errors)
        monkeypatch.setattr(sys, "stdin", stream)
        monkeypatch.setattr(sys, "argv", ["astrally", *args])
        assert cli.main() == 0
        return stream.read()

    return run, choice, launches


@pytest.mark.parametrize("answer,expected", [("i", "installed"), ("s", "skip")])
def test_ask_once_before_first_blender_use(session, answer, expected):
    run, choice, launches = session
    assert run("version", answer="unused") == "unused"
    assert not choice.exists()
    assert run("check-env", answer=f"?\n{answer}\nremaining") == "remaining"
    assert choice.read_text().strip() == expected
    assert run("check-env", answer="unused") == "unused"
    assert launches == ["fake-blender"] * 2
    assert sys.stderr.getvalue().count("https://github.com/EL4CTEO/rust-blender-mcp") == 1
    assert sys.stderr.getvalue().count("https://github.com/ahujasid/mcp-for-blender") == 1


@pytest.mark.parametrize("answer", ["", "\n"])
def test_defer_prevents_launch_and_reasks(session, answer):
    run, choice, launches = session
    with pytest.raises(SystemExit) as stop:
        run("check-env", answer=answer)
    assert stop.value.code == 2
    assert not launches and not choice.exists()
    assert resolve_blender("library") == "library"
    run("check-env", answer="installed\n")
    assert launches == ["fake-blender"]


def test_automation_and_library_calls_never_consume_input(session):
    run, choice, launches = session
    for flags in (["--json"], ["--quiet"]):
        assert run(*flags, "check-env", answer="unused") == "unused"
    assert run("check-env", tty=False, answer="unused") == "unused"
    assert resolve_blender("library") == "library"
    assert not choice.exists() and not sys.stderr.getvalue()
    assert len(launches) == 3


def test_tool_list_and_deferral_precede_launch(session, monkeypatch):
    run, choice, launches = session
    assert run("blender", "--list", answer="unused") == "unused"

    def never_launch(*args, **kwargs):
        pytest.fail("Tool launched before installation choice")

    monkeypatch.setattr("astrally.blender_bridge.skills.subprocess.run", never_launch)
    with pytest.raises(SystemExit) as stop:
        run("blender", "--tool", "env_report", answer="\n")
    assert stop.value.code == 2
    assert not choice.exists() and not launches
