"""Continuous screen-space skeleton for a single registered character shot."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, FiniteFloat

from astrally.movie.project import Approved, Name, Record, Text

Point = Annotated[list[FiniteFloat], Field(min_length=2, max_length=2)]
Frame = Annotated[int, Field(ge=0, lt=1000000)]
Positive = Annotated[FiniteFloat, Field(gt=0)]


class Key(Record):
    frame: Frame
    value: FiniteFloat
    velocity: FiniteFloat | None = None  # units per second
    acceleration: FiniteFloat | None = None  # units per second squared
    curve: Literal["hermite", "c2"] = "hermite"


Track = FiniteFloat | Annotated[list[Key], Field(min_length=1)]


class Spring(Record):
    hz: Positive = Field(le=20)
    damping: Positive = Field(le=2)


class Reach(Record):
    child: Name
    x: Track
    y: Track
    bend: Literal["positive", "negative"]


class Skin(Record):
    child: Name
    radius: Positive


class Cel(Approved):
    frame: Frame
    pivot: Point
    z: int
    skin: Skin | None = None


class Bone(Record):
    name: Name
    parent: Name | None = None
    world_joint: Name | None = None
    offset: Point = Field(default_factory=lambda: [0.0, 0.0])
    length: Positive
    angle: Track = 0.0
    spring: Spring | None = None
    ik: Reach | None = None
    cels: list[Cel] = Field(default_factory=list)


class Exclusion(Record):
    end: Point | None = None
    bone: Name
    center: Point
    radius: Positive


class Clump(Approved):
    id: Name
    bone: Name
    parent: Name | None = None
    offset: Point
    z: int
    guide: list[Point] = Field(min_length=3, max_length=128)
    half_widths: list[Positive]
    wind_x: Track = 0.0
    wind_y: Track = 0.0
    gravity: FiniteFloat = 0.0
    damping: Positive = Field(default=9, le=200)
    stiffness: Positive = Field(default=380, le=10000)
    stretch_compliance: FiniteFloat = Field(default=1e-8, ge=0)
    bend_compliance: Positive = 0.001
    min_motion_px: FiniteFloat = Field(default=0, ge=0)
    repel: list[Name] = Field(default_factory=list)
    avoid: list[Exclusion] = Field(default_factory=list)


class Rig(Record):
    character: Text
    size: list[Annotated[int, Field(gt=0, le=16384)]] = Field(min_length=2, max_length=2)
    fps: int = Field(ge=24, le=120)
    start: Frame
    end: int = Field(alias="endExclusive", le=1000000)
    x: Track
    y: Track
    bones: list[Bone] = Field(min_length=1)
    breakdown_px: Positive
    hair: list[Clump] = Field(default_factory=list)


def _validate_keys(rig: Rig, keys: list[Key] | list[Cel]) -> None:
    frames = [k.frame for k in keys]
    if frames != sorted(set(frames)) or frames[0] < rig.start or frames[-1] >= rig.end:
        raise ValueError("Keys must be strictly increasing inside the shot")


def validate(rig: Rig) -> None:
    if rig.start >= rig.end or not (rig.hair or any(b.cels for b in rig.bones)):
        raise ValueError("Expected a nonempty shot with character artwork")
    bones: dict[str, Bone] = {}
    tracks = [rig.x, rig.y]
    for bone in rig.bones:
        if bone.name in bones or (bone.parent and bone.parent not in bones):
            raise ValueError(f"Expected unique bones in parent-first order: {bone.name}")
        if bone.world_joint and bone.parent:
            raise ValueError("Only independent bone roots accept world joints")
        bones[bone.name] = bone
        if bone.cels:
            _validate_keys(rig, bone.cels)
            if bone.cels[0].frame != rig.start:
                raise ValueError(f"Missing first cel: {bone.name}")
        tracks.append(bone.angle)
    for bone in rig.bones:
        for cel in bone.cels:
            if cel.skin:
                link = bones.get(cel.skin.child)
                if not link or link.parent != bone.name or any(link.offset):
                    raise ValueError(f"Skin needs a direct child at the tip: {bone.name}")
        if target := bone.ik:
            child = bones.get(target.child)
            if not child or child.parent != bone.name or any(child.offset) or child.ik:
                raise ValueError(f"IK needs a direct child at the tip: {bone.name}")
            if bone.spring or child.spring or bone.angle != 0 or child.angle != 0:
                raise ValueError(f"IK already controls both angles: {bone.name}")
            tracks.extend([target.x, target.y])
    clumps: dict[str, Clump] = {}
    for lock in rig.hair:
        if lock.id in clumps or lock.id in bones or lock.bone not in bones:
            raise ValueError(f"Expected unique clump ID and known anchor bone: {lock.id}")
        if lock.parent:
            parent = clumps.get(lock.parent)
            if not parent or parent.bone != lock.bone or len(parent.guide) != len(lock.guide):
                raise ValueError(
                    f"Expected earlier parent on same bone with matching stations: {lock.id}"
                )
        if len(lock.guide) != len(lock.half_widths) or any(
            math.dist(a, b) < 1e-5 for a, b in pairwise(lock.guide)
        ):
            raise ValueError(f"Invalid guide lengths or width profile: {lock.id}")
        if any(circle.bone not in bones for circle in lock.avoid):
            raise ValueError(f"Unknown exclusion bone: {lock.id}")
        if set(lock.repel) - clumps.keys() or len(set(lock.repel)) != len(lock.repel):
            raise ValueError("Repulsion requires distinct earlier clumps")
        tracks.extend([lock.wind_x, lock.wind_y])
        clumps[lock.id] = lock
    for track in tracks:
        if isinstance(track, list):
            _validate_keys(rig, track)
            validate_curve(track)


def validate_curve(keys: list[Key]) -> None:
    if len({k.curve for k in keys}) != 1:
        raise ValueError("Choose one curve per track")
    if keys[0].curve == "hermite" and any(k.acceleration is not None for k in keys):
        raise ValueError("Acceleration requires a c2 track")


def _tangent(keys: list[Key], i: int, fps: int) -> float:
    """Hermite slopes in units/frame. Ease at ends and avoid overshoot at extrema."""
    if (v := keys[i].velocity) is not None:
        return v / fps
    if i == 0 or i == len(keys) - 1:
        return 0.0
    a, b, c = keys[i - 1 : i + 2]
    left = (b.value - a.value) / (b.frame - a.frame)
    right = (c.value - b.value) / (c.frame - b.frame)
    return 2 * left * right / (left + right) if left * right > 0 else 0.0


def sample(track: Track, t: float, fps: int) -> float:
    if not isinstance(track, list):
        return track
    i = bisect_right(track, t, key=lambda k: k.frame)
    if i == 0 or i == len(track):
        return track[max(0, i - 1)].value
    a, b = track[i - 1 : i + 1]
    span = b.frame - a.frame
    u = (t - a.frame) / span
    if a.curve == "c2":
        # Quintic Hermite basis. Each knot shares velocity and acceleration
        # with both neighbours. A running stride can cross it at full speed.
        v0 = span * _tangent(track, i - 1, fps)
        v1 = span * _tangent(track, i, fps)
        a0 = (a.acceleration or 0) * (span / fps) ** 2
        a1 = (b.acceleration or 0) * (span / fps) ** 2
        delta = b.value - a.value
        c3 = 10 * delta - 6 * v0 - 4 * v1 - 1.5 * a0 + 0.5 * a1
        c4 = -15 * delta + 8 * v0 + 7 * v1 + 1.5 * a0 - a1
        c5 = 6 * delta - 3 * v0 - 3 * v1 - 0.5 * a0 + 0.5 * a1
        return a.value + u * (v0 + u * (0.5 * a0 + u * (c3 + u * (c4 + u * c5))))
    return (
        a.value
        + (b.value - a.value) * u * u * (3 - 2 * u)
        + span * u * (1 - u) * ((1 - u) * _tangent(track, i - 1, fps) - u * _tangent(track, i, fps))
    )


@dataclass(frozen=True)
class Segment:
    base: complex
    angle: float  # absolute radians
    tip: complex


def _reach(base: complex, goal: complex, a: float, b: float, bend: str) -> tuple[float, float]:
    delta = goal - base
    d = abs(delta)
    if d == 0 or d > a + b + 1e-7 or d < abs(a - b) - 1e-7:
        raise ValueError("Unreachable or singular IK target")
    cosine = (d * d - a * a - b * b) / (2 * a * b)
    elbow = math.acos(min(1.0, max(-1.0, cosine))) * (1 if bend == "positive" else -1)
    shoulder = math.atan2(delta.imag, delta.real) - math.atan2(
        b * math.sin(elbow), a + b * math.cos(elbow)
    )
    return shoulder, shoulder + elbow


@dataclass
class _Follower:
    angle: float
    speed: float = 0.0

    def step(self, target: float, spring: Spring, dt: float) -> float:
        # Follow the nearest turn, including at the atan2 seam of an IK chain.
        error = math.remainder(target - self.angle, math.tau)
        w = math.tau * spring.hz
        self.speed = (self.speed + dt * w * w * error) / (1 + 2 * dt * w * spring.damping)
        self.angle += self.speed * dt
        return self.angle


def ticks(
    rig: Rig, steps: int, project=None
) -> Iterator[tuple[int, dict[str, Segment], dict[str, float]]]:
    """Integrate from the shot start, with no history shared between takes."""
    validate(rig)
    lengths = {b.name: b.length for b in rig.bones}
    followers: dict[str, _Follower] = {}
    dt = 1 / (rig.fps * steps)
    for tick in range((rig.end - rig.start - 1) * steps + 1):
        t = rig.start + tick / steps
        root = complex(sample(rig.x, t, rig.fps), sample(rig.y, t, rig.fps))
        pose: dict[str, Segment] = {}
        angles: dict[str, float] = {}
        goals: dict[str, complex] = {}
        projected = project(t) if project else {}
        for bone in rig.bones:
            parent = pose[bone.parent] if bone.parent else Segment(root, 0.0, root)
            if bone.world_joint:
                if bone.world_joint not in projected:
                    raise ValueError(f"Missing world joint {bone.world_joint}")
                parent = Segment(root, 0.0, projected[bone.world_joint])
            base = parent.tip + complex(*bone.offset) * unit(parent.angle)
            if target := bone.ik:
                goal = complex(sample(target.x, t, rig.fps), sample(target.y, t, rig.fps))
                goals[target.child] = goal
                try:
                    angle, angles[target.child] = _reach(
                        base, goal, bone.length, lengths[target.child], target.bend
                    )
                except ValueError as exc:
                    raise ValueError(f"{exc}: {bone.name} at frame {t:g}") from exc
            elif bone.name in angles:
                angle = angles[bone.name]
            else:
                angle = parent.angle + math.radians(sample(bone.angle, t, rig.fps))
                if bone.spring:
                    follower = followers.setdefault(bone.name, _Follower(angle))
                    angle = follower.step(angle, bone.spring, dt)
            tip = base + unit(angle) * bone.length
            pose[bone.name] = Segment(base, angle, tip)
        yield tick, pose, {k: abs(pose[k].tip - v) for k, v in goals.items()}


def poses(rig: Rig, project=None) -> Iterator[tuple[int, dict[str, Segment], dict[str, float]]]:
    steps = math.ceil(240 / rig.fps) if any(b.spring for b in rig.bones) else 1
    for tick, pose, errors in ticks(rig, steps, project):
        if tick % steps == 0:
            yield rig.start + tick // steps, pose, errors


def unit(angle: float) -> complex:
    return complex(math.cos(angle), math.sin(angle))


def breakdowns(positions: list[list[complex]], anchors: set[int], limit: float) -> list[int]:
    """Subdivide at the worst joint deviation from linear spacing in *time*."""
    chosen = set(anchors)
    spans = list(pairwise(sorted(anchors)))
    while spans:
        a, b = spans.pop()
        worst = limit
        split = None
        for i in range(a + 1, b):
            u = (i - a) / (b - a)
            error = max(
                abs(p - (x + (y - x) * u))
                for x, y, p in zip(positions[a], positions[b], positions[i], strict=True)
            )
            if error > worst:
                worst, split = error, i
        if split is not None:
            chosen.add(split)
            spans.extend(((a, split), (split, b)))
    return sorted(chosen)
