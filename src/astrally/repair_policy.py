"""Stop a failed strategy and separate observations from the repair journal."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NoReturn

REPAIR_MISSES = 3
RECONSTRUCTION_REQUIRED = "reconstruction_required"


def reconstruction_brief(objective: str, **facts: object) -> dict:
    return {
        "status": RECONSTRUCTION_REQUIRED,
        "objective": objective,
        "facts": facts,
        "next": (
            "Design from requirements in a fresh context before inspecting prior edits. "
            "Compare targeted repair, independent reconstruction and a distinct alternative "
            "under unchanged checks. Preserve prior passes and report unresolved gaps."
        ),
    }


def stop_for_reconstruction(folder: Path, brief: dict) -> NoReturn:
    path = folder / "reconstruction.json"
    with NamedTemporaryFile(mode="w", dir=folder, delete=False) as out:
        json.dump(brief, out, indent=2, allow_nan=False)
    Path(out.name).replace(path)
    raise ValueError(
        f"{RECONSTRUCTION_REQUIRED} after {REPAIR_MISSES} failed repairs. "
        f"Rebuild from the fixed requirements. Independent design brief: {path}"
    )
