"""Persistent, bone-local illustrated strips with screen-space XPBD constraints."""

from __future__ import annotations

import math
from collections.abc import Iterator
from itertools import pairwise

from .backends import Data
from .cel_mesh import _cross
from .pose import Clump, Rig, Segment, sample, ticks, unit


def _edges(points: list[complex], widths: list[float]) -> list[list[complex]]:
    edges = []
    for i, (p, width) in enumerate(zip(points, widths, strict=True)):
        tangent = points[min(i + 1, len(points) - 1)] - points[max(0, i - 1)]
        if abs(tangent) < 1e-8:
            raise ValueError("Collapsed guide, revise the bind curve or add a breakdown")
        normal = 1j * width * tangent / abs(tangent)
        edges.append([p - normal, p + normal])
    for (a, b), (c, d) in pairwise(edges):
        if min(_cross(c - a, b - a), _cross(b - d, c - d)) <= 1e-8:
            raise ValueError("Folded hair strip, adjust the width profile or guide curvature")
    return edges


def _attachment(pose: dict[str, Segment], bone: str, offset: list[float]) -> complex:
    anchor = pose[bone]
    return anchor.base + unit(anchor.angle) * complex(*offset)


def _nearest(p, a, b):
    axis = b - a
    t = ((p - a) * axis.conjugate()).real / max(1.0e-20, abs(axis) ** 2)
    return a + axis * max(0.0, min(1.0, t))


def _penetrates(a, b, r, dr, start, end):
    # The nearest point on a capsule is piecewise linear in the guide parameter.
    d = b - a
    axis = end - start
    speed = (d * axis.conjugate()).real
    cuts = [0.0, 1.0]
    if abs(speed) > 1e-12:
        for point in (start, end):
            t = ((point - a) * axis.conjugate()).real / speed
            if 0 < t < 1:
                cuts.append(t)
    for lo, hi in pairwise(sorted(set(cuts))):
        p = a + lo * d
        q = a + hi * d
        offset = p - _nearest(p, start, end)
        delta = q - _nearest(q, start, end) - offset
        radius = r + lo * dr - 1e-6
        change = dr * (hi - lo)
        denom = abs(delta) ** 2 - change**2
        candidates = [0.0, 1.0]
        if denom > 0:
            t = (radius * change - (offset * delta.conjugate()).real) / denom
            if 0 < t < 1:
                candidates.append(t)
        if any(abs(offset + t * delta) < radius + t * change for t in candidates):
            return True
    return False


