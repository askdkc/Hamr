"""Pack a local, self-contained inspector of the compiled world."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.direct.preview import RUNTIME, THREE
from astrally.movie.project import sha256

from .compiler import load

_MODULES = {
    "three.core.js": RUNTIME["build/three.core.js"],
    "three.tsl.js": "d8f3cdb8b85b799a5631bd9a8d77e185d88ce1eb1bb051f48b332728a5423e3f",
    "three.webgpu.js": "eafead3154ec06093f3108bddceab360f048a6fcebd7c085d5aae0ab5404bd25",
}


def _runtime(three: Path) -> str:
    imports = {}
    for name, expected in _MODULES.items():
        module = (three / "build" / name).read_bytes()
        if hashlib.sha256(module).hexdigest() != expected:
            raise ValueError(f"expected three@{THREE} module {name}")
        for dependency in _MODULES:
            module = module.replace(
                f"from './{dependency}'".encode(), f"from '{dependency}'".encode()
            )
        imports[name] = "data:text/javascript;base64," + base64.b64encode(module).decode()
    license_text = (three / "LICENSE").read_bytes()
    if hashlib.sha256(license_text).hexdigest() != RUNTIME["LICENSE"]:
        raise ValueError(f"expected three@{THREE} license")
    return (
        f'<!-- {license_text.decode()} -->\n<script type="importmap">'
        + json.dumps({"imports": imports})
        + "</script>"
    )


def export(root: Path, out: Path, three: Path, backend: str) -> dict:
    """Embed only pinned runtime and chunk bytes. Decode instance cells on demand."""
    if out.is_dir():
        out = out / "explorer.html"
    if out.suffix.lower() != ".html" or out.exists() or out.is_symlink():
        raise ValueError("expected a new .html file")
    if backend not in {"webgpu", "webgl"}:
        raise ValueError("expected webgpu or webgl")
    world = load(root)
    # A viewer carries scene data only. Keep board paths and user attestations local.
    for key in ("art", "archive", "recipe", "nodes", "physics", "lookup"):
        world.pop(key, None)
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf8")
    header, footer = template.split("<!-- world -->")
    header = header.replace("<!-- three -->", _runtime(three))
    # No recipe strings are ever interpolated into executable code or markup.
    settings = json.dumps([world, backend], separators=(",", ":"), allow_nan=False)
    settings = settings.replace("<", "\\u003c")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as directory:
        tmp = Path(directory) / "viewer.html"
        with tmp.open("wb") as stream:
            stream.write(header.encode())
            stream.write(
                f'<script id="world" type="application/json">{settings}</script>\n'.encode()
            )
            for i, chunk in enumerate(world["chunks"]):
                if world["prototypes"][chunk["prototype"]]["hidden"]:
                    continue
                path = (root / chunk["file"]).resolve(strict=True)
                if not path.is_relative_to(root.resolve()):
                    raise ValueError("chunk outside build")
                data = path.read_bytes()
                if (
                    len(data) != chunk["count"] * 32
                    or hashlib.sha256(data).hexdigest() != chunk["sha256"]
                ):
                    raise ValueError(f"changed instance chunk {path}")
                stream.write(f'<script id="cell{i}" type="application/octet-stream">'.encode())
                stream.write(base64.b64encode(data))
                stream.write(b"</script>\n")
            stream.write(footer.encode())
        os.link(tmp, out)
    return dict(
        preview=str(out),
        revision=world["revision"],
        requested_backend=backend,
        three=THREE,
        sha256=sha256(out),
        release=False,
    )
