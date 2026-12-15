"""Bake one board-backed shot. Frame zero is local to the shot, never the edit."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, FiniteFloat, model_validator

from astrally.blender_bridge.runner import run_blender_script
from astrally.direct.shot import Asset, Recipe
from astrally.movie.project import Dimension, Name, Record, Sha, Text, read_json, sha256

from . import board, mechanism
from .eye_traces import verify_sources
from .fit import require_fit
from .inbetween import Track, sample_controls

CAMERA = {"x", "y", "z", "rx", "ry", "rz", "lens_mm", "focus_m"}


class Key(Record):
    frame: int
    values: list[FiniteFloat]
    velocity: list[FiniteFloat] | None = None
    hold: bool = False
    cue: Text | None = None


class Eye(Record):
    actor: Name
    trace: Text
    side: Literal["left", "right"]
    mesh: Text
    shape: Text


class Anchors(Record):
    foreground: Text
    subject: Text
    background: Text


class Motion(Record):
    version: Literal["astrally.motion/1"]
    board_sha256: Sha
    scene_sha256: Sha
    shot: Name
    edit_start: int = Field(default=0, ge=0)
    first_frame: int = Field(default=1, ge=1, le=100000)
    fps: int = Field(ge=1, le=60)
    frames: int = Field(ge=2, le=3600)
    width: Dimension
    height: Dimension
    camera: Text
    anchors: Anchors
    original_video: Asset | None = None
    subject_frames: list[int] = Field(default_factory=list)
    mechanism: Asset | None = None
    eyes: dict[Name, Eye] = Field(default_factory=dict)
    channels: list[Text] = Field(min_length=1, max_length=256)
    keys: list[Key] = Field(min_length=2)

    @model_validator(mode="after")
    def unique(self):
        if any(not 0 <= n < self.frames for n in self.subject_frames):
            raise ValueError("subject frame outside shot")
        if len(self.channels) != len(set(self.channels)):
            raise ValueError("duplicate motion channel")
        if len(set(self.anchors.model_dump().values())) != 3:
            raise ValueError("use three distinct depth anchors")
        if len({(e.mesh, e.shape) for e in self.eyes.values()}) != len(self.eyes):
            raise ValueError("duplicate blink control")
        if len({(e.actor, e.side) for e in self.eyes.values()}) != len(self.eyes):
            raise ValueError("duplicate actor eye")
        if any(len(k.values) != len(self.channels) for k in self.keys):
            raise ValueError("key width differs from channel count")
        return self

    def sample(self, rig):
        required = {f"blink.{k}" for k in self.eyes}
        if rig:
            if (rig.first_frame, rig.last_frame) != (
                self.first_frame,
                self.first_frame + self.frames - 1,
            ):
                raise ValueError("mechanism and shot frame ranges differ")
            if self.camera in rig.cameras.values():
                raise ValueError("keep moving and registered cameras separate")
            if len({j.child for j in rig.joints.values()}) != len(rig.joints):
                raise ValueError("duplicate driven joint child")
            required.update(f"joint.{k}" for k in rig.joints)
        if set(self.channels) - CAMERA != required:
            raise ValueError("expected exactly the declared joint and blink channels")
        track = Track(self.frames, [k.model_dump(exclude_none=True) for k in self.keys])
        matrix = sample_controls(track)
        for channel, values in zip(self.channels, matrix.T, strict=True):
            if channel.startswith("blink.") and (values.min() < 0 or values.max() > 1):
                raise ValueError(f"{channel}: blink outside [0,1]")
            if channel in {"focus_m", "lens_mm"} and values.min() <= 0:
                raise ValueError(f"{channel}: expected positive camera values")
            if channel.startswith("joint.") and values[0] != 0:
                raise ValueError(f"{channel}: start at rest")
        return [dict(zip(self.channels, row, strict=True)) for row in matrix.tolist()]


def _inputs(lock, args, plan):
    state = board.checked(lock)
    if not isinstance(state.board, board.TurnaroundBoard) or state.digest != plan.board_sha256:
        raise ValueError("expected the pinned version 3 board")
    scene = args.scene.resolve(strict=True)
    if scene.suffix != ".blend" or sha256(scene) != plan.scene_sha256:
        raise ValueError("expected the pinned rest .blend")
    if plan.original_video:
        plan.original_video.resolve(lock.parent)
    target = board._target(lock, plan.shot)
    fit = require_fit(state, lock.parent, scene)
    board.require_character_art(state.board)
    if plan.eyes and not args.evidence_root:
        raise ValueError("supply --evidence-root for eye controls")
    sources = verify_sources(args.evidence_root, [e.trace for e in plan.eyes.values()])
    for eye in plan.eyes.values():
        if eye.actor not in state.board.cast or sources[eye.trace]["side"] != eye.side:
            raise ValueError("eye actor or anatomical side does not match")
    rig = None
    if plan.mechanism:
        rig_path = plan.mechanism.resolve(args.plan.resolve().parent)
        rig = mechanism.Plan.model_validate(read_json(rig_path))
        panels = {p.id for p in state.board.panels if p.role == "detail"}
        if rig.board_sha256 != state.digest or not rig.cameras.keys() <= panels:
            raise ValueError("mechanism must use the same board and detail panels")
    elif args.previous:
        raise ValueError("--previous requires a mechanism")
    return scene, target, fit, sources, rig


def _worker(scene, out, phase):
    result = run_blender_script(
        Path(__file__).with_name("motion_blender.py"),
        blender_args=["--factory-startup", "--disable-autoexec", str(scene)],
        script_args=[str(out), phase],
        timeout=1800,
    )
    log = result.stdout + result.stderr
    (out / f"{phase}.log").write_text(log, encoding="utf-8")
    if not result.success:
        raise ValueError(f"Blender {phase} failed: {log[-1500:]}")


def _recipe(plan, target, out, root, scene_hash, report_hash):
    return Recipe.model_validate(
        dict(
            version="astrally.render/1",
            reference=target["shot"]["image"],
            origin="Board motion " + plan.shot,
            direction=target["shot"]["direction"],
            width=plan.width,
            height=plan.height,
            fps=plan.fps,
            pivot=[0, 0, 0],
            yaw=[0] * plan.frames,
            source=dict(
                kind="blend",
                first_frame=plan.first_frame,
                scene=dict(file=str((out / "motion.blend").relative_to(root)), sha256=scene_hash),
                motion=dict(file=str((out / "report.json").relative_to(root)), sha256=report_hash),
            ),
        )
    )


def bake(lock, args):
    plan = Motion.model_validate(read_json(args.plan))
    inputs = _inputs(lock, args, plan)
    scene, target, fit, sources, rig = inputs
    out = args.out.resolve()
    saved = out / "motion.blend"
    if args.recipe:
        if (
            args.recipe.parent.resolve() != lock.parent
            or args.recipe.exists()
            or args.recipe.is_symlink()
        ):
            raise ValueError("choose a fresh recipe beside the board")
        _recipe(plan, target, out, lock.parent, "0" * 64, "0" * 64)
    controls = plan.sample(rig)
    job = dict(
        plan=plan.model_dump(),
        shot=target["shot"],
        sampler_sha256=sha256(Path(__file__).with_name("curves.cpp")),
        controls=controls,
        joints=rig.model_dump()["joints"] if rig else {},
        eye_sources=sources,
        eye_panels={k: target["cast"][e.actor]["eye_shape"] for k, e in plan.eyes.items()},
        **fit,
    )
    out.mkdir(parents=True)
    board.write_once(out / "motion.json", job)
    _worker(scene, out, "bake")
    digest = sha256(saved)
    _worker(saved, out, "reopen")
    measured = read_json(out / "camera.json")
    if [r["frame"] for r in measured["frames"]] != list(
        range(plan.first_frame, plan.first_frame + plan.frames)
    ):
        raise ValueError("incomplete camera inspection")
    files = ["motion.json", "camera.json"]
    failures = []
    for n in sorted(set(plan.subject_frames)):
        row = measured["frames"][n]
        if not row["anchors"]["subject"]["in_frame"]:
            failures.append(dict(frame=row["frame"], issues=["subject anchor outside camera"]))
    if rig:
        info = mechanism.inspect(
            lock,
            plan.mechanism.resolve(args.plan.resolve().parent),
            saved,
            out / "mechanism",
            args.previous / "mechanism" if args.previous else None,
        )
        files.extend(["mechanism/report.json", "mechanism/measurements.json"])
        rows = read_json(out / "mechanism/measurements.json")["frames"]
        for row, control in zip(rows, controls, strict=True):
            issues = list(row["issues"])
            for key, value in row["joints"].items():
                tol = rig.tolerance_mm if value["unit"] == "mm" else rig.tolerance_deg
                if abs(value["travel"] - control["joint." + key]) > tol:
                    issues.append(key + ": missed sampled pose")
            if issues:
                failures.append(dict(frame=row["frame"], issues=issues))
        if info["scene_sha256"] != digest or (not failures and not info["mechanics_passed"]):
            raise ValueError("inconsistent mechanism evidence")
    if (
        Motion.model_validate(read_json(args.plan)) != plan
        or _inputs(lock, args, plan) != inputs
        or sha256(saved) != digest
        or read_json(out / "motion.json") != job
    ):
        raise ValueError("motion inputs or saved scene changed")
    report = dict(
        version="astrally.motion-report/1",
        board_sha256=plan.board_sha256,
        shot=plan.shot,
        scene_sha256=digest,
        edit_range=[plan.edit_start, plan.edit_start + plan.frames],
        outside_frame={
            role: [
                row["edit_frame"]
                for row in measured["frames"]
                if not row["anchors"][role]["in_frame"]
            ]
            for role in plan.anchors.model_dump()
        },
        passed=not failures,
        failures=sorted(failures, key=lambda row: row["frame"]),
        files={name: sha256(out / name) for name in files},
        art_approved=False,
        release=False,
    )
    board.write_once(out / "report.json", report)
    if args.recipe and report["passed"]:
        recipe = _recipe(plan, target, out, lock.parent, digest, sha256(out / "report.json"))
        board.write_once(args.recipe, recipe.model_dump())
    return {
        **report,
        "scene": str(saved),
        "report": str(out / "report.json"),
        "recipe": str(args.recipe) if args.recipe and report["passed"] else None,
    }
