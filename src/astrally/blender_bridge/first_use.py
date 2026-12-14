"""Offer the optional Blender MCP setup once, only in an interactive CLI session."""

from __future__ import annotations

import os
import sys
from contextvars import ContextVar
from pathlib import Path

interactive = ContextVar("astrally_interactive", default=False)


def ask_before_blender() -> None:
    """Defer until Blender is needed. Never launch installers or send MCP requests."""
    if not interactive.get():
        return
    interactive.set(False)
    if not (sys.stdin and sys.stdin.isatty() and sys.stderr and sys.stderr.isatty()):
        return

    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    choice = root / "astrally" / "blender-mcp"
    try:
        if choice.read_text(encoding="utf-8").strip() in ("installed", "skip"):
            return
    except (OSError, UnicodeError):
        pass

    print(
        "For interactive control, use an existing bridge or set up a third-party bridge.\n"
        "Rust Blender MCP: https://github.com/EL4CTEO/rust-blender-mcp#install\n"
        "Blender MCP: https://github.com/ahujasid/mcp-for-blender#quickstart\n"
        "For the latter, run 'uvx mcp-for-blender setup' in another terminal.\n"
        "Astrally can also run local Blender jobs without MCP.",
        file=sys.stderr,
    )
    while True:
        print(
            "[i] Installed, [s] skip MCP, or Enter to stop for setup: ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        answer = sys.stdin.readline().strip().lower()
        if not answer:
            raise SystemExit(2)
        if answer in ("i", "installed", "s", "skip"):
            break

    try:
        choice.parent.mkdir(parents=True, exist_ok=True)
        choice.write_text("installed\n" if answer.startswith("i") else "skip\n", encoding="utf-8")
    except OSError as exc:
        print(f"Could not save Blender MCP preference: {exc}", file=sys.stderr)
