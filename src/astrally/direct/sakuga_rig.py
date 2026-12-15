"""Persistent 3D cage, pose/view deltas and registered contour controls."""

from __future__ import annotations

import math
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat

from astrally.movie.project import Name, Record, Sha, Text

from .pose import Frame, Point, Positive, Track, sample, validate_curve
from .world import project

Triple = Annotated[list[FiniteFloat], Field(min_length=3, max_length=3)]
Face = Annotated[list[int], Field(min_length=3, max_length=3)]


class Drawing(Record):
    frame: Frame
    parts: Text
    sha256: Sha
    absent: list[Name] = Field(default_factory=list)
    # Stable curve ID -> ordered, corresponding registration points in this drawing.
    contours: dict[Name, list[Point]] = Field(default_factory=dict)


class Vertex(Record):
    position_m: Triple
    weights: dict[Name, Positive] = Field(min_length=1)


class Follow(Record):
    root: Name
    particle: Name
    weight: FiniteFloat = Field(ge=0, le=1)


class Shape(Record):
    kind: Literal["pose", "view", "art"]
    joints: list[Name] = Field(default_factory=list)
    center_deg: FiniteFloat = 0
    radius_deg: Positive = 45
    strength: Track = 1.0
    exposure_ticks: int = Field(default=1, ge=1, le=120)
    delta_px: dict[Name, Point] = Field(min_length=1)


class Body(Record):
    path: Text
    sha256: Sha
    # Map drawing IDs onto the same lofts that drive the editable Blender asset.
    surfaces: dict[Name, Text] = Field(min_length=1)
    scale: Positive


class Limb(Record):
    chain: list[Name] = Field(min_length=3)
    parts: list[Name] = Field(min_length=1)
    blend_px: Positive
    select_by_angle: bool = False


class Stroke(Record):
    samples: int | None = Field(default=None, ge=3, le=512)
    closed: bool = False
    part: Name
    weight: Positive = 1
    # A positive line width requests fresh ink on this curve.
    width: FiniteFloat = Field(default=0, ge=0, le=64, multiple_of=0.5)
    rgb: list[Annotated[int, Field(ge=0, le=255)]] = Field(
        default=[0, 0, 0], min_length=3, max_length=3
    )


class Master(Record):
    character: Name
    world_sha256: Sha
    start: Frame
    end: Frame = Field(alias="endExclusive")
    joints: list[Name] = Field(min_length=3)
    faces: list[Face] = Field(min_length=1, max_length=1000000)
    body: Body | None = None
    material_pitch: int | None = Field(default=None, ge=4, le=64)
    limbs: list[Limb] = Field(default_factory=list)
    skin: dict[Name, Vertex] = Field(default_factory=dict)
    follow: dict[Name, Follow] = Field(default_factory=dict)
    shapes: dict[Name, Shape] = Field(default_factory=dict)
    drawings: list[Drawing] = Field(min_length=1)
    strokes: dict[Name, Stroke] = Field(default_factory=dict)
    fixed: list[Name] = Field(default_factory=list)
    # One registered texture chart by default. Split overlapping surfaces
    # into distinct charts while retaining shared vertex indices at seams.
    charts: dict[Name, list[Name]] = Field(default_factory=dict)
    face_charts: list[Name] = Field(default_factory=list)

    def validate_mesh(self):
        names = set(self.joints)
        faces = np.array(self.faces, dtype=np.int64)
        if (
            len(names) != len(self.joints)
            or faces.min() < 0
            or faces.max() >= len(names)
            or len(np.unique(faces)) != len(names)
            or len({tuple(sorted(f)) for f in self.faces}) != len(faces)
        ):
            raise ValueError("Invalid cage indices or duplicate vertices/faces")
        if (set(self.skin) | set(self.fixed) | set(self.follow)) - names:
            raise ValueError("Unknown cage control")
        if self.body and not self.material_pitch:
            raise ValueError("Body sections require a material mesh")
        if self.material_pitch and (self.charts or set(self.fixed) == names):
            raise ValueError("Material refinement needs one chart and active controls")
        for limb in self.limbs:
            if limb.select_by_angle and not self.body:
                raise ValueError("Angular binding requires a registered body")
            if (
                not self.material_pitch
                or set(limb.chain) - names
                or len(set(limb.chain)) != len(limb.chain)
            ):
                raise ValueError("Limb chains need distinct material controls")
        if (self.charts or self.face_charts) and (
            len(self.face_charts) != len(faces) or set(self.face_charts) != set(self.charts)
        ):
            raise ValueError("Assign every face to one known chart")
        for shape in self.shapes.values():
            if (
                len(shape.joints) != {"art": 0, "pose": 3, "view": 1}[shape.kind]
                or set(shape.delta_px) - names
            ):
                raise ValueError("Invalid corrective driver or delta")
            if isinstance(shape.strength, list):
                validate_curve(shape.strength)
                frames = [k.frame for k in shape.strength]
                if frames != sorted(set(frames)):
                    raise ValueError("Unordered correction keys")
        frames = [key.frame for key in self.drawings]
        if frames != sorted(set(frames)) or frames[0] > self.start or self.end <= self.start:
            raise ValueError("Unordered or uncovered drawing interval")
        for key in self.drawings:
            expected = {k for k, s in self.strokes.items() if s.part not in key.absent}
            if set(key.contours) != expected or any(len(v) < 2 for v in key.contours.values()):
                raise ValueError("Every visible stroke needs registered samples")
        return faces.astype(np.int32)


def _mul(a, b):
    return np.r_[
        a[0] * b[0] - a[1:] @ b[1:],
        a[0] * b[1:] + b[0] * a[1:] + np.cross(a[1:], b[1:]),
    ]


