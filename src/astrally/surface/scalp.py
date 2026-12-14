"""Interpolate guide triangles without crossing a part or moving a sampled root."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from astrally.movie.project import Record, sha256

from . import groom_ir as ir

Unit = Annotated[float, Field(ge=0, le=1)]
Index = Annotated[int, Field(ge=0, le=2**31 - 1)]
Triple = Annotated[list[Index], Field(min_length=3, max_length=3)]


class Root(Record):
    uv: list[Unit] = Field(min_length=2, max_length=2)
    part: Index
    density: Unit
    length: float = Field(gt=0, le=4)
    radius: float = Field(gt=0, le=4)
    melanin: Unit
    roughness: float = Field(ge=0.01, le=1)
    wetness: Unit
    flyaway: Unit
    flow: list[Annotated[float, Field(ge=-1, le=1)]] = Field(min_length=3, max_length=3)


class Scalp(Record):
    version: Literal["astrally.scalp/1"]
    roots: list[Root] = Field(min_length=3, max_length=4096)
    triangles: list[Triple] = Field(min_length=1, max_length=8192)
    tip_variation: Unit = 0
    tip_melanin: Unit
    tip_roughness: float = Field(ge=0.01, le=1)


FIELDS = (
    "scalp_u",
    "scalp_v",
    "part",
    "melanin",
    "roughness",
    "wetness",
    "flyaway",
    "triangle",
    "bary_a",
    "bary_b",
)


def _samples(ids, faces, density, seed):
    # Dirichlet(2,1,1) mixture gives exact linear density inside each triangle.
    weights = density[faces]
    choice = ir._mix(seed, ids) * weights.sum(axis=1)
    vertex = (choice[:, None] >= weights.cumsum(axis=1)).sum(axis=1)
    draws = np.stack([ir._mix(seed + j * 104729, ids) for j in range(1, 5)], axis=1)
    draws = -np.log(np.maximum(draws, 1e-12))
    coords = draws[:, :3].copy()
    coords[np.arange(len(ids)), vertex] += draws[:, 3]
    return coords / coords.sum(axis=1, keepdims=True)


def generate(profile, positions, spec, simulations, strands, phase=0):
    patch = Scalp.model_validate(spec)
    paths = np.asarray(positions, float)
    if (
        paths.ndim != 3
        or paths.shape[2] != 3
        or len(paths) != len(patch.roots)
        or not np.isfinite(paths).all()
        or abs(paths).max() > 1000
    ):
        raise ValueError("provide one finite guide in metres per scalp vertex")
    n, p = paths.shape[:2]
    ir._check_sizes(p, n, simulations, strands)
    if any(root.part > 2**24 - 1 for root in patch.roots):
        raise ValueError("part ID must be exactly representable in float32")
    if phase:
        raise ValueError("use guide dynamics for a mapped scalp, not demo phase")
    tri = np.asarray(patch.triangles)
    if tri.max() >= n or len(np.unique(np.sort(tri, axis=1), axis=0)) != len(tri):
        raise ValueError("missing root or duplicate scalp triangle")
    part = np.array([root.part for root in patch.roots])
    if np.any(np.ptp(part[tri], axis=1)):
        raise ValueError("a scalp triangle crosses the parting")
    a, b, c = paths[tri, 0].transpose(1, 0, 2)
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    if np.any(area < 1e-14):
        raise ValueError("degenerate scalp triangle")
    density = np.array([root.density for root in patch.roots])
    mass = area * density[tri].mean(axis=1)
    active = np.flatnonzero(mass)
    if not len(active) or simulations < len(active):
        raise ValueError("need positive density and at least one simulation guide per active face")
    seed = profile["seed"]
    sim_ids = np.arange(simulations, dtype=np.uint32)
    child_ids = np.arange(strands, dtype=np.uint32)

    # Cover every patch, then distribute additional simulation and child
    # roots by area * density. Sampling depends on ID, never final count.
    def select(ids, salt):
        cdf = mass.cumsum()
        return np.searchsorted(cdf, ir._mix(seed + salt, ids) * cdf[-1], side="right")

    sim_faces = select(sim_ids, 41)
    sim_faces[: len(active)] = active
    child_faces = select(child_ids, 79)
    child_faces[:simulations] = sim_faces
    order = np.argsort(sim_faces, kind="stable")
    counts = np.bincount(sim_faces, minlength=len(tri))
    starts = np.cumsum(counts) - counts
    ordinal = (ir._mix(seed + 11, child_ids) * counts[child_faces]).astype(int)
    parents = order[starts[child_faces] + ordinal].astype(np.uint32)
    parents[:simulations] = sim_ids
    t = np.linspace(0, 1, p)
    radius = profile["diameter_mm"] * 0.0005
    taper = radius * (
        profile["tip_radius_ratio"] + (1 - profile["tip_radius_ratio"]) * (1 - t) ** 0.65
    )
    attrs = np.asarray(
        [
            [*r.uv, r.length, r.radius, r.melanin, r.roughness, r.wetness, r.flyaway, *r.flow]
            for r in patch.roots
        ]
    )
    guides = np.empty((simulations, p, 4), dtype=np.float32)
    children = np.empty((strands, p, 4), dtype=np.float32)
    maps = np.empty((strands, len(FIELDS)), dtype=np.float32)
    sim_parent = np.empty(simulations, np.uint32)
    for target, ids, face_ids, salt in (
        (guides, sim_ids, sim_faces, 37),
        (children, child_ids, child_faces, 89),
    ):
        for start in range(0, len(ids), 4096):
            block = slice(start, start + 4096)
            index = ids[block]
            faces = tri[face_ids[block]]
            w = _samples(index, faces, density, seed + salt)
            value = np.einsum("ij,ijk->ik", w, attrs[faces])
            path = np.einsum("ij,ijkd->ikd", w, paths[faces])
            root = path[:, :1]
            shape = (path - root) * value[:, 2, None, None]
            length = np.linalg.norm(np.diff(shape, axis=1), axis=-1).sum(axis=1)
            shape += value[:, None, 8:] * (length[:, None] * t * (1 - t))[:, :, None]
            if target is guides:
                sim_parent[block] = faces[np.arange(len(index)), np.argmax(w, axis=1)]
            else:
                parent = guides[parents[block], :, :3].astype(float)
                fly = ir._mix(seed + 131, index) < value[:, 7]
                wet = value[:, 6]
                factor = np.where(fly, 0, profile["clump"] + (1 - profile["clump"]) * wet)
                shape += (parent - root - shape) * (factor[:, None] * t**1.5)[..., None]
                phase_angle = 2 * np.pi * ir._mix(seed + 23, index)
                amplitude = length * (0.015 * profile["frizz"] + 0.055 * fly) * (1 - wet)
                wave = phase_angle[:, None] + t * 13
                shape[..., 0] += amplitude[:, None] * t**2 * np.sin(wave)
                shape[..., 2] += amplitude[:, None] * t**2 * np.cos(wave)
                # Vary the free end while keeping the root and exit tangent.
                loss = patch.tip_variation * ir._mix(seed + 151, index)
                shape *= (1 - loss[:, None] * t**2)[..., None]
                maps[block] = np.column_stack(
                    (value[:, :2], part[faces[:, 0]], value[:, 4:7], fly, face_ids[block], w[:, :2])
                )
            target[block, :, :3] = root + shape
            target[block, :, 3] = taper * value[:, 3, None]
    packet = ir.Groom(
        ir._vec(paths, taper[:, None]),
        guides,
        children,
        np.arange(n, dtype=np.uint32),
        sim_ids,
        sim_parent,
        child_ids,
        parents,
    )
    return packet, maps, patch


def store(out, maps, patch):
    path = out / "roots.f32"
    with path.open("xb") as stream:
        maps.astype("<f4", copy=False).tofile(stream)
    return dict(
        file=path.name,
        sha256=sha256(path),
        fields=list(FIELDS),
        tip_melanin=patch.tip_melanin,
        tip_roughness=patch.tip_roughness,
        triangles=patch.triangles,
    )


def control(groom: Path, manifest):
    if "scalp" not in manifest:
        return None
    data = manifest["scalp"]
    path = groom / "roots.f32"
    if (
        data["file"] != path.name
        or data["fields"] != list(FIELDS)
        or path.stat().st_size != 4 * manifest["render_strands"] * len(FIELDS)
        or sha256(path) != data["sha256"]
    ):
        raise ValueError("scalp map digest or size mismatch")
    return dict(**data, path=str(path.resolve()))
