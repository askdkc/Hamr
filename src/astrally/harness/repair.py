"""Closed-loop search over editable world parameters. Never modify rendered pixels."""

from __future__ import annotations

import json
import math
from fractions import Fraction
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from PIL import Image
from pydantic import ValidationError

from astrally.movie.project import fingerprint, read_json, sha256
from astrally.repair_policy import REPAIR_MISSES, reconstruction_brief, stop_for_reconstruction

from .comparison import THRESHOLD, MismatchError
from .contracts import World
from .motion import camera_sample


def diagnose(folder: Path) -> dict:
    """Locate residual energy, signed colour error and coherent screen translation."""

    def rgb(name):
        with Image.open(folder / name) as im:
            return np.asarray(im.convert("RGB"), dtype=float) / 255

    target, actual = rgb("original.png"), rgb("screenshot.png")
    error = target - actual
    weight = np.linalg.norm(error, axis=2)
    h, w = weight.shape
    mass = max(float(weight.sum()), 1e-12)
    center = [float(weight.sum(axis=i) @ np.arange(n) / mass) for i, n in enumerate((w, h))]
    # Phase correlation gives the displacement from the render to the reference.
    a, b = [np.fft.fft2(x.mean(axis=2) - x.mean()) for x in (target, actual)]
    cross = a * b.conj()
    response = np.fft.ifft2(cross / np.maximum(abs(cross), 1e-10)).real
    y, x = np.unravel_index(response.argmax(), response.shape)
    shift = [int(x if x <= w // 2 else x - w), int(y if y <= h // 2 else y - h)]
    if response[y, x] < 0.08:
        shift = [0, 0]
    luma = np.array([0.2126, 0.7152, 0.0722])
    ev = 2.2 * math.log2(((target @ luma).mean() + 0.005) / ((actual @ luma).mean() + 0.005))
    return dict(
        center_px=center,
        size=[w, h],
        shift_px=shift,
        exposure_delta=ev,
        rgb_delta=((error * weight[:, :, None]).sum(axis=(0, 1)) / mass).tolist(),
        coverage=float((weight > 0.04).mean()),
    )


def _projection(world, shot, frame, residual):
    """Rank visible model origins by distance to the residual on the camera plane."""
    camera = world.cameras[shot.camera]
    pose = camera_sample(camera.model_dump(), shot.start, shot.end, frame)
    eye = np.array(pose["position"])
    forward = np.array(pose["target"]) - eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0, 0, 1])
    if np.linalg.norm(right) < 1e-8:
        right = np.array([1.0, 0.0, 0.0])
    right /= np.linalg.norm(right)
    basis = np.stack([right, np.cross(forward, right)])
    size = np.array(residual["size"])
    focal = max(size) * pose["lens_mm"] / 36
    ranked = []
    for name in shot.models or world.models:
        model = world.models[name]
        v = np.array(model.position) + np.array(model.velocity_m_s) * frame / world.fps - eye
        depth = v @ forward
        if depth <= 0:
            continue
        xy = size / 2 + (basis @ v) * focal / depth
        distance = np.linalg.norm(xy - residual["center_px"])
        ranked.append((distance, name, depth))
    return sorted(ranked), basis / focal


