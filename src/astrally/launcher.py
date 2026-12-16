"""Start Codex with one Astrally server scoped to the current project."""

import json
import os
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path


def launch(*args: str) -> int:
    if find_spec("mcp") is None:
        print("Run setup.sh or install astrally[mcp] to start Codex.", file=sys.stderr)
        return 2

    codex = shutil.which("codex") or (
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
    )
    if not os.access(codex, os.X_OK):
        print("Install the Codex CLI or put it on PATH.", file=sys.stderr)
        return 2

    # Use this installation even if the project has a different Python or astrally.
    # Isolated mode also keeps project files off the server's Python import path.
    server_args = ["-I", "-m", "astrally.cli", "mcp", "--root", str(Path.cwd())]
    config = (
        "mcp_servers.astrally={required=true,command="
        + json.dumps(sys.executable, ensure_ascii=False)
        + ",args="
        + json.dumps(server_args, ensure_ascii=False)
        + "}"
    )
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    os.execv(codex, ["codex", "-c", config, *args])


if __name__ == "__main__":
    sys.exit(launch(*sys.argv[1:]))
