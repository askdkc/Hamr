"""Finite moving contact patches in world metres. Kinematic grip, dynamic guide response."""

from typing import Annotated

import numpy as np
from pydantic import Field, FiniteFloat

from astrally.movie.project import Name, Record
from astrally.surface.hair_cloth import nearest

Point = Annotated[list[FiniteFloat], Field(min_length=3, max_length=3)]


class Pad(Record):
    joint: Name
    face: int = Field(ge=0)
    bary: Point
    radius_m: float = Field(gt=0, le=0.2, allow_inf_nan=False)
    offset_m: Point = [0.0, 0.0, 0.0]


class Grip(Record):
    start: int = Field(ge=0)
    end: int = Field(alias="endExclusive", gt=0)
    pads: list[Pad] = Field(min_length=3)
    tolerance_m: float = Field(gt=0, le=0.01, allow_inf_nan=False)


class Patch(Record):
    node: Name
    faces_m: list[Annotated[list[Point], Field(min_length=3, max_length=3)]] = Field(
        min_length=1, max_length=512
    )
    thickness_m: float = Field(default=0, ge=0, le=0.1, allow_inf_nan=False)
    grip: Grip | None = None


def validate_patches(scene):
    driven = {p.node for p in scene.patches if p.grip}
    if len(driven) != sum(p.grip is not None for p in scene.patches):
        raise ValueError("Only one grip per prop")
    for p in scene.patches:
        if p.node not in scene.nodes or any(
            nearest(np.zeros(3), *tri) is None for tri in np.array(p.faces_m)
        ):
            raise ValueError("Missing node or degenerate contact patch")
        g = p.grip
        if not g:
            continue
        if not scene.start <= g.start < g.end <= scene.end or any(
            n.parent == p.node for n in scene.nodes.values()
        ):
            raise ValueError("A held prop must be a leaf with a valid grip span")
        if len({pad.joint for pad in g.pads}) < 2:
            raise ValueError("Use distinct fingers for a grip")
        for pad in g.pads:
            if (
                pad.joint not in scene.nodes
                or pad.joint in driven
                or pad.face >= len(p.faces_m)
                or min(pad.bary) < 0
                or abs(sum(pad.bary) - 1) > 1e-8
            ):
                raise ValueError("Invalid finger or barycentric contact")


def grasp(patch, poses):
    local, world = [], []
    for pad in patch.grip.pads:
        face = np.array(patch.faces_m[pad.face])
        normal = np.cross(face[1] - face[0], face[2] - face[0])
        normal /= np.linalg.norm(normal)
        local.append(pad.bary @ face + (pad.radius_m + patch.thickness_m) * normal)
        world.append((poses[pad.joint] @ np.r_[pad.offset_m, 1.0])[:3])
    a, b = np.array(local), np.array(world)
    u, s, v = np.linalg.svd((a - a.mean(0)).T @ (b - b.mean(0)))
    if s[1] < 1e-12:
        raise ValueError("Grip needs three non-collinear pad anchors")
    rotation = v.T @ np.diag([1, 1, np.sign(np.linalg.det(v.T @ u.T))]) @ u.T
    pos = b.mean(0) - rotation @ a.mean(0)
    pose = poses[patch.node]
    pose[:3, :3], pose[:3, 3] = rotation, pos
    residual = np.linalg.norm(a @ rotation.T + pos - b, axis=1)
    faces = np.array(patch.faces_m) @ rotation.T + pos
    for i, pad in enumerate(patch.grip.pads):
        clearance = min(np.linalg.norm(nearest(b[i], *face)[1] - b[i]) for face in faces)
        residual[i] = max(residual[i], pad.radius_m + patch.thickness_m - clearance)
    if max(residual) > patch.grip.tolerance_m:
        raise ValueError(f"Grip residual {max(residual):.6g} m on {patch.node}")
    return residual.tolist()


def moving_faces(patches, poses):
    for p in patches:
        matrix = poses[p.node]
        yield np.array(p.faces_m) @ matrix[:3, :3].T + matrix[:3, 3]


def project_patches(patches, before, after, points, old, weights, radii, friction):
    from astrally.surface.hair_cloth import continuous_contact, friction_delta

    hits = 0
    correction = 0.0
    for patch, prior, current in zip(patches, before, after, strict=True):
        distance = np.broadcast_to(radii + patch.thickness_m, (len(points),))
        for f0, f1 in zip(prior, current, strict=True):
            lo, hi = np.minimum(f0, f1).min(0), np.maximum(f0, f1).max(0)
            active = np.all(
                (np.minimum(points, old) <= hi + distance[:, None])
                & (np.maximum(points, old) >= lo - distance[:, None]),
                axis=1,
            )
            for i in np.flatnonzero(active):
                result = continuous_contact(points[i], old[i], f1, f0, distance[i])
                if result is None:
                    continue
                bary, n, depth = result
                if weights[i] == 0:
                    raise ValueError("Pinned attachment intersects a collision patch")
                slide = points[i] - old[i] - bary @ (f1 - f0)
                points[i] += n * depth + friction_delta(slide, n, depth, friction)
                hits += 1
                correction = max(correction, depth)
    return hits, correction
