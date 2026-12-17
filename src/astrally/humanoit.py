"""Bring an authored Humanoit export into the editable Blender workflow."""

import argparse
import json
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory

from astrally.blender_bridge.runner import run_blender_script
from astrally.movie.project import sha256

_SCRIPTS = Path(__file__).parent / "scripts"
_MAX_GLB = 512 << 20
_MAX_JSON = 16 << 20


def _read_glb(source: Path) -> dict:
    size = source.stat().st_size
    if not 20 <= size <= _MAX_GLB:
        raise ValueError("Expected a GLB file no larger than 512 MiB")
    with source.open("rb") as stream:
        magic, version, length, json_size, chunk = struct.unpack("<4sIII4s", stream.read(20))
        if (magic, version, chunk) != (b"glTF", 2, b"JSON"):
            raise ValueError("Expected a GLB 2.0 header and JSON chunk")
        if length != size or not 0 < json_size <= min(_MAX_JSON, size - 20) or json_size % 4:
            raise ValueError("Invalid GLB length or JSON chunk")
        raw = json.loads(stream.read(json_size))
    if not isinstance(raw, dict):
        raise ValueError("Expected a glTF JSON object")
    for table in ("buffers", "images"):
        records = raw.get(table, [])
        if not isinstance(records, list) or any(
            not isinstance(x, dict) or "uri" in x or
            (table == "images" and type(x.get("bufferView")) is not int) for x in records
        ):
            raise ValueError("Use a self-contained GLB with all buffers and images embedded")
    return raw


def _source_record(source: Path, metadata: dict, digest: str) -> dict:
    nodes = metadata.get("nodes")
    assets = metadata.get("asset")
    if not isinstance(assets, dict) or not isinstance(nodes, list) or not (
        isinstance(metadata.get("skins"), list) and metadata["skins"]
    ) or not any(isinstance(x, dict) and "mesh" in x and "skin" in x for x in nodes):
        raise ValueError("Expected a skinned rigged-model or animation-rig GLB, not a static export")
    neutral = any(
        isinstance(extra, dict) and extra.get("bind") == "A" and extra.get("units") == "metres"
        for n in nodes if isinstance(n, dict) and isinstance(n.get("extras"), dict)
        for extra in [n["extras"].get("ultrahuman")]
    )
    return {
        "file": source.name, "sha256": digest,
        "copyright": assets.get("copyright"),
        "export_hint": "declared-a-pose" if neutral else "pose-unspecified",
    }


def _blender(script: str, *paths: Path | str) -> None:
    result = run_blender_script(
        _SCRIPTS / script,
        script_args=list(map(str, paths)),
        blender_args=["--factory-startup", "--disable-autoexec"],
        timeout=120,
    )
    if not result.success:
        evidence = "\n".join(v.strip() for v in (result.stdout, result.stderr) if v.strip())
        raise ValueError(evidence[-3500:] or f"Blender exited {result.exit_code}")


def build(source: Path, out: Path, body: str) -> dict:
    """Preflight an embedded GLB, then prove articulation in a reopened copy."""
    if source.is_symlink() or source.suffix.lower() != ".glb" or not source.is_file():
        raise ValueError("Use a local Humanoit .glb file, not a link, .obj, or .humanoit project")
    source, out = source.absolute(), out.absolute()
    if out.exists() or out.is_symlink():
        raise FileExistsError("Output already exists; choose a new folder")
    metadata = _read_glb(source)
    src = _source_record(source, metadata, sha256(source))
    with TemporaryDirectory(prefix="astrally-humanoit-") as tmp:
        work = Path(tmp)
        pinned, blend, probe = (work / name for name in ("source.glb", "character.blend", "probe.json"))
        shutil.copyfile(source, pinned)
        if sha256(pinned) != src["sha256"] or _read_glb(pinned) != metadata:
            raise ValueError("Source changed during preflight")
        _blender("model_transfer.py", pinned, blend)
        digest = sha256(blend)
        _blender("humanoit_hands.py", blend, body, probe)
        if sha256(blend) != digest or sha256(source) != src["sha256"]:
            raise ValueError("Source or editable scene changed during verification")
        report = {
            "version": "astrally.humanoit-handoff/1", "source": src,
            "blend": "character.blend", "blend_sha256": digest,
            "artwork_review": "pending", "grip_review": "pending", "release": False,
            **json.loads(probe.read_text(encoding="utf-8")),
        }
        # mkdir is exclusive; never replace a user directory or publish a failed review.
        out.mkdir()
        try:
            shutil.copyfile(blend, out / report["blend"])
            (out / "receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError:
            for name in (report["blend"], "receipt.json"):
                (out / name).unlink(missing_ok=True)
            out.rmdir()
            raise
    return report


def _command(args: argparse.Namespace) -> int:
    try:
        report = build(args.source, args.out, args.body)
    except (OSError, ValueError) as exc:
        print(f"astrally humanoit: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("humanoit", help="Import a Humanoit GLB and check both hand rigs")
    parser.add_argument("source", type=Path, help="Embedded Rigged model or Animation rig GLB")
    parser.add_argument("out", type=Path, help="New directory for character.blend and receipt.json")
    parser.add_argument("--body", default="Fitted body", help="Exact imported body mesh name")
    parser.set_defaults(func=_command)
