"""Assemble Sculta solids and authored glTF data without flattening a rig into a pose."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally import sculta
from astrally.blender_bridge.runner import run_blender_script
from astrally.export.scene_transfer import Glb
from astrally.movie.project import sha256


def convert(source: Path, target: Path, blender: str | None, timeout: int) -> None:
    result = run_blender_script(
        Path(__file__).parent / "scripts/model_transfer.py",
        [str(source.resolve()), str(target.resolve())],
        blender_args=["--factory-startup", "--disable-autoexec"],
        blender_path=blender,
        timeout=timeout,
    )
    if not result.success or not target.is_file():
        raise ValueError(f"Blender transfer failed: {(result.stderr or result.stdout)[-2000:]}")


def compile_model(
    source: Path,
    target: Path,
    *,
    transfer: Path | None = None,
    materials: Path | None = None,
    timeout: int = 120,
    blender: str | None = None,
) -> dict:
    """Compile into a fresh GLB or packed Blender scene, publishing only after validation."""
    source = source.resolve(strict=True)
    kind = source.suffix.lower()
    if kind not in {".glb", ".sculta", ".blend"} or target.suffix.lower() not in {
        ".glb",
        ".blend",
    }:
        raise ValueError("Expected .sculta, .glb or .blend input and .glb or .blend output")
    if target.exists() or target.is_symlink():
        raise ValueError(f"Choose a fresh output path: {target}")
    if transfer and kind != ".sculta":
        raise ValueError("--transfer requires a Sculta input")
    if timeout <= 0:
        raise ValueError("Expected a positive timeout")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp)
        glb = stage / "model.glb"
        report = {"source": str(source), "output_path": str(target)}
        if kind == ".sculta":
            executable = sculta.executable()
            if not executable:
                raise ValueError("Install sculta on PATH or set ASTRALLY_SCULTA")
            result = sculta.evaluate(executable, source.read_bytes(), glb, timeout)
            report.update(
                engine=executable,
                warnings=result.get("warnings", []),
                parts=result.get("parts", {}),
                boolean_approximate=result.get("boolean_approximate"),
            )
            companion = source.with_suffix(".transfer.glb")
            if transfer is None and companion.is_file():
                transfer = companion
        elif kind == ".blend":
            if target.suffix.lower() == ".blend":
                raise ValueError("Use .glb output to export a Blender scene")
            convert(source, glb, blender, timeout)
            report.update(engine="Blender")
        else:
            glb.write_bytes(source.read_bytes())
            report.update(engine="glTF")
        scene = Glb(glb.read_bytes())
        if transfer:
            donor = Glb(transfer.read_bytes())
            donor.update_geometry(scene)
            scene = donor
            report["transfer"] = str(transfer)
        maps = source.with_suffix(".pbr.json")
        if materials is None and maps.is_file():
            materials = maps
        if materials:
            scene.materials(materials)
            report["materials_file"] = str(materials)
        if transfer or materials:
            glb.write_bytes(scene.pack())
            scene = Glb(glb.read_bytes())
        for name in (
            "meshes",
            "materials",
            "textures",
            "images",
            "skins",
            "animations",
        ):
            report[name] = len(scene.doc.get(name, []))
        report["clips"] = [a.get("name", "") for a in scene.doc.get("animations", [])]
        saved = glb
        if target.suffix.lower() == ".blend":
            saved = stage / "model.blend"
            convert(glb, saved, blender, timeout)
        report["sha256"] = sha256(saved)
        os.link(saved, target)
        return report


def command(args: argparse.Namespace) -> int:
    try:
        if args.command == "build":
            if args.base or args.preset or args.format not in (None, "glb", "blend"):
                raise ValueError("Use a .sculta model alone with --format glb or blend")
            source = Path(args.spec)
            target = Path(args.out) / (source.stem + "." + (args.format or "glb"))
            if args.dry_run:
                if not source.is_file() or not sculta.executable():
                    raise ValueError("Missing Sculta input or executable")
                report = dict(engine=sculta.executable(), output_path=str(target), dry_run=True)
            else:
                report = compile_model(
                    source, target, timeout=args.timeout, blender=args.blender_path
                )
        else:
            report = compile_model(
                args.source,
                args.out,
                transfer=args.transfer,
                materials=args.materials,
                timeout=args.timeout,
                blender=args.blender_path,
            )
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        print(
            json.dumps(dict(success=False, error=str(exc))) if args.json else str(exc),
            file=sys.stderr,
        )
        return 2
    if args.json:
        print(json.dumps(dict(success=True, **report)))
    elif not args.quiet:
        print(report["output_path"])
    return 0


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "model", help="Build Sculta geometry or exchange GLB and Blender scenes"
    )
    parser.add_argument("source", type=Path, help="Sculta-Pipe, embedded GLB or Blender scene")
    parser.add_argument("-o", "--out", required=True, type=Path, help="New .glb or .blend")
    parser.add_argument(
        "--transfer", type=Path, help="Matching GLB with materials, skins and clips"
    )
    parser.add_argument("--materials", type=Path, help="glTF material patches with local textures")
    parser.add_argument("--blender-path")
    parser.add_argument("--timeout", type=int, default=600)
    parser.set_defaults(func=command)
