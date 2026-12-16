"""Replay projections of selected 3D landmarks through the complete captured camera track."""

import math

import numpy as np

from .runtime import sample, wave
from .schooling import swim
from .spatial import instance


def _site(root, world, label):
    # The optional vertex suffix disambiguates a point on a large assembly.
    identifier, _, vertex = label.partition("@")
    key, _, index = identifier.rpartition("/")
    if key not in world["prototypes"] or not index.isdecimal():
        raise ValueError(f"expected generator/prototype/index[@vertex], got {label}")
    p = world["prototypes"][key]
    if vertex and (not vertex.isdecimal() or not 0 <= int(vertex) < len(p["vertices"])):
        raise ValueError(f"invalid vertex on {key}")
    _, rows = instance(root, world, identifier)
    return p, rows, int(vertex) if vertex else None


def _position(site, env, t):
    proto, rows, vertex = site
    row = sample(rows, proto, env, t)[0]
    if vertex is None:
        return row[:3].astype(float)
    local = np.asarray([proto["vertices"][vertex]], float)
    m = proto["motion"] or {}
    if m.get("beat_hz"):
        local = swim(local, m, t)
    if m.get("kind") == "wave":
        local = wave(local, m, t)
    x, y, z = local[0] * row[3]
    c, s = math.cos(row[4]), math.sin(row[4])
    return row[:3] + [x * c - y * s, x * s + y * c, z]


def track(root, world, frames, width, height, labels):
    if len(labels) > 32 or len(set(labels)) != len(labels):
        raise ValueError("choose up to 32 distinct landmarks")
    paths = {}
    for label in labels:
        site = _site(root, world, label)
        points = []
        for frame in frames:
            xyz = _position(site, world["environment"], frame["time"])
            x, y, z, w = np.asarray(frame["world_to_clip"]) @ np.r_[xyz, 1.0]
            pixel = [(1 + x / w) * width * 0.5, (1 - y / w) * height * 0.5] if w > 1e-6 else None
            points.append(
                dict(
                    name=frame["name"],
                    time=frame["time"],
                    world_m=xyz.tolist(),
                    depth_m=float(w),
                    pixel=pixel,
                    in_frustum=bool(w > 0 and max(abs(x), abs(y), abs(z)) <= w),
                )
            )
        paths[label] = points
    return paths