def edits(world, frame, residual, scale):
    """Propose one layer at a time, with directional probes if the estimate misses."""
    shot = next(s for _, s in world.timeline() if s.start <= frame < s.end)
    ranked, basis = _projection(world, shot, frame, residual)
    shift = np.array(residual["shift_px"]) @ basis
    delta = np.array(residual["rgb_delta"])
    ev = residual["exposure_delta"]
    local = residual["coverage"] < 0.55

    def exposure(change):
        return ("finish", "exposure"), float(np.clip(world.finish.exposure + change, -32, 32))

    def tint(path, color):
        return path, np.clip(np.array(color) + delta * scale, 0, 1).tolist()

    if not local and abs(ev) > 0.01:
        yield exposure(np.clip(ev, -4, 4) * scale)
    if ranked and local:
        _, name, depth = ranked[0]
        model = world.models[name]
        if shift.any():
            yield ("models", name, "position"), (model.position + shift * depth * scale).tolist()
        material = world.materials.get(model.material)
        if material and material.color:
            yield tint(("materials", model.material, "color"), material.color)
    if local:
        yield exposure(np.clip(ev, -4, 4) * scale)
    if not local:
        yield tint(("sky",), world.sky)
    for sign in (1, -1):
        yield exposure(sign * scale)
    for name in shot.lights or world.lights:
        light = world.lights[name]
        yield tint(("lights", name, "color"), light.color)
        power = max(light.power, 0.01) * 2 ** (np.clip(ev, -4, 4) * scale)
        yield ("lights", name, "power"), float(min(power, 200000))
    camera = world.cameras[shot.camera]
    pose = camera_sample(camera.model_dump(), shot.start, shot.end, frame)
    use_end = frame - shot.start > shot.end - 1 - frame
    lens_key = "end_lens_mm" if use_end and camera.end_lens_mm is not None else "lens_mm"
    aim_key = "target_end" if use_end and camera.target_end is not None else "target"
    for sign in (1, -1):
        yield (
            ("cameras", shot.camera, lens_key),
            getattr(camera, lens_key) * (1 + sign * 0.08 * scale),
        )
        for axis in basis:
            distance = math.dist(pose["position"], pose["target"])
            step = axis * max(residual["size"]) * distance * 0.04 * sign * scale
            yield ("cameras", shot.camera, aim_key), (getattr(camera, aim_key) + step).tolist()
    for _, name, depth in ranked:
        model = world.models[name]
        path = ("models", name)
        mat = world.materials.get(model.material)
        if mat and mat.color:
            yield tint(("materials", model.material, "color"), mat.color)
        for sign in (1, -1):
            for axis in basis:
                step = axis * max(residual["size"]) * depth * 0.04 * sign * scale
                yield (*path, "position"), (model.position + step).tolist()
                if frame:
                    yield (
                        (*path, "velocity_m_s"),
                        (model.velocity_m_s + step * world.fps / frame).tolist(),
                    )
            yield (*path, "scale"), (np.array(model.scale) * (1 + sign * 0.1 * scale)).tolist()


def _single(world, best, seen):
    # Refine the step length and interleave wider probes on a plateau.
    for scale in (1, 0.5, 2, 0.25, 0.125, 0.0625, 0.03125):
        for path, value in edits(world, best["frame"], best["residual"], scale):
            data = world.model_dump(exclude_none=True)
            obj = data
            for key in path[:-1]:
                obj = obj[key]
            before = obj[path[-1]]
            if before == value:
                continue
            obj[path[-1]] = value
            try:
                candidate = World.model_validate(data)
            except ValidationError:
                continue
            if fingerprint(candidate.model_dump()) not in seen:
                yield candidate, dict(layer=list(path), before=before, after=value, scale=scale)


def _quality(world, report):
    """Order by completed comparisons, never by where the weakest frame moved."""
    scores = report["scores"]
    frame = round(Fraction(report["time_s"]) * world.fps)
    start = frame - report["worst_frame"]
    # The master is compared only after every individual shot passes. Studio
    # compares one still at a time, in increasing edit order within each shot.
    end = world.timeline()[-1][1].end
    master = report["step"] == "master" and len(scores) == end
    stage = end if master else start
    passing = [start + i for i, score in enumerate(scores) if score >= THRESHOLD]
    return dict(
        frame=frame,
        step=report["step"],
        passing_frames=passing,
        rank=[stage, min(scores), len(passing), float(np.mean(scores))],
    )


def _decision(best, attempt):
    if best is None:
        return "baseline", []
    if attempt["rank"][0] < best["rank"][0]:
        return "earlier_step", []
    if attempt["rank"][0] == best["rank"][0]:
        lost = sorted(set(best["passing_frames"]) - set(attempt["passing_frames"]))
        if lost:
            return "frame_regression", lost
    if attempt["rank"] > best["rank"]:
        return "improved", []
    return "no_improvement", []


def _save(path, data):
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out, indent=2, allow_nan=False)
    Path(out.name).replace(path)


def _revision(spec, row):
    name = row["file"]
    if Path(name).name != name:
        raise ValueError("Invalid repair revision path")
    path = spec.with_name(name)
    if path.is_symlink() or sha256(path) != row["sha256"]:
        raise ValueError(f"Repair revision changed: {path}")
    return path


def _stop(folder, original, state):
    best = state["best"]
    report = read_json(Path(best["report"]))
    if report["original_sha256"] != original.original_video.sha256:
        raise ValueError("Original changed in previous repair evidence")
    brief = reconstruction_brief(
        "Match the pinned original at the fixed edit times and pass visual review.",
        original_sha256=report["original_sha256"],
        fps=original.fps,
        step=best["step"],
        worst_edit_frame=best["frame"],
        required_ssim_per_frame=THRESHOLD,
        scores=report["scores"],
        protected_edit_frames=best["passing_frames"],
        lost_edit_frames=state["last"]["lost_frames"],
        residual=best["residual"],
    )
    stop_for_reconstruction(folder, brief)


