"""Lock Astra-authored visual direction before producing an Astrally shot."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import Field

from astrally.direct.shot import Asset, Blend, Recipe
from astrally.docs.production import agent_context
from astrally.docs.scene import scene_skills
from astrally.movie.project import Name, Record, Sha, Text, fingerprint, read_json, sha256


class Panel(Record):
    id: Name
    role: Literal["shot", "character", "costume", "environment", "lighting", "detail"]
    image: Asset
    direction: Text
    preserve: list[Text] = Field(min_length=1)


class BoardBase(Record):
    author: Literal["Astra"]
    request: Text
    panels: list[Panel] = Field(min_length=1)

    def check(self, root: Path) -> None:
        if len({p.id for p in self.panels}) != len(self.panels):
            raise ValueError("duplicate panel id")
        if not any(p.role == "shot" for p in self.panels):
            raise ValueError("at least one shot panel is required")
        for panel in self.panels:
            inspect_still(panel.image, root, panel.id)


def inspect_still(
    asset: Asset, root: Path, name: str, *, seen: set | None = None
) -> tuple[int, int]:
    path = asset.resolve(root)
    with Image.open(path) as image:
        if (
            image.format not in {"PNG", "JPEG", "WEBP"}
            or getattr(image, "n_frames", 1) != 1
            or image.width * image.height > 24_000_000
        ):
            raise ValueError(f"{name}: expected a single PNG, JPEG or WebP still")
        image.load()
        size = image.size
        if seen is not None:
            # Disregard container metadata, compression and RGB under zero alpha.
            pixels = image.convert("RGBA").convert("RGBa")
            key = (size, hashlib.sha256(pixels.tobytes()).digest())
            if key in seen:
                raise ValueError(f"{name}: review needs distinct visible images")
            seen.add(key)
    if sha256(path) != asset.sha256:
        raise ValueError(f"{name}: image changed during validation")
    return size


class LegacyBoard(BoardBase):
    """Read existing locks without changing their fingerprint."""

    version: Literal["astrally.image-board/1"]
    panels: list[Panel] = Field(min_length=1, max_length=64)


class CharacterSheets(Record):
    """Panel IDs for five full-body views, a neutral body study and four close-ups."""

    front: Name
    front_three_quarter: Name
    side: Name
    back_three_quarter: Name
    back: Name
    body_base: Name
    hair_texture: Name
    eye_shape: Name
    nose_shape: Name
    mouth_shape: Name


# Azimuth is camera position around the subject from -Y towards +X.
TURNAROUND = {
    "front": 0,
    "front_right": 45,
    "right": 90,
    "back_right": 135,
    "back": 180,
    "back_left": -135,
    "left": -90,
    "front_left": -45,
}


class TurnaroundSheets(Record):
    """Eight full-length camera directions plus the body and feature studies."""

    front: Name
    front_right: Name
    right: Name
    back_right: Name
    back: Name
    back_left: Name
    left: Name
    front_left: Name
    body_base: Name
    hair_texture: Name
    eye_shape: Name
    nose_shape: Name
    mouth_shape: Name


class Board(BoardBase):
    version: Literal["astrally.image-board/2"]
    cast: dict[Name, CharacterSheets] = Field(
        description="List every character. Use {} only for a character-free production."
    )

    def check(self, root: Path) -> None:
        super().check(root)
        panels = {p.id: p for p in self.panels}
        used = {p.image.sha256 for p in self.panels if p.role == "shot"}
        for actor, sheets in self.cast.items():
            for view, panel_id in sheets.model_dump().items():
                panel = panels.get(panel_id)
                detail = view in {"hair_texture", "eye_shape", "nose_shape", "mouth_shape"}
                role = "detail" if detail else "character"
                if panel is None or panel.role != role:
                    raise ValueError(f"{actor}.{view} requires a {role} panel: {panel_id}")
                if panel.image.sha256 in used:
                    raise ValueError(f"{actor}.{view} requires a distinct image")
                used.add(panel.image.sha256)
        if not self.cast and any(p.role in {"character", "costume"} for p in self.panels):
            raise ValueError("character and costume panels require a cast")


class TurnaroundBoard(Board):
    version: Literal["astrally.image-board/3"]
    cast: dict[Name, TurnaroundSheets]
    quality: Asset | None = None
    character_art: dict[Name, Asset] | None = None

    def check(self, root: Path) -> None:
        super().check(root)
        if self.quality:
            from .quality import check_plan

            check_plan(self, root, self.quality.resolve(root))
        if self.character_art is not None:
            from .art import check_cast

            check_cast(self, root)


def require_character_art(board: BoardBase) -> None:
    """Keep legacy locks readable without issuing new unreviewed character approvals."""
    if isinstance(board, LegacyBoard):
        raise ValueError("new production needs an explicit cast declaration")
    if board.cast and (not isinstance(board, TurnaroundBoard) or not board.character_art):
        raise ValueError("character production requires a v3 board with character_art reviews")


class Lock(Record):
    board: TurnaroundBoard | Board | LegacyBoard = Field(discriminator="version")
    digest: Sha


def write_once(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def freeze(spec: Path, *, diagnostic: bool = False) -> Path:
    raw = read_json(spec)
    if raw.get("version") == "astrally.image-board/1":
        raise ValueError("new locks require a cast declaration and board version 2 or 3")
    schema = TurnaroundBoard if raw.get("version") == "astrally.image-board/3" else Board
    board = schema.model_validate(raw)
    board.check(spec.parent)
    if not diagnostic:
        require_character_art(board)
    lock = spec.with_name(spec.stem + ".lock.json")
    # Omit absent pins so existing board fingerprints remain stable.
    digest = fingerprint(board.model_dump(exclude_none=True))
    write_once(lock, Lock(board=board, digest=digest).model_dump(exclude_none=True))
    return lock


def checked(lock: Path) -> Lock:
    state = Lock.model_validate(read_json(lock))
    if fingerprint(state.board.model_dump(exclude_none=True)) != state.digest:
        raise ValueError("board contents do not match the locked digest")
    state.board.check(lock.parent)
    return state


def handoff(lock: Path, shot: str) -> dict:
    return {**shot_brief(lock, shot), "agent_context": agent_context()}


def shot_brief(lock: Path, shot: str) -> dict:
    target = _target(lock, shot)
    return {**target, "scene_skills": scene_skills({shot: target["shot"]["direction"]})}


def _target(lock: Path, shot: str) -> dict:
    result = _targets(lock, [shot])
    selected = result.pop("shots")
    return {**result, **selected[0]}


def shot_briefs(lock: Path, shots: list[str]) -> dict:
    """Check one lock once and share references and craft notes across the selection."""
    result = _targets(lock, shots)
    directions = {row["shot"]["id"]: row["shot"]["direction"] for row in result["shots"]}
    return {**result, "scene_skills": scene_skills(directions)}


def _targets(lock: Path, shots: list[str]) -> dict:
    if not shots or len(set(shots)) != len(shots):
        raise ValueError("Provide distinct shot IDs")
    state = checked(lock)
    board = state.board
    available = {p.id: p for p in board.panels if p.role == "shot"}
    selected = []
    for shot in shots:
        if shot not in available:
            raise ValueError(f"unknown shot panel: {shot}")
        panel = available[shot]
        selected.append(
            {
                "shot": panel.model_dump(),
                "reference_path": str(panel.image.resolve(lock.parent)),
            }
        )
    pins = {}
    if isinstance(board, TurnaroundBoard):
        if board.quality:
            pins["quality"] = board.quality.model_dump()
        if board.character_art:
            pins["character_art"] = board.model_dump(include={"character_art"})["character_art"]
    return {
        "board_sha256": state.digest,
        "request": board.request,
        "cast": board.model_dump(include={"cast"}).get("cast"),
        **pins,
        "shots": selected,
        "supporting_panels": [p.model_dump() for p in board.panels if p.role != "shot"],
        "art_approved": False,
    }


def check_recipe(recipe: Recipe, recipe_dir: Path, lock: Path, shot: str) -> dict:
    target = _target(lock, shot)
    if isinstance(recipe.source, Blend) and recipe.source.motion:
        proof = recipe.motion_evidence(recipe_dir)
        if proof["board_sha256"] != target["board_sha256"] or proof["shot"] != shot:
            raise ValueError("motion does not belong to this board shot")
    if recipe.reference.resolve(recipe_dir) != Path(target["reference_path"]):
        raise ValueError("shot reference must be the selected locked board panel")
    if recipe.reference.sha256 != target["shot"]["image"]["sha256"]:
        raise ValueError("shot reference digest differs from board")
    return target


def render(lock: Path, shot: str, recipe_path: Path, out: Path) -> dict:
    from astrally.direct import shot as producer

    from .fit import require_fit

    recipe = Recipe.model_validate(read_json(recipe_path))
    target = check_recipe(recipe, recipe_path.parent, lock, shot)
    state = checked(lock)
    fit = require_fit(state, lock.parent, recipe_path)
    require_character_art(state.board)
    result = producer.render(recipe_path, out, backend=None)
    job = read_json(out / "job.json")
    if Recipe.model_validate(job["recipe"]) != recipe:
        raise ValueError("authored recipe changed during board-backed render")
    if check_recipe(recipe, recipe_path.parent, lock, shot) != target:
        raise ValueError("board changed during rendering")
    if require_fit(checked(lock), lock.parent, recipe_path) != fit:
        raise ValueError("character fit changed during render")
    proof = {
        **fit,
        "board_sha256": target["board_sha256"],
        "panel": shot,
        "panel_sha256": recipe.reference.sha256,
        "render_receipt_sha256": result["receipt_sha256"],
        "art_approved": False,
    }
    write_once(out / "image-board.json", proof)
    return {**result, **proof}


def verify(lock: Path, shot: str, out: Path) -> dict:
    from astrally.direct import shot as producer

    from .fit import require_fit

    recipe, _ = producer.verify(out)
    recipe_path = Path(read_json(out / "job.json")["input"])
    target = check_recipe(recipe, recipe_path.parent, lock, shot)
    expected = {
        **require_fit(checked(lock), lock.parent, recipe_path),
        "board_sha256": target["board_sha256"],
        "panel": shot,
        "panel_sha256": recipe.reference.sha256,
        "render_receipt_sha256": sha256(out / "receipt.json"),
        "art_approved": False,
    }
    if read_json(out / "image-board.json") != expected:
        raise ValueError("board proof does not match current inputs and render")
    return expected


def register(sub: argparse._SubParsersAction) -> None:
    group = sub.add_parser("board", help="Lock Astra's image board before producing shots")
    ops = group.add_subparsers(dest="board_op", required=True)
    art = ops.add_parser("art-check", help="Validate master or sheet review evidence")
    art.set_defaults(func=main)
    art.add_argument("input", type=Path)
    audit = ops.add_parser("preflight", help="Check opposing artwork before fitting any mesh")
    audit.set_defaults(func=main)
    audit.add_argument("input", type=Path, help="Locked version 3 board")
    audit.add_argument("setup", type=Path, nargs="?", help="Cameras or assembly, omit to infer")
    audit.add_argument("out", type=Path, help="Fresh comparison directory")
    audit.add_argument("--target", type=float, help="Per-view silhouette IoU, default 0.90")
    model = ops.add_parser(
        "reconstruct", help="Estimate cameras and fit editable geometry to all views"
    )
    model.set_defaults(func=main)
    model.add_argument("input", type=Path)
    model.add_argument("setup", type=Path, nargs="?", help="Omit to estimate cameras from artwork")
    model.add_argument("out", type=Path)
    check = ops.add_parser(
        "turnaround", help="Re-render one shared mesh per character at eight angles"
    )
    check.set_defaults(func=main)
    check.add_argument("input", type=Path, help="Locked version 3 board")
    check.add_argument("assembly", type=Path, help="Reconstruction model.json")
    check.add_argument("out", type=Path, help="New comparison directory")
    motion = ops.add_parser("motion", help="Bake and reopen an editable Blender camera and rig")
    motion.set_defaults(func=main)
    motion.add_argument("input", type=Path, help="Locked v3 board")
    motion.add_argument("plan", type=Path, help="Motion plan with keyed controls")
    motion.add_argument("scene", type=Path, help="Trusted, packed rest .blend")
    motion.add_argument("out", type=Path, help="Fresh take directory")
    motion.add_argument("--previous", type=Path, help="Previous motion take for joint comparison")
    motion.add_argument("--evidence-root", type=Path, help="Local root for eye trace evidence")
    motion.add_argument("--recipe", type=Path, help="Write a new render recipe beside the board")
    mechanism = ops.add_parser(
        "mechanism", help="Inspect editable Blender parts, joint travel and registered details"
    )
    mechanism.set_defaults(func=main)
    mechanism.add_argument("input", type=Path, help="Locked version 3 board")
    mechanism.add_argument("plan", type=Path, help="Joint targets and detail cameras")
    mechanism.add_argument("scene", type=Path, help="Trusted self-contained .blend revision")
    mechanism.add_argument("out", type=Path, help="New inspection directory")
    mechanism.add_argument("--previous", type=Path, help="Compare against a prior inspection")
    fit = ops.add_parser("fit", help="Compare every cast panel with a registered CG capture")
    fit.set_defaults(func=main)
    fit.add_argument("input", type=Path, help="Locked cast board")
    fit.add_argument("source", type=Path, help="Revision file with adjacent <file>.fit/ captures")
    quality = ops.add_parser("quality", help="Measure per-view silhouettes, landmarks and RGB")
    quality.set_defaults(func=main)
    quality.add_argument("input", type=Path, help="Locked version 3 board")
    quality.add_argument("source", type=Path, help="Revision with adjacent <file>.fit/ captures")
    quality.add_argument("out", type=Path, help="Fresh diagnostic output directory")
    quality.add_argument("--plan", type=Path, help="Diagnostic only for boards without a plan")
    for command in (quality, fit):
        command.add_argument("--device", choices=["auto", "cpu", "metal"], default="auto")
    overlay = ops.add_parser("overlay", help="Compare transparent CG with registered artwork")
    overlay.set_defaults(func=main)
    overlay.add_argument("input", type=Path, help="Original still or board lock with --panel")
    overlay.add_argument("render", type=Path, help="Same-size transparent PNG")
    overlay.add_argument("out", type=Path, help="New review directory")
    overlay.add_argument("--panel", help="Select a shot or supporting panel from a board lock")
    overlay.add_argument("--previous", type=Path, help="Earlier overlay directory for this target")
    for name in ("schema", "lock", "handoff", "render", "verify"):
        op = ops.add_parser(name)
        op.set_defaults(func=main)
        if name == "schema":
            op.add_argument(
                "--for",
                dest="contract",
                choices=[
                    "board",
                    "master",
                    "sheet",
                    "motion",
                    "mechanism",
                    "quality",
                    "observations",
                ],
                default="board",
            )
        else:
            op.add_argument("input", type=Path)
        if name in ("handoff", "render", "verify"):
            op.add_argument("shot")
        if name == "render":
            op.add_argument("recipe", type=Path)
        if name in ("render", "verify"):
            op.add_argument("out", type=Path)


def main(args: argparse.Namespace) -> int:
    try:
        op = args.board_op
        if op == "schema":
            from .art import Master, Sheet
            from .mechanism import Plan
            from .motion import Motion
            from .quality import Observations
            from .quality import Plan as QualityPlan

            result = {
                "board": TurnaroundBoard,
                "master": Master,
                "sheet": Sheet,
                "mechanism": Plan,
                "motion": Motion,
                "quality": QualityPlan,
                "observations": Observations,
            }[args.contract].model_json_schema()
        else:
            path = args.input.resolve(strict=True)
            if op == "lock":
                result = {"lock": str(freeze(path))}
            elif op == "art-check":
                from .art import check_file

                result = check_file(path)
            elif op == "preflight":
                from .fit import INITIAL_TARGET
                from .preflight import preflight

                target = INITIAL_TARGET if args.target is None else args.target
                result = preflight(path, args.setup, args.out.absolute(), target)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 1 if result["conflicts"] or result["unmeasured"] else 0
            elif op == "reconstruct":
                from .reconstruct import reconstruct

                setup = args.setup.resolve(strict=True) if args.setup else None
                result = reconstruct(path, setup, args.out.absolute())
            elif op == "turnaround":
                from .turnaround import verify_turnaround

                result = verify_turnaround(
                    path, args.assembly.resolve(strict=True), args.out.absolute()
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["passed"] else 1
            elif op == "motion":
                from .motion import bake

                result = bake(path, args)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["passed"] else 1
            elif op == "mechanism":
                from .mechanism import inspect

                result = inspect(path, args.plan, args.scene, args.out.absolute(), args.previous)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["mechanics_passed"] else 1
            elif op == "quality":
                from .quality import review

                result = review(
                    path,
                    args.source.resolve(strict=True),
                    args.out.absolute(),
                    args.plan,
                    device=args.device,
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["passed"] else 1
            elif op == "fit":
                from .fit import measure

                result = measure(path, args.source.resolve(strict=True), device=args.device)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["exact"] and result.get("quality", {}).get("passed", True) else 1
            elif op == "overlay":
                from .overlay import compare

                result = compare(path, args.render, args.out, args.panel, args.previous)
            elif op == "handoff":
                result = handoff(path, args.shot)
            elif op == "verify":
                result = verify(path, args.shot, args.out.resolve(strict=True))
            else:
                result = render(
                    path, args.shot, args.recipe.resolve(strict=True), args.out.resolve()
                )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"astrally board: {exc}", file=sys.stderr)
        return 2
