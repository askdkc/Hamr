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

from hamr.movie.project import fingerprint, read_json, sha256

from .comparison import MismatchError
from .contracts import World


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
    t = (frame - shot.start) / (shot.end - shot.start - 1)
    if camera.ease:
        t = t**3 * (10 + t * (6 * t - 15))

    def interp(a, b):
        return np.array(a) * (1 - t) + np.array(b or a) * t

    eye = interp(camera.position, camera.position_end)
    forward = interp(camera.target, camera.target_end) - eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0, 0, 1])
    if np.linalg.norm(right) < 1e-8:
        right = np.array([1.0, 0.0, 0.0])
    right /= np.linalg.norm(right)
    basis = np.stack([right, np.cross(forward, right)])
    size = np.array(residual["size"])
    focal = max(size) * camera.lens_mm / 36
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
        material = world.materials[model.material]
        if material.color:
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
    for sign in (1, -1):
        yield ("cameras", shot.camera, "lens_mm"), camera.lens_mm * (1 + sign * 0.08 * scale)
        for axis in basis:
            distance = math.dist(camera.position, camera.target)
            step = axis * max(residual["size"]) * distance * 0.04 * sign * scale
            yield ("cameras", shot.camera, "target"), (camera.target + step).tolist()
    for _, name, depth in ranked:
        model = world.models[name]
        path = ("models", name)
        mat = world.materials[model.material]
        if mat.color:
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


def proposals(world, best, seen):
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
    # A single parameter can be insufficient (e.g. framing and illumination).
    rng = np.random.default_rng(0)
    while True:
        scale = float(2 ** rng.uniform(-5, 1.5))
        options = list(edits(world, best["frame"], best["residual"], scale))
        data = world.model_dump(exclude_none=True)
        changes = []
        for index in rng.permutation(len(options)):
            path, value = options[index]
            if any(c["layer"][0] == path[0] for c in changes):
                continue
            obj = data
            for key in path[:-1]:
                obj = obj[key]
            before = obj[path[-1]]
            if before != value:
                changes.append(dict(layer=list(path), before=before, after=value))
                obj[path[-1]] = value
            if len(changes) == 2:
                break
        try:
            candidate = World.model_validate(data)
        except ValidationError:
            continue
        if fingerprint(candidate.model_dump()) not in seen:
            yield candidate, dict(combined=changes, scale=scale)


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
            frame = int(Fraction(report["time_s"]) * world.fps)
            index = next(i for i, (_, s) in enumerate(world.timeline()) if s.start <= frame < s.end)
            rank = [index, report["minimum"], float(np.mean(report["scores"]))]
            residual = diagnose(failure.path.parent)
            attempt = dict(
                **trial,
                rank=rank,
                frame=frame,
                residual=residual,
                report=str(failure.path.absolute()),
            )
            seen.add(fingerprint(world.model_dump()))
            if state["best"] is None or rank > state["best"]["rank"]:
                state["best"] = attempt
                search = None
            best = state["best"]
            if search is None:
                base = World.model_validate(read_json(_revision(spec, best)))
                search = proposals(base, best, seen)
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
            state["seen"] = sorted(seen)
            _save(
                failure.path.parent / "repair.json",
                dict(measurement=attempt, best=best["file"], next=state["trial"]),
            )
            _save(path, state)
            continue
        if sha256(source) != trial["sha256"] or sha256(spec) != initial:
            raise ValueError("World changed during repair")
        if state["attempts"]:
            result["repair"] = dict(
                revision=str(source.absolute()),
                sha256=trial["sha256"],
                attempts=state["attempts"],
                journal=str(path.absolute()),
            )
        return result
