"""Closed surfaces of revolution and swept profiles, in local metric coordinates."""

from __future__ import annotations

import math
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from astrally.direct.shot import Asset
from astrally.harness.contracts import RGB, Coordinate, Positive, Unit, Vec
from astrally.movie.project import Record

from .shapes import Mesh

Point = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]


class Site(Record):
    position: Vec
    yaw_degrees: Coordinate = 0
    scale: Positive = 1


class Object(Record):
    sites: list[Site] = Field(default=[Site(position=[0, 0, 0])], min_length=1, max_length=100000)
    color: RGB = [0.5, 0.5, 0.5]
    roughness: Unit = 0.42
    metal: Unit = 0
    transmission: Unit = 0
    emission: float = Field(default=0, ge=0, le=1000)
    smooth: bool = False


class Packet(Object):
    type: Literal["geometry.mesh"]
    source: Asset


def _side(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _crosses(a, b, c, d):
    for i in (0, 1):
        if max(a[i], b[i]) < min(c[i], d[i]) or max(c[i], d[i]) < min(a[i], b[i]):
            return False
    return _side(a, b, c) * _side(a, b, d) <= 0 and _side(c, d, a) * _side(c, d, b) <= 0


def _profile(points):
    """Normalize winding without mutating the recipe. Implicitly close the section."""
    n = len(points)
    if len(set(map(tuple, points))) != n:
        raise ValueError("profile vertices must be distinct; closure is automatic")
    for i, a in enumerate(points):
        b = points[(i + 1) % n]
        if abs(_side(points[i - 1], a, b)) < 1e-12:
            raise ValueError("degenerate profile corner")
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _crosses(a, b, points[j], points[(j + 1) % n]):
                raise ValueError("self-intersecting profile")
    area = sum(_side((0, 0), a, points[(i + 1) % n]) for i, a in enumerate(points))
    return points if area > 0 else points[::-1]


def _triangles(points):
    """Ear clipping for concave end caps. The input is a simple CCW polygon."""
    remaining = list(range(len(points)))
    while len(remaining) > 3:
        for i, b in enumerate(remaining):
            a, c = remaining[i - 1], remaining[(i + 1) % len(remaining)]
            if _side(points[a], points[b], points[c]) <= 1e-12:
                continue
            if any(
                all(
                    _side(points[u], points[v], points[k]) >= -1e-12
                    for u, v in ((a, b), (b, c), (c, a))
                )
                for k in remaining
                if k not in (a, b, c)
            ):
                continue
            yield [a, b, c]
            remaining.pop(i)
            break
        else:
            raise ValueError("cannot tessellate profile")
    yield remaining


class Lathe(Object):
    type: Literal["geometry.lathe"]
    profile_m: list[Point] = Field(min_length=3, max_length=128)
    segments: int = Field(default=64, ge=6, le=512)
    rounding: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def check(self):
        if len(self.profile_m) * 2**self.rounding * self.segments > 100000:
            raise ValueError("too many lathe vertices")
        profile = _profile(self.profile_m)
        if min(r for r, z in profile) < 0:
            raise ValueError("lathe radius cannot be negative")
        # An isolated zero radius would make two surfaces touch at a single vertex.
        poles = [i for i, (r, z) in enumerate(profile) if r == 0]
        if poles and (len(poles) != 2 or (poles[1] - poles[0]) not in (1, len(profile) - 1)):
            raise ValueError("close the lathe profile along the axis or keep a through-hole")
        return self


def _rounded(spec):
    profile = _profile(spec.profile_m)
    for _ in range(spec.rounding):
        # Convex combinations smooth the whole contour, except joined poles
        # where retaining the original axis points closes the base exactly.
        new = []
        for i, (r, z) in enumerate(profile):
            if r == 0:
                new.append([r, z])
            else:
                for j in (i - 1, (i + 1) % len(profile)):
                    other = profile[j]
                    new.append([0.75 * r + 0.25 * other[0], 0.75 * z + 0.25 * other[1]])
        profile = new
    return profile


def _revolve(profile, n):
    mesh = Mesh()
    rings = []
    for radius, z in profile:
        base = len(mesh.vertices)
        if radius == 0:
            mesh.vertices.append([0, 0, z])
            rings.append([base] * n)
        else:
            rings.append(list(range(base, base + n)))
            for i in range(n):
                angle = math.tau * i / n
                mesh.vertices.append([radius * math.cos(angle), radius * math.sin(angle), z])
    for j, upper in enumerate(rings):
        lower = rings[j - 1]
        for i in range(n):
            face = list(dict.fromkeys([lower[i - 1], lower[i], upper[i], upper[i - 1]]))
            if len(face) >= 3:
                mesh.faces.append(face)
    return mesh


def _unit(v):
    d = np.linalg.norm(v)
    if d < 1e-9:
        raise ValueError("coincident sweep points, reversal or parallel up vector")
    return v / d


class Sweep(Object):
    type: Literal["geometry.sweep"]
    profile_m: list[Point] = Field(min_length=3, max_length=128)
    points: list[Vec] = Field(min_length=2, max_length=2048)
    up: Vec = [0, 0, 1]

    @model_validator(mode="after")
    def check(self):
        _profile(self.profile_m)
        if len(self.points) * len(self.profile_m) > 100000:
            raise ValueError("too many sweep vertices")
        _frames(self)
        return self


def _frames(spec):
    # Transport an orthogonal frame with minimum twist along the path.
    points = np.asarray(spec.points, float)
    tangents = [_unit(v) for v in np.diff(points, axis=0)]
    u = _unit(np.cross(spec.up, tangents[0]))
    v = np.cross(tangents[0], u)
    profile = np.asarray(_profile(spec.profile_m))
    rings = []
    for i, origin in enumerate(points):
        a = tangents[max(i - 1, 0)]
        b = tangents[min(i, len(tangents) - 1)]
        axis = np.cross(a, b)
        cosine = float(a @ b)
        if cosine < -0.96:
            raise ValueError("sweep bend too sharp")
        # Intersect the parallel profile edges with the joint bisector plane.
        section = profile[:, :1] * u + profile[:, 1:] * v
        shift = -(section @ (a + b)) / (1 + cosine)
        ring = origin + section + shift[:, None] * a
        if i and np.any((ring - rings[-1]) @ a < 1e-8):
            raise ValueError("sweep section folds over at a bend")
        rings.append(ring)
        u = _unit(u + np.cross(axis, u) + np.cross(axis, np.cross(axis, u)) / (1 + cosine))
        v = np.cross(b, u)
    return rings


def surface(spec):
    if isinstance(spec, Lathe):
        return _revolve(_rounded(spec), spec.segments)
    rings = _frames(spec)
    mesh = Mesh()
    mesh.loft(rings)
    # Mesh.loft closes the ends with n-gons. Replace them with triangulated caps.
    n = len(spec.profile_m)
    end = (len(rings) - 1) * n
    mesh.faces = mesh.faces[1:-1]
    for triangle in _triangles(_profile(spec.profile_m)):
        mesh.faces.extend([triangle[::-1], [end + j for j in triangle]])
    return mesh


def packet_faces(vertices, faces):
    """Split planar concave faces in their dominant projection, retaining input winding."""
    coords = np.asarray(vertices, float)
    result = []
    for face in faces:
        xyz = coords[face]
        normal = np.cross(xyz, np.roll(xyz, -1, axis=0)).sum(axis=0)
        size = np.linalg.norm(normal)
        if size < 1e-12:
            raise ValueError("zero-area mesh face")
        if len(face) == 3:
            result.append(face)
            continue
        if np.max(np.abs((xyz - xyz[0]) @ normal)) > 1e-5 * size:
            raise ValueError("triangulate non-planar faces in the mesh source")
        plane = np.delete(xyz, np.argmax(np.abs(normal)), axis=1).tolist()
        ccw = _profile(plane)
        reverse = ccw is not plane
        indices = face[::-1] if reverse else face
        for triangle in _triangles(ccw):
            result.append([indices[k] for k in (triangle[::-1] if reverse else triangle)])
    return result


def generate(builder, spec, packet=None):
    colors = None
    lod = None
    if isinstance(spec, Packet):
        vertices = packet["vertices"]
        faces = packet_faces(vertices, packet["faces"])
        if "colors_srgb" in packet:
            rgb = np.asarray(packet["colors_srgb"], float) / 255
            colors = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    else:
        high = surface(spec)
        vertices, faces = high.geometry()
        if isinstance(spec, Lathe) and spec.segments >= 16:
            lod = _revolve(_rounded(spec), max(8, spec.segments // 3)).geometry()
            if not builder.detail:
                vertices, faces = lod
                lod = None
    builder.mesh(
        "shape",
        vertices,
        faces,
        spec.color,
        spec.roughness,
        spec.metal,
        emission=spec.emission,
        transmission=spec.transmission,
        smooth=spec.smooth,
        colors=colors,
        lod=lod,
    )
    for site in spec.sites:
        builder.place("shape", site.position, site.scale, math.radians(site.yaw_degrees))