def run(spec, folder, render, *, verify=False):
    """Resume the last unfinished trial. A rejected revision never becomes the base."""
    path = folder / "state.json"
    initial = sha256(spec)
    state = (
        read_json(path)
        if path.exists()
        else dict(trial=dict(file=spec.name, sha256=initial), attempts=0, best=None, seen=[])
    )
    original = World.model_validate(read_json(spec))
    # Older journals have no terminal marker. Recheck their pending (possibly
    # successful) trial and carry forward the known lower bound on misses.
    state.setdefault("misses", state.get("rejected", 0))
    seen = set(state["seen"])
    search = None
    while True:
        if sha256(spec) != initial:
            raise ValueError("World changed during automatic repair")
        trial = state["trial"]
        source = _revision(spec, trial)
        world = World.model_validate(read_json(source))
        if world.original_video != original.original_video or world.board != original.board:
            raise ValueError("Repair changed the original or board pin")
        world.original_video.resolve(spec.parent)
        if not verify and state.get("blocked"):
            _stop(folder, original, state)
        try:
            result = render(source)
        except MismatchError as failure:
            if verify:
                raise
            if sha256(source) != trial["sha256"] or sha256(spec) != initial:
                raise ValueError("World changed during comparison") from failure
            report = read_json(failure.path)
            if report["original_sha256"] != world.original_video.sha256:
                raise ValueError("Original changed during repair") from failure
            attempt = dict(
                **trial,
                **_quality(world, report),
                residual=diagnose(failure.path.parent),
                report=str(failure.path.absolute()),
            )
            seen.add(fingerprint(world.model_dump()))
            if state["best"] and "passing_frames" not in state["best"]:
                # Recover the protected frames from pre-upgrade journals once.
                prior = read_json(Path(state["best"]["report"]))
                if prior["original_sha256"] != original.original_video.sha256:
                    raise ValueError("Original changed in previous repair evidence") from failure
                state["best"].update(_quality(original, prior))
            decision, lost = _decision(state["best"], attempt)
            # Passing the entire current step opens a new comparison. A better
            # score within that step, or breaking an earlier step, is still a miss.
            if decision == "baseline" or attempt["rank"][0] > state["best"]["rank"][0]:
                state["misses"] = 0
            else:
                state["misses"] += 1
            if decision in ("baseline", "improved"):
                state["best"] = attempt
                state["rejected"] = 0
                search = None
            else:
                state["rejected"] = state.get("rejected", 0) + 1
            state["last"] = dict(decision=decision, lost_frames=lost, report=attempt["report"])
            best = state["best"]
            state["seen"] = sorted(seen)
            entry = dict(
                measurement=attempt,
                best=best["file"],
                decision=decision,
                lost_frames=lost,
                rejected=state["rejected"],
                misses=state["misses"],
            )
            if state["misses"] >= REPAIR_MISSES:
                state["blocked"] = True
                _save(failure.path.parent / "repair.json", dict(entry, next=None))
                _save(path, state)
                _stop(folder, original, state)
            if search is None:
                base = World.model_validate(read_json(_revision(spec, best)))
                search = _single(base, best, seen)
            candidate, change = next(search)
            with NamedTemporaryFile(
                mode="w", prefix="revision-", suffix=".json", dir=spec.parent, delete=False
            ) as out:
                out.write(candidate.model_dump_json(indent=2, exclude_none=True))
            revision = Path(out.name)
            state["trial"] = dict(
                file=revision.name, sha256=sha256(revision), parent=best["file"], edit=change
            )
            state["attempts"] += 1
            _save(failure.path.parent / "repair.json", dict(entry, next=state["trial"]))
            _save(path, state)
            continue
        if sha256(source) != trial["sha256"] or sha256(spec) != initial:
            raise ValueError("World changed during repair")
        if state["attempts"]:
            if not verify and state["misses"]:
                state["misses"] = 0
                _save(path, state)
            result["repair"] = dict(
                revision=str(source.absolute()),
                sha256=trial["sha256"],
                attempts=state["attempts"],
                journal=str(path.absolute()),
            )
        return result