def _dual(current, rest):
    rotation = current[:, :3] @ rest[:, :3].T
    translation = current[:, 3] - rotation @ rest[:, 3]
    # Symmetric quaternion outer product, stable even for a half turn.
    m = rotation
    v = np.array([m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1]])
    table = np.empty((4, 4))
    table[0, 0] = 1 + np.trace(m)
    table[1:, 0] = table[0, 1:] = v
    table[1:, 1:] = m + m.T + np.eye(3) * (1 - np.trace(m))
    q = table[table.diagonal().argmax()]
    q /= np.linalg.norm(q)
    return np.stack((q, 0.5 * _mul(np.r_[0, translation], q)))


def skin(vertex, transforms):
    total = np.zeros((2, 4))
    ref = transforms[next(iter(vertex.weights))][0]
    for name, weight in vertex.weights.items():
        dq = transforms[name]
        total += dq * (-weight if ref @ dq[0] < 0 else weight)
    real, dual = total / np.linalg.norm(total[0])
    inverse = real * [1, -1, -1, -1]
    return _mul(_mul(real, np.r_[0, vertex.position_m]) + 2 * dual, inverse)[1:]


def _driver(shape, row, joints):
    if shape.kind == "pose":
        a, b, c = (np.array(joints[n][:2]) for n in shape.joints)
        u, v = b - a, c - b
        if min(np.linalg.norm(u), np.linalg.norm(v)) < 1e-7:
            raise ValueError("Degenerate corrective bend")
        angle = math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v))
    elif shape.kind == "view":
        frame = np.array(row["nodes"][shape.joints[0]])
        eye = frame[:, :3].T @ (row["camera"]["position"] - frame[:, 3])
        angle = math.degrees(math.atan2(eye[0], eye[2]))
    else:
        return 1.0
    u = max(0.0, 1 - abs(math.remainder(angle - shape.center_deg, 360)) / shape.radius_deg)
    return u * u * (3 - 2 * u)


def cage(master, row, rest, fps):
    actor = row["characters"][master.character]
    joints = actor["joints"]
    dq = {
        name: _dual(np.array(row["nodes"][name]), np.array(rest["nodes"][name]))
        for name in {n for vertex in master.skin.values() for n in vertex.weights}
    }
    result = []
    for name in master.joints:
        if name in master.skin:
            point = skin(master.skin[name], dq)
            result.append(project(point, np.array(row["projection"]), row["tick_120"]))
        else:
            result.append([*actor["drawing_px"][name], joints[name][2]])
    xyz = np.array(result, dtype=float)
    weights = {}
    for kind in ("pose", "view", "art"):
        for name, shape in master.shapes.items():
            if shape.kind != kind:
                continue
            tick = row["tick_120"]
            tick -= (tick - rest["tick_120"]) % shape.exposure_ticks
            strength = sample(shape.strength, tick * fps / 120, fps) * _driver(shape, row, joints)
            weights[name] = strength
            for vertex, delta in shape.delta_px.items():
                xyz[master.joints.index(vertex), :2] += strength * np.array(delta)
    return xyz, weights


def check_pose(pose, faces):
    if not np.isfinite(pose).all() or np.any(pose[:, 2] <= 0) or np.max(abs(pose)) > 1e8:
        raise ValueError("Invalid projected vertex")
    a, b, c = pose[faces, :2].transpose(1, 0, 2)
    area = np.linalg.det(np.stack((b - a, c - a), axis=1))
    if area.min() <= 1e-6:
        raise ValueError(f"Folded triangle {area.argmin()}")
    return float(area.min())


def register(points, bind, faces):
    """From image coordinates to persistent perspective-correct triangle weights."""
    triangles = bind[faces]
    matrix = np.concatenate((triangles[:, :, :2], np.ones((*faces.shape, 1))), axis=2)
    inverse = np.linalg.inv(matrix)
    rows = []
    for x, y in points:
        coeff = np.array([x, y, 1.0]) @ inverse
        k = coeff.min(axis=1).argmax()
        if coeff[k].min() < -1e-6:
            raise ValueError("Stroke outside the registered mesh")
        weights = coeff[k] / triangles[k, :, 2]
        row = np.zeros(len(bind))
        row[faces[k]] = weights / weights.sum()
        rows.append(row)
    return np.array(rows)


def correct(master, basis, points, targets):
    """Solve for free vertex deltas with landmark priors and edge regularisation."""
    xy = points[:, :2]
    free = [i for i, n in enumerate(master.joints) if n not in master.fixed]
    matrices, goals = [], []
    projected = {}
    for name, weights in basis.items():
        w = weights * points[:, 2]
        w /= w.sum(axis=1, keepdims=True)
        projected[name] = w
        if name in targets:
            scale = math.sqrt(master.strokes[name].weight / len(w))
            matrices.append(w[:, free] * scale)
            goals.append((targets[name] - w @ xy) * scale)
    if matrices and free:
        a, b = np.vstack(matrices), np.vstack(goals)
        edges = np.array(master.faces)[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
        lap = np.zeros((len(points), len(points)))
        i, j = edges.T
        for left, right in ((i, j), (j, i)):
            np.add.at(lap, (left, left), 1)
            np.add.at(lap, (left, right), -1)
        system = a.T @ a + 0.04 * lap[np.ix_(free, free)] + np.eye(len(free))
        xy[free] += np.linalg.solve(system, a.T @ b)
    curves = {name: w @ xy for name, w in projected.items()}
    errors = {
        name: float(np.linalg.norm(curves[name] - target, axis=1).mean())
        for name, target in targets.items()
    }
    return curves, errors
