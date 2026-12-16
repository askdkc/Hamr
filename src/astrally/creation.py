"""Plan component ownership and stage an editable Blender revision in one job."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from astrally.blender_bridge.runner import run_blender_script
from astrally.model import compile_model
from astrally.movie.project import Name, Record, Text, read_json, sha256

# The need for deformation or authored surfaces takes precedence over repetition.
REVIEWS = {
    "mechanical": "holes, edge radii and clearance",
    "architecture": "module scale, joints and alignment",
    "prop": "wall thickness, silhouette and grip",
    "accessory": "attachment, contact under motion and reflections",
    "vehicle": "curvature and highlight continuity",
    "character": "approved master, eight views, anatomy and deformation",
    "face": "profiles, expression extremes and lip sync",
    "hair": "roots, clumps, highlights and motion",
    "cloth": "silhouette, seams and penetration",
    "nature": "scale, distribution and parallax",
    "fx": "volume, temporal stability and occlusion",
    "rig": "bind pose, bends, contacts and playback",
    "shot": "lighting, camera, focus and cut continuity",
}
SOLIDS = {"mechanical", "architecture", "prop", "accessory"}
Metres = Annotated[float, Field(allow_inf_nan=False)]
Position = Annotated[list[Metres], Field(min_length=3, max_length=3)]
Extent = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Component(Record):
    kind: Text
    source: Text | None = None
    objects: list[Text] = Field(default_factory=list)
    positions_m: list[Position] = Field(default_factory=list)
    size_m: Annotated[list[Extent], Field(min_length=3, max_length=3)] | None = None
    tolerance_m: Extent = 0.0001

    @property
    def engine(self) -> str:
        return "Sculta" if self.kind in SOLIDS and not self.objects else "Blender"

    @model_validator(mode="after")
    def route(self) -> Component:
        if self.kind not in REVIEWS:
            raise ValueError(f"Choose a component kind from {', '.join(REVIEWS)}")
        if self.engine == "Blender":
            if (
                self.source
                or self.positions_m
                or self.size_m
                or "tolerance_m" in self.model_fields_set
            ):
                raise ValueError("Keep Blender components in the master and select their objects")
        elif self.source and Path(self.source).suffix.lower() != ".sculta":
            raise ValueError("Use .sculta for solids or name existing objects in the master")
        if len(set(map(tuple, self.positions_m))) != len(self.positions_m):
            raise ValueError("Duplicate placement of the same component")
        return self


class Creation(Record):
    version: Literal["astrally.creation/1"]
    master: Text | None = None
    parts: dict[Name, Component] = Field(min_length=1)


def plan(recipe: Creation) -> dict:
    report = {
        "finish": "Blender",
        "parts": {
            name: {
                "kind": part.kind,
                "geometry": part.engine,
                "review": REVIEWS[part.kind],
                "placements": len(part.positions_m) or 1,
            }
            for name, part in recipe.parts.items()
        },
    }
    surfaces = [
        name for name, part in recipe.parts.items() if part.kind not in {"rig", "shot", "fx"}
    ]
    if surfaces:
        report["surface_plan"] = {
            "parts": surfaces,
            "geometry": (
                "At closest framing, preserve silhouette, contact and deformation with a "
                "simple base mesh. Use subdivision where curvature needs it."
            ),
            "relief": (
                "Model visible relief or use true displacement. Reserve normal and bump "
                "maps for fine shading."
            ),
            "material": (
                "Keep base color free of cast shadows and reflections. Tune roughness, "
                "metallic and subsurface scattering to the approved material."
            ),
            "lighting": (
                "Compare neutral geometry and materials at fixed camera, time and exposure. "
                "Relight from left, right and rear. Check indirect light and shot playback "
                "at delivery resolution."
            ),
        }
    return report


def local(root: Path, name: str, suffix: str) -> Path:
    path = (root / name).resolve(strict=True)
    if (
        Path(name).is_absolute()
        or not path.is_relative_to(root.resolve())
        or not path.is_file()
        or path.suffix.lower() != suffix
    ):
        raise ValueError(f"Expected a local {suffix} file: {name}")
    return path


def check_solids(report: dict) -> None:
    parts = report["parts"]
    if not parts or report["boolean_approximate"] is not False:
        raise ValueError("Expected verified Sculta solids and exact booleans")
    for name, row in parts.items():
        if (
            row.get("watertight") is not True
            or row.get("consistent_winding") is not True
            or any(
                row.get(key) != 0
                for key in (
                    "non_manifold_edges",
                    "non_manifold_verts",
                    "boundary_edges",
                    "degenerate_faces",
                    "nan_verts",
                )
            )
            or row.get("signed_volume", 0) <= 0
        ):
            raise ValueError(f"Invalid Sculta solid: {name}")


def stage(recipe: Creation, root: Path, work: Path, timeout: int) -> tuple[dict, dict]:
    master = local(root, recipe.master, ".blend") if recipe.master else None
    job = {"master": str(master) if master else None, "parts": {}}
    stats = {}
    paths = {}
    for name, part in recipe.parts.items():
        if part.engine == "Blender":
            if not master or not part.objects:
                raise ValueError(f"{name}: select existing objects in a .blend master")
        else:
            if not part.source or not part.size_m:
                raise ValueError(f"{name}: supply source and expected XYZ size_m")
            paths[name] = local(root, part.source, ".sculta")
            patch = paths[name].with_suffix(".pbr.json")
            if patch.is_symlink():
                raise ValueError(f"{name}: use a local material patch")
            if paths[name].with_suffix(".transfer.glb").exists():
                raise ValueError(f"{name}: keep rig transfers in the Blender master")

    compiled = {}
    for name, part in recipe.parts.items():
        row = job["parts"][name] = part.model_dump()
        if name not in paths:
            continue
        source = paths[name]
        if source not in compiled:
            glb = work / f"{name}.glb"
            info = compile_model(source, glb, timeout=timeout)
            if info.get("transfer") or info["skins"] or info["animations"]:
                raise ValueError("Only static solids can be instanced")
            check_solids(info)
            compiled[source] = str(glb)
            stats[part.source] = {k: info[k] for k in ("sha256", "parts", "warnings")}
        row["glb"] = compiled[source]
    return job, stats


def assemble(recipe: Creation, root: Path, output: Path, blender: str | None, timeout: int) -> dict:
    start = time.perf_counter()
    if output.suffix.lower() != ".blend" or output.exists() or output.is_symlink():
        raise ValueError("Choose a fresh .blend output path")
    if timeout <= 0:
        raise ValueError("Expected a positive timeout")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Save beside the destination so relative library paths survive publication.
    draft = output.absolute().with_name(f".astrally-{uuid4().hex}.blend")
    with TemporaryDirectory() as folder:
        work = Path(folder)
        job, stats = stage(recipe, root, work, timeout)
        request = work / "job.json"
        audit = work / "audit.json"
        request.write_text(json.dumps(job))
        try:
            result = run_blender_script(
                Path(__file__).parent / "scripts/creation.py",
                [str(request), str(draft), str(audit)],
                blender_args=["--factory-startup", "--disable-autoexec"],
                blender_path=blender,
                timeout=timeout,
            )
            if not result.success or not audit.is_file():
                raise ValueError(
                    f"Blender staging failed: {(result.stdout + result.stderr)[-2400:]}"
                )
            saved = read_json(audit)
            digest = sha256(draft)
            os.link(draft, output)
        finally:
            draft.unlink(missing_ok=True)
    return dict(
        output_path=str(output),
        sha256=digest,
        solids=stats,
        reopened=saved,
        elapsed_s=time.perf_counter() - start,
        visual_review="pending",
    )


def command(args: argparse.Namespace) -> int:
    try:
        recipe = Creation.model_validate(read_json(args.recipe))
        report = plan(recipe)
        if args.out:
            report.update(
                assemble(
                    recipe, args.recipe.resolve().parent, args.out, args.blender_path, args.timeout
                )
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
        print(report.get("output_path") or json.dumps(report, indent=2))
    return 0


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "create-3d", help="Route parts or stage one editable Blender scene"
    )
    parser.add_argument("recipe", type=Path, help="astrally.creation/1 JSON")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--plan", action="store_true", help="List engines and checks without building"
    )
    mode.add_argument("-o", "--out", type=Path, help="New .blend staging revision")
    parser.add_argument("--blender-path")
    parser.add_argument("--timeout", type=int, default=600)
    parser.set_defaults(func=command)