class Guide:
    def __init__(self, lock: Clump, dt: float):
        self.lock = lock
        self.dt = dt
        bind = [complex(*p) for p in lock.guide]
        self.source = _edges(bind, lock.half_widths)
        self.rest = [p - bind[0] for p in bind]
        self.lengths = [abs(b - a) for a, b in pairwise(bind)]
        self.arc = sum(self.lengths)
        self.curvature = [
            a - 2 * b + c for a, b, c in zip(bind[:-2], bind[1:-1], bind[2:], strict=True)
        ]
        self.pos: list[complex] = []
        self.vel = [0j] * len(bind)
        self.decay = math.exp(-dt * lock.damping)
        self.stretch = lock.stretch_compliance / dt**2
        self.bend = lock.bend_compliance / dt**2
        self.errors: list[float] = []
        self.root_errors: list[float] = []
        self.tips: list[complex] = []

    def advance(
        self, pose: dict[str, Segment], t: float, fps: int, parent: Guide | None, neighbours=()
    ) -> None:
        lock = self.lock
        self.rot = unit(pose[lock.bone].angle)
        self.root = _attachment(pose, lock.bone, lock.offset)
        self.target = [self.root + self.rot * p for p in self.rest]
        if not self.pos:
            self.pos = self.target.copy()
        force = complex(sample(lock.wind_x, t, fps), sample(lock.wind_y, t, fps) + lock.gravity)
        old = self.pos
        p = [self.root]
        dt = self.dt
        for i in range(1, len(old)):
            u = i / (len(old) - 1)
            target = self.target[i]
            if parent:
                target += parent.pos[i] - parent.target[i]
            accel = force * u + (target - old[i]) * lock.stiffness * (2 - u)
            p.append(old[i] + dt * (self.vel[i] * self.decay + dt * accel))

        # Vector second differences preserve the signed rest bend in the head frame.
        # Multipliers accumulate across projections, then reset at the next substep.
        curvature = [c * self.rot for c in self.curvature]
        bends = [0j] * len(curvature)
        stretches = [0.0] * len(self.lengths)
        self.obstacles = [
            (
                _attachment(pose, c.bone, c.center),
                _attachment(pose, c.bone, c.end or c.center),
                c.radius,
                c.bone,
            )
            for c in lock.avoid
        ]
        for guide in neighbours:
            for i, (a, b) in enumerate(pairwise(guide.pos)):
                radius = max(guide.lock.half_widths[i : i + 2])
                self.obstacles.append((a, b, radius, guide.lock.id))
        for _ in range(8):
            for i, rest in enumerate(curvature):
                error = p[i] - 2 * p[i + 1] + p[i + 2] - rest
                delta = -(error + self.bend * bends[i]) / (5 + (i > 0) + self.bend)
                bends[i] += delta
                if i:
                    p[i] += delta
                p[i + 1] -= 2 * delta
                p[i + 2] += delta
            for i, length in enumerate(self.lengths):
                d = p[i + 1] - p[i]
                size = abs(d)
                if size < 1e-9 or not math.isfinite(size):
                    raise ValueError("Unstable guide, check acceleration and rest spacing")
                delta = (length - size - self.stretch * stretches[i]) / (1 + (i > 0) + self.stretch)
                stretches[i] += delta
                shift = d * (delta / size)
                if i:
                    p[i] -= shift
                p[i + 1] += shift
            for start, end, radius, _name in self.obstacles:
                for i in range(1, len(p)):
                    center = _nearest(p[i], start, end)
                    d = p[i] - center
                    limit = radius + lock.half_widths[i]
                    if abs(d) < limit:
                        p[i] = center + (d / abs(d) if d else self.rot) * limit
        self.vel = [(a - b) / dt for a, b in zip(p, old, strict=True)]
        self.pos = p

    def measure(self, pose: dict[str, Segment]) -> Data:
        lock = self.lock
        root_error = abs(self.pos[0] - _attachment(pose, lock.bone, lock.offset))
        if root_error > 1e-6:
            raise ValueError("Sliding root, inspect the attachment transform")
        for start, end, radius, name in self.obstacles:
            for i, (a, b) in enumerate(pairwise(self.pos)):
                r = radius + lock.half_widths[i]
                dr = lock.half_widths[i + 1] - lock.half_widths[i]
                if _penetrates(a, b, r, dr, start, end):
                    raise ValueError(
                        f"Penetration at {name}, refine collision stations or placement"
                    )
        arc = sum(abs(a - b) for a, b in pairwise(self.pos))
        error = abs(arc / self.arc - 1)
        if error > 0.03:
            raise ValueError(
                f"Arc length error {error:.2%} exceeds 3%, inspect stretch and contacts"
            )
        self.errors.append(error)
        self.root_errors.append(root_error)
        self.tips.append((self.pos[-1] - self.root) * self.rot.conjugate())
        dest = _edges(self.pos, lock.half_widths)
        self.columns = [a + b for a, b in zip(self.source, dest, strict=True)]
        return dict(
            points=[[p.real, p.imag] for p in self.pos], root_error_px=root_error, arc_error=error
        )

    def quality(self, start: int) -> Data:
        p95 = sorted(self.errors)[math.ceil(0.95 * len(self.errors)) - 1]
        peak = max(self.errors)
        frame = start + self.errors.index(peak)
        motion = max(abs(t - self.tips[0]) for t in self.tips)
        if p95 > 0.01:
            raise ValueError(
                f"{self.lock.id}: p95 arc error {p95:.2%} > 1%, check stretch near frame {frame}"
            )
        if motion < self.lock.min_motion_px:
            raise ValueError(f"{self.lock.id}: insufficient tip motion, inspect damping and wind")
        return dict(
            parent=self.lock.parent,
            bone=self.lock.bone,
            root_error_max_px=max(self.root_errors),
            arc_error_p95=p95,
            arc_error_max=peak,
            worst_frame=frame,
            tip_excursion_px=motion,
            collision_proxies=len(self.obstacles),
        )


class Dynamics:
    def __init__(self, rig: Rig, project=None):
        self.project = project
        self.rig = rig
        self.steps = math.ceil(240 / rig.fps)
        self.guides: dict[str, Guide] = {}
        for lock in rig.hair:
            try:
                self.guides[lock.id] = Guide(lock, 1 / (rig.fps * self.steps))
            except ValueError as exc:
                raise ValueError(f"{lock.id} at bind: {exc}") from exc

    def frames(self) -> Iterator[tuple[int, dict[str, Segment], dict[str, float], Data]]:
        rig = self.rig
        for tick, pose, errors in ticks(rig, self.steps, self.project):
            t = rig.start + tick / self.steps
            data: Data = {}
            # Settle parent and child together at the first pose, without advancing the edit.
            try:
                for _ in range(1 if tick else round(0.25 * self.steps * rig.fps)):
                    for guide in self.guides.values():
                        parent = self.guides.get(guide.lock.parent or "")
                        guide.advance(
                            pose, t, rig.fps, parent, [self.guides[n] for n in guide.lock.repel]
                        )
                if tick % self.steps == 0:
                    for guide in self.guides.values():
                        data[guide.lock.id] = guide.measure(pose)
            except ValueError as exc:
                raise ValueError(f"{guide.lock.id} at frame {t:g}: {exc}") from exc
            if tick % self.steps == 0:
                yield rig.start + tick // self.steps, pose, errors, data

    def quality(self) -> Data:
        return dict(
            hz=self.steps * self.rig.fps,
            iterations=8,
            clumps={name: g.quality(self.rig.start) for name, g in self.guides.items()},
        )
