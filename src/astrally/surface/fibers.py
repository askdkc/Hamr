"""Metre-scale curve primitives and an editable, UV-bound textile draft.

The construction plane is in mm. U runs along warp. Heights are measured
outward from the simulation surface. Convert to metres once at the boundary.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

TIERS = ("far", "mid", "near", "macro")
SAMPLES = (256, 512, 1024, 2048)
MAX_POINTS = 1_500_000


def shot_lod(widths, boundaries, hysteresis=0.12):
    """Track transitions for preview, lock the peak level for final shots."""
    if not (0 <= hysteresis < 0.5 and len(boundaries) == 3 and len(widths)):
        raise ValueError("need projected widths, three boundaries and hysteresis in [0, 0.5)")
    if not all(math.isfinite(x) and x > 0 for x in [*widths, *boundaries]):
        raise ValueError("nonpositive or nonfinite projected size")
    if not boundaries[0] < boundaries[1] < boundaries[2]:
        raise ValueError("expected increasing pixel thresholds")
    level = sum(widths[0] >= x for x in boundaries)
    trace = []
    for width in widths:
        while level < 3 and width >= boundaries[level] * (1 + hysteresis):
            level += 1
        while level and width < boundaries[level - 1] * (1 - hysteresis):
            level -= 1
        trace.append(TIERS[level])
    peak = sum(max(widths) >= x for x in boundaries)
    return {"preview": trace, "locked": TIERS[peak], "samples": SAMPLES[peak]}


def parameter(points):
    """Normalised arc length, including exact endpoints for irregular samples."""
    steps = np.linalg.norm(np.diff(points, axis=-2), axis=-1)
    if np.any(steps <= 0) or not np.isfinite(steps).all():
        raise ValueError("degenerate fibre segment")
    arc = np.cumsum(steps, axis=-1)
    return np.concatenate((np.zeros_like(arc[..., :1]), arc / arc[..., -1:]), axis=-1)


def warp_over(weave, row, col):
    if weave == "plain":
        return (row + col) % 2 == 0
    if weave == "twill":
        return (row - col) % 4 < 2
    if weave == "satin":
        return (col - 2 * row) % 5 != 0
    raise ValueError("unsupported weave")


@dataclass
class Batch:
    role: str
    uv: np.ndarray
    lift_m: np.ndarray
    radius_m: np.ndarray
    along: np.ndarray
    ids: np.ndarray


def _yarns(kind, axis, count, steps, pitch, diameter, height, twist, plies):
    # Yarn centres at (i + 1/2) * pitch. Sample the other system's
    # crossings exactly, with cosine easing on the path between them.
    subs = max(8, 2 * math.ceil(6 * abs(twist) * pitch[axis] / 1000))
    points = 1 + steps * subs
    if count * points * plies > MAX_POINTS:
        raise ValueError("yarn point budget exceeded, crop the UV region or lower the LOD")
    s = np.arange(points)[None, :] / subs
    index = np.arange(count)[:, None]
    x = s * pitch[axis]
    y = (index + 0.5) * pitch[1 - axis]
    if kind == "knit":
        # Each course is one continuous yarn, turning back at the loop heads.
        x = x - 0.36 * pitch[0] * np.sin(math.tau * s)
        y = y + 0.62 * pitch[1] * np.cos(math.tau * s)
        z = height * np.sin(math.tau * s)
    else:
        prev = np.floor(s - 0.5)
        blend = 0.5 - 0.5 * np.cos(math.pi * (s - 0.5 - prev))

        def level(k):
            over = warp_over(kind, index, k) if axis == 0 else ~warp_over(kind, k, index)
            return np.where(over, height, -height)

        z = level(prev) * (1 - blend) + level(prev + 1) * blend
    path = np.stack(np.broadcast_arrays(x, y, z), axis=-1)
    if axis:
        path = path[..., [1, 0, 2]]
    if plies == 1:
        return path, diameter / 2
    # Twist around a local perpendicular frame using actual curved arc length.
    tangent = np.gradient(path, axis=1)
    tangent /= np.linalg.norm(tangent, axis=-1, keepdims=True)
    side = np.cross([0, 0, 1], tangent)
    side /= np.linalg.norm(side, axis=-1, keepdims=True)
    up = np.cross(tangent, side)
    arc = np.linalg.norm(np.diff(path, axis=1, prepend=path[:, :1]), axis=-1).cumsum(1)
    phase = math.tau * arc[..., None] * (twist / 1000)
    radius = diameter / (2 + 2 / math.sin(math.pi / plies))
    paths = []
    for j in range(plies):
        a = phase + math.tau * j / plies
        paths.append(path + (diameter / 2 - radius) * (np.cos(a) * side + np.sin(a) * up))
    return np.concatenate(paths), radius


def _stitches(line, span):
    points = np.array(line["path_uv"]) * span
    length = np.linalg.norm(np.diff(points, axis=0), axis=-1)
    if np.any(length < 1e-6):
        raise ValueError("coincident stitch path knots")
    knots = np.r_[0, np.cumsum(length)]
    n = max(1, round(knots[-1] / line["pitch_mm"]))
    if n * 9 > MAX_POINTS:
        raise ValueError("stitch point budget exceeded")
    t = np.linspace(0, 1, 9)[None, :]
    i = np.arange(n)[:, None]
    style = line["style"]
    if style == "running":
        u = i + t * 0.76
    elif style == "backstitch":
        u = i + 1 - t
    else:
        u = i + t
    distance = u * knots[-1] / n
    xy = np.stack([np.interp(distance, knots, a) for a in points.T], axis=-1)
    if style == "zigzag":
        tangent = xy[:, -1:] - xy[:, :1]
        unit = tangent / np.maximum(np.linalg.norm(tangent, axis=-1, keepdims=True), 1e-9)
        xy += unit[..., ::-1] * [-1, 1] * ((0.5 - t) * (-1.0) ** i * line["width_mm"])[..., None]
    radius = line["diameter_mm"] / 2
    height = np.broadcast_to((2.2 * np.sin(math.pi * t) - 0.6) * radius, xy.shape[:2])
    return np.dstack((xy, height)), radius


def textile(job):
    """Generate bounded batches without tessellating curves to polygon tubes."""
    tier = job["lod"]
    panel = job["panel"]
    span = np.asarray(panel["span_mm"])
    p = job["properties"]
    kind = job["material"]["parameters"]["weave"]
    d = np.array([p["warp_diameter"], p["weft_diameter"]])
    pitch = np.array([p["weft_spacing"], p["warp_spacing"]])
    height = d.sum() / 4
    # Keep the substrate behind the yarns; stitches sit on their crowns.
    base = (2 * height + d.max()) if tier == "macro" else 0.0
    used = 0
    batches = []

    def append(role, path, radius, lift):
        nonlocal used
        n, m = path.shape[:2]
        used += n * m
        if used > MAX_POINTS:
            raise ValueError("total fibre point budget exceeded")
        uv = path[..., :2] / span
        if np.any((uv < -1e-8) | (uv > 1 + 1e-8)):
            raise ValueError(f"{role} leaves the panel UV domain")
        radii = np.broadcast_to(radius, (n, m))
        batches.append(
            Batch(
                role,
                uv.clip(0, 1),
                (path[..., 2] + lift) * 0.001,
                radii * 0.001,
                parameter(path),
                np.arange(n, dtype=np.int32),
            )
        )

    if tier in {"near", "macro"}:
        for index, line in enumerate(panel["stitches"]):
            curve, radius = _stitches(line, span)
            append(f"Stitch {index + 1}", curve, radius, base)
    if tier == "macro":
        origin = np.array(panel["region_uv"][:2]) * span
        edge = np.array(panel["region_uv"][2:]) * span
        margin = d.max() + (pitch if kind == "knit" else 0)
        # Register the weave to the whole pattern, including a cropped window.
        start = np.ceil((origin + margin) / pitch)
        repeat = {"plain": 2, "twill": 4, "satin": 5, "knit": 1}[kind]
        start = np.ceil(start / repeat) * repeat
        counts = np.floor((edge - margin) / pitch) - start
        if np.any(counts < 2):
            raise ValueError("UV region too small for this weave repeat and pitch")
        for axis, role in enumerate(("Warp", "Weft")):
            if axis and kind == "knit":
                break
            count, steps = int(counts[1 - axis]), int(counts[axis])
            twist = p[role.lower() + "_twist"] * panel["handedness"][axis]
            paths, radius = _yarns(
                kind, axis, count, steps, pitch, d[axis], height, twist, panel["plies"]
            )
            paths[..., :2] += start * pitch
            append("Loops" if kind == "knit" else role, paths, radius, base / 2)
        rng = np.random.default_rng(panel["seed"])
        n = round(np.prod(counts * pitch) * p["fuzz_density"] / 100)
        if n:
            if n * 5 + used > MAX_POINTS:
                raise ValueError("fuzz point budget exceeded")
            # Anchor fuzz directly to sampled plies, not a flat layer floating above them.
            yarn = batches[-1]
            rows = rng.integers(len(yarn.ids), size=n)
            cols = rng.integers(yarn.uv.shape[1], size=n)
            xy = yarn.uv[rows, cols] * span
            z = yarn.lift_m[rows, cols] * 1000
            t = np.linspace(0, 1, 5)
            angle = math.tau * rng.random((n, 1))
            length = p["fuzz_length"] * rng.uniform(0.45, 1, (n, 1))
            offset = np.stack((np.cos(angle), np.sin(angle)), axis=-1) * (length * t**2)[..., None]
            paths = np.dstack((xy[:, None] + 0.7 * offset, z[:, None] + length * t))
            valid = ((paths[..., :2] >= 0) & (paths[..., :2] <= span)).all(axis=(1, 2))
            if np.any(valid):
                append("Fuzz", paths[valid], p["fiber_diameter"] * 0.0005 * (1 - 0.9 * t), 0)
    return batches
