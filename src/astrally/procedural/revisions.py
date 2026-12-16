"""Recover an editable source tree from the build, without modifying its active revision."""

from __future__ import annotations

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.movie.project import fingerprint, read_json

from .compiler import _json, build, copy_assets, load


def checkout(root: Path, out: Path, revision: str | None = None):
    if out.exists() or out.is_symlink():
        raise ValueError("choose a fresh recipe directory")
    if revision is None:
        data = load(root)
        revision = data["revision"]
    else:
        if not re.fullmatch("[0-9a-f]{64}", revision):
            raise ValueError("expected the full revision SHA-256")
        path = root / "revisions" / f"{revision}.json"
        if path.is_symlink() or path.resolve().parent != root.resolve() / "revisions":
            raise ValueError("invalid revision archive")
        data = read_json(path)
        if data.pop("revision") != revision or fingerprint(data) != revision:
            raise ValueError("changed archived revision")
    source = data["recipe"]
    inputs = root / "inputs" / fingerprint(source)
    if inputs.resolve() != root.resolve() / "inputs" / fingerprint(source):
        raise ValueError("linked input archive")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "source"
        stage.mkdir()
        copy_assets(source, inputs, stage)
        name = "world.json"
        while (stage / name).exists():
            name = "editable-" + name
        _json(stage / name, source)
        build(stage / name)
        if out.exists() or out.is_symlink():
            raise ValueError("recipe directory exists")
        stage.rename(out)
    return dict(revision=revision, recipe=str(out / name), release=False)
