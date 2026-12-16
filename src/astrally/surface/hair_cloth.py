"""Opt-in shared hair/cloth contact study in SI units, with immutable groom lineage."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import subprocess
import sys
from collections import defaultdict
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from astrally.movie.project import read_json, sha256

from . import groom_ir
from .hair_cloth_backstop import PIN_TOLERANCE, read_backstop

MODES = ("two-way", "hair-only", "off")
HEADER = "astrally.hair-cloth/1"
EPS = 1e-11


def check(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Cloth:
    vertices: np.ndarray  # metres, right/up/toward
    triangles: np.ndarray
    pinned: np.ndarray
    thickness: float
    inverse_mass: np.ndarray


def cloth_data(data) -> Cloth:
    check(data.get("version") == "astrally.contact-cloth/1", "unsupported cloth schema")
    x = np.asarray(data["vertices_m"], dtype=np.float64)
    t = np.asarray(data["triangles"])
    pins = np.asarray(data["pins"])
    check(
        x.ndim == 2
        and x.shape[1] == 3
        and 3 <= len(x) <= 512
        and np.isfinite(x).all()
        and np.max(np.abs(x)) <= 10,
        "invalid cloth vertices",
    )
    check(
        t.ndim == 2
        and t.shape[1] == 3
        and 1 <= len(t) <= 900
        and t.dtype.kind in "iu"
        and t.min() >= 0
        and t.max() < len(x),
        "invalid cloth triangles",
    )
    check(
        pins.ndim == 1
        and len(pins) >= 1
        and pins.dtype.kind in "iu"
        and pins.min() >= 0
        and pins.max() < len(x)
        and len(np.unique(pins)) == len(pins),
        "cloth requires unique anchor vertex indices",
    )
    orderless = np.sort(t, axis=1)
    check(len(np.unique(orderless, axis=0)) == len(t), "duplicate cloth face")
    a, b, c = np.moveaxis(x[t], 1, 0)
    check(np.all(np.linalg.norm(np.cross(b - a, c - a), axis=1) > EPS), "degenerate cloth triangle")
    check(np.array_equal(np.unique(t), np.arange(len(x))), "orphan cloth vertex")
    adjacency = defaultdict(set)
    for a, b, c in t.tolist():
        for p, q in ((a, b), (a, c), (b, c)):
            adjacency[p].add(q)
            adjacency[q].add(p)
    seen = set(pins.tolist())
    queue = list(seen)
    for k in queue:
        for j in adjacency[k]:
            if j not in seen:
                seen.add(j)
                queue.append(j)
    check(len(seen) == len(x), "each cloth component requires at least one pin")
    thickness = data.get("thickness_m", 0.002)
    mass = data.get("inverse_mass", 0.35)
    check(type(thickness) in (int, float) and 0 < thickness <= 0.02, "invalid cloth thickness")
    check(type(mass) in (int, float) and 0 < mass <= 50, "invalid cloth inverse mass")
    w = np.full(len(x), mass, dtype=float)
    w[pins] = 0
    return Cloth(x, t, pins, float(thickness), w)


def demo_panel(packet):
    rest = packet.sim_guides[..., :3]
    lo, hi = rest.min(axis=(0, 1)), rest.max(axis=(0, 1))
    x0, x1 = lo[0] - 0.026, hi[0] + 0.026
    y0, y1 = lo[1] - 0.030, hi[1] - 0.015
    z = lo[2] - 0.008
    nx, ny = 6, 8
    v = [
        [float(x), float(y), float(z)]
        for y in np.linspace(y0, y1, ny)
        for x in np.linspace(x0, x1, nx)
    ]
    t = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            a = j * nx + i
            t += [[a, a + 1, a + nx], [a + 1, a + nx + 1, a + nx]]
    return dict(
        version="astrally.contact-cloth/1",
        vertices_m=v,
        triangles=t,
        pins=list(range((ny - 1) * nx, ny * nx)),
        thickness_m=0.002,
        inverse_mass=0.55,
    )


def distances(rest, mesh, cloth=False):
    if cloth:
        hinges = defaultdict(list)
        for a, b, c in mesh.triangles.tolist():
            for x, y, z in ((a, b, c), (b, c, a), (c, a, b)):
                hinges[tuple(sorted((x, y)))].append(z)
        check(max(map(len, hinges.values())) <= 2, "cloth has a non-manifold edge")
        specs = [
            (list(hinges), 2e-8),
            ([tuple(sorted(v)) for v in hinges.values() if len(v) == 2], 3e-5),
        ]
    else:
        m, n = rest.shape[:2]
        specs = [
            ([(g * n + i, g * n + i + j) for g in range(m) for i in range(n - j)], alpha)
            for j, alpha in ((1, 2e-9), (2, 6e-8))
        ]
        rest = rest.reshape(-1, 3)
    groups = []
    for pairs, alpha in specs:
        sets: list[tuple[list, set]] = []
        for a, b in sorted(set(pairs)):
            if a == b:
                continue
            for edges, used in sets:
                if a not in used and b not in used:
                    edges.append((a, b))
                    used.update((a, b))
                    break
            else:
                sets.append(([(a, b)], {a, b}))
        for edges, _ in sets:
            a, b = np.asarray(edges).T
            groups.append((a, b, np.linalg.norm(rest[a] - rest[b], axis=1), alpha))
    return groups


def pbd(x, w, group, dt):
    for a, b, restd, compliance in group:
        dx = x[a] - x[b]
        d = np.linalg.norm(dx, axis=1)
        strength = (restd - d) / (w[a] + w[b] + compliance / dt**2)
        delta = dx * (strength / np.maximum(d, EPS))[:, None]
        x[a] += delta * w[a, None]
        x[b] -= delta * w[b, None]


def cells(a, b, cell):
    lo = np.floor(a / cell).astype(int)
    hi = np.floor(b / cell).astype(int)
    size = hi - lo + 1
    check(math.prod(size.tolist()) <= 4096, "contact broadphase cell footprint exceeded")
    return itertools.product(*(range(lo[i], hi[i] + 1) for i in range(3)))


def grid(x, prev, faces, cell_size):
    a = x[faces]
    b = prev[faces]
    minima, maxima = np.minimum(a, b).min(axis=1), np.maximum(a, b).max(axis=1)
    buckets = defaultdict(list)
    for k, (lo, hi) in enumerate(zip(minima, maxima, strict=True)):
        for key in cells(lo, hi, cell_size):
            buckets[key].append(k)
    return buckets


def nearest(p, a, b, c):
    """Closest triangle point and barycentric weights, including true finite edges."""
    ab, ac = b - a, c - a
    aa, bb, cc = ab @ ab, ab @ ac, ac @ ac
    det = aa * cc - bb * bb
    normal = np.cross(ab, ac)
    length = np.linalg.norm(normal)
    if length < EPS or det <= EPS**2:
        return None
    u, v = (p - a) @ ab, (p - a) @ ac
    r, s = (u * cc - v * bb) / det, (v * aa - u * bb) / det
    bary = np.array([1 - r - s, r, s])
    tri = np.asarray([a, b, c])
    if np.min(bary) >= 0:
        return bary, bary @ tri, normal / length
    choices = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        vector = tri[j] - tri[i]
        r = np.clip((p - tri[i]) @ vector / max(vector @ vector, EPS**2), 0, 1)
        edge = np.zeros(3)
        edge[i], edge[j] = 1 - r, r
        q = edge @ tri
        choices.append(((p - q) @ (p - q), edge, q))
    _, bary, q = min(choices, key=lambda t: t[0])
    return bary, q, normal / length


def contact(p, p0, tri, tri0, thick):
    result = nearest(p, *tri)
    if result is None:
        return None
    bary, q, normal = result
    e = p - q
    length = np.linalg.norm(e)
    n0 = np.cross(tri0[1] - tri0[0], tri0[2] - tri0[0])
    n0 /= max(np.linalg.norm(n0), EPS)
    d0 = (p0 - tri0[0]) @ n0
    d1 = (p - tri[0]) @ normal
    # Sweep the relative point path against the triangle's endpoint orientation.
    # Interpolating triangle positions is a bounded approximation, not full moving CCD.
    if d0 * d1 < 0 and abs(d0 - d1) > EPS:
        f = d0 / (d0 - d1)
        crossing = p0 + (p - p0) * f
        swept_tri = tri0 + (tri - tri0) * f
        crossing_result = nearest(crossing, *swept_tri)
        if crossing_result is not None:
            wb, pd, _ = crossing_result
            if np.linalg.norm(pd - crossing) <= max(thick * 0.25, 1e-8):
                n = normal * np.sign(d0)
                gap = (p - wb @ tri) @ n
                return wb, n, thick - gap
    if length >= thick:
        return None
    if length <= EPS:
        return bary, normal * (-1 if d0 < 0 else 1), thick
    n = e / length
    return bary, n, thick - length


def continuous_contact(p, p0, tri, tri0, thick):
    """Conservative advancement against a finite linearly moving triangle.

    The largest relative vertex displacement bounds closest-point travel over
    the unit step, even across changes of closest feature.
    """
    relative = (p - p0) - (tri - tri0)
    t = 0.0
    for _ in range(32):
        q = p0 + t * (p - p0)
        result = nearest(q, *(tri0 + t * (tri - tri0)))
        if result is None:
            raise ValueError("Collapsed moving triangle")
        b, anchor, n = result
        distance = np.linalg.norm(q - anchor)
        if distance <= thick + 1e-9:
            if distance > EPS:
                n = (q - anchor) / distance
            depth = thick - (p - b @ tri) @ n
            return (b, n, depth) if depth > 1e-9 else None
        # All vertices are behind the supporting plane through the closest
        # point. Ignore tangential speed when bounding approach to that plane.
        axis = (q - anchor) / distance
        speed = -(relative @ axis)
        closing = speed > EPS
        if not closing.any():
            return None
        gap = (q - (tri0 + t * (tri - tri0))) @ axis - thick
        t += np.min(gap[closing] / speed[closing])
        if t > 1.0:
            return None
    return _feature_roots(p, p0, tri, tri0, thick)


def _feature_roots(p, p0, tri, tri0, thick):
    """Resolve grazing sweeps where conservative advancement makes slow progress.

    Enumerate vertex, infinite edge and plane distance roots, then recheck
    closest features on the finite triangle. Squared distances have degree <=6.
    """
    from numpy.polynomial import Polynomial

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    def cross(a, b):
        return [a[i - 2] * b[i - 1] - a[i - 1] * b[i - 2] for i in range(3)]

    points = [
        [Polynomial([u, v - u]) for u, v in zip(x, y, strict=True)]
        for x, y in zip(tri0 - p0, tri - p, strict=True)
    ]
    polys = []
    edges = []
    for i, a in enumerate(points):
        edge = [b - c for b, c in zip(points[i - 1], a, strict=True)]
        edges.append(edge)
        area = cross(a, edge)
        polys.extend([dot(a, a) - thick**2, dot(area, area) - thick**2 * dot(edge, edge)])
    n = cross(edges[0], edges[1])
    polys.append(dot(points[0], n) ** 2 - thick**2 * dot(n, n))
    times = sorted(
        t.real for poly in polys for t in poly.roots() if abs(t.imag) < 1e-7 and 0 <= t.real <= 1
    )
    for t in [*times, 1.0]:
        q = p0 + t * (p - p0)
        result = nearest(q, *(tri0 + t * (tri - tri0)))
        if result is None:
            raise ValueError("Collapsed moving triangle")
        b, anchor, n = result
        d = np.linalg.norm(q - anchor)
        if d <= thick + 1e-9:
            if d > EPS:
                n = (q - anchor) / d
            depth = thick - (p - b @ tri) @ n
            return (b, n, depth) if depth > 1e-9 else None
    return None


def friction_delta(travel, normal, depth, coefficient):
    tangent = travel - normal * (travel @ normal)
    return -tangent * min(1.0, coefficient * depth / max(EPS, np.linalg.norm(tangent)))


def solve_contact(h, c, hair_ids, tri_ids, a, b, wh, wc, normal, penetration):
    # The same single constraint impulse affects both hair and cloth at their
    # barycentric anchors. No unconditional move of the pinned attachment.
    ha, cb = a * wh[hair_ids], b * wc[tri_ids]
    total = ha @ a + cb @ b
    if total <= EPS:
        return 0.0, 0.0
    delta = normal * (penetration / total)
    h[hair_ids] += ha[:, None] * delta
    c[tri_ids] -= cb[:, None] * delta
    return float(np.linalg.norm(delta) * ha.sum()), float(np.linalg.norm(delta) * cb.sum())


def candidates(h, h0, c, c0, tri, anchors, cell_size, detect=contact):
    table = grid(c, c0, tri, cell_size)
    for idx, a, thick in anchors:
        p, p0 = a @ h[idx], a @ h0[idx]
        found = sorted(
            {
                i
                for key in cells(np.minimum(p, p0) - thick, np.maximum(p, p0) + thick, cell_size)
                for i in table.get(key, ())
            }
        )
        if not found:
            continue
        yield idx, a, thick, found, _best(p, p0, c, c0, tri, found, thick, detect)


def _best(p, p0, c, c0, tri, found, thick, detect=contact):
    best = None
    for k in found:
        face = tri[k]
        hit = detect(p, p0, c[face], c0[face], thick)
        if hit is None:
            continue
        b, n, depth = hit
        if depth > 1.0e-9 and (best is None or depth > best[-1]):
            best = face, b, n, depth
    return best


def _batch_contacts(
    projector, anchors, h, h0, c, c0, tri, cell, midpoints, radius, losses, detect=contact
):
    # The ordering is identical to the point and segment anchors in simulate.
    def positions(x):
        return np.concatenate((x, (x[midpoints] + x[midpoints + 1]) * 0.5))

    points, prev = positions(h), positions(h0)
    counts, pairs = projector.scan(points, prev, radius, c[tri], c0[tri], cell)
    losses["candidates"] += int(counts.sum())
    for i, group in itertools.groupby(pairs, key=lambda row: row[0]):
        idx, a, thick = anchors[i]
        found = (row[1] for row in group)
        best = _best(points[i], prev[i], c, c0, tri, found, thick, detect)
        if best is not None:
            yield idx, a, best


def _precise_cpu(h, c, wh, wc, contacts):
    # Match Metal constraint ordering and recompute the gap after earlier batches.
    from .hair_cloth_gpu import batches_for

    count = 0
    dh = dc = 0.0
    for batch in batches_for(contacts):
        for idx, face, a, b, n, limit in batch:
            depth = limit - (a @ h[idx] - b @ c[face]) @ n
            if depth > 0:
                x, y = solve_contact(h, c, idx, face, a, b, wh, wc, n, depth)
                count += bool(x or y)
                dh += x
                dc += y
    return count, dh, dc


def packet_pose(packet, flat, rest):
    sim = packet.sim_guides.copy()
    sim[..., :3] = flat.reshape(rest.shape)
    strand = packet.strands.copy()
    # Offset only final render geometry; physics solves no children.
    strand[..., :3] += (flat.reshape(rest.shape) - rest)[packet.render_parent]
    return replace(packet, sim_guides=sim, strands=strand)


def simulate(
    packet,
    panel,
    *,
    frames=14,
    fps=30,
    substeps=3,
    iterations=5,
    mode="two-way",
    hair_accel=(0.0, 0.0, -2.8),
    cloth_accel=(0.0, 0.0, 0.0),
    hair_inverse_mass=1.0,
    cell=0.035,
    projector=None,
    backstop=None,
    attachments=None,
    guides_only=False,
    step_factory=None,
    precise=False,
    friction=0.0,
    obstacles=None,
):
    """Optional moving pins are sampled in world space at each solver tick.

    attachments(tick) supplies the first two stations per guide (flattened)
    and the pinned cloth vertices in panel.pinned order, both starting at rest.
    """
    detect = continuous_contact if precise else contact
    check(0 <= friction <= 2, "invalid friction coefficient")
    check(
        not (step_factory and (precise or friction or obstacles)),
        "Extended contacts require CPU or Metal",
    )
    check(mode in MODES, "unknown contact transfer mode")
    check(
        2 <= frames <= (3600 if guides_only and attachments else 60)
        and 12 <= fps <= 120
        and 1 <= substeps <= 8
        and 2 <= iterations <= 16,
        "motion budget out of range",
    )
    check(0.004 <= cell <= 0.18 and 0 < hair_inverse_mass <= 50, "invalid contact scales")
    check(guides_only or packet.strands.size * frames <= 48_000_000, "groom frame budget exceeded")
    check(
        all(
            len(v) == 3 and all(math.isfinite(a) and abs(a) <= 40 for a in v)
            for v in (hair_accel, cloth_accel)
        ),
        "expected finite world accelerations in m/s²",
    )
    rest = packet.sim_guides[..., :3].astype(float)
    g, p, _ = rest.shape
    check(
        g * p <= 512 and g * p * substeps * iterations * frames <= 1_500_000,
        "coupled contact guide budget exceeded",
    )
    h = rest.reshape(-1, 3).copy()
    wh = np.full(len(h), hair_inverse_mass)
    wh.reshape(g, p)[:, :2] = 0
    c = panel.vertices.copy()
    hair_pins = h[wh == 0]
    cloth_pins = c[panel.pinned]
    if attachments is not None:
        check(backstop is None, "moving pins require a moving backstop")
        hp, cp = attachments(0)
        check(np.allclose(hp, hair_pins) and np.allclose(cp, cloth_pins), "pin origin mismatch")
    if backstop is not None:
        backstop.check_pins(c, panel.pinned)
    wc = panel.inverse_mass
    sc = wc if mode == "two-way" else wc * 0
    hv, cv = np.zeros_like(h), np.zeros_like(c)
    rad = packet.sim_guides[..., 3].ravel()
    anchors = [
        (np.array([i]), np.array([1.0]), panel.thickness + float(rad[i])) for i in range(len(h))
    ]
    anchors += [
        (
            np.array([i, i + 1]),
            np.array([0.5, 0.5]),
            panel.thickness + float((rad[i] + rad[i + 1]) / 2),
        )
        for i in range(len(h) - 1)
        if i % p != p - 1
    ]
    losses = defaultdict(float)
    if projector is not None:
        midpoints = np.array([idx[0] for idx, _, _ in anchors[len(h) :]], dtype=int)
        radius = np.array([thick for _, _, thick in anchors], dtype=float)

    def contacts(ph, pc):
        if projector is not None:
            yield from _batch_contacts(
                projector,
                anchors,
                h,
                ph,
                c,
                pc,
                panel.triangles,
                cell,
                midpoints,
                radius,
                losses,
                **({"detect": detect} if precise else {}),
            )
        else:
            # Reference impulses move the next anchor and face before it is tested.
            for idx, a, _, found, best in candidates(
                h, ph, c, pc, panel.triangles, anchors, cell, detect
            ):
                losses["candidates"] += len(found)
                if best is not None:
                    yield idx, a, best

    h_group, c_group = distances(rest, None), distances(panel.vertices, panel, True)
    dt = 1 / (fps * substeps)
    native = None
    if step_factory:
        check(
            mode == "two-way" and not projector and not backstop and cell == 0.035,
            "Native step requires standard two-way contact",
        )
        native = step_factory(
            h, c, wh, wc, p, anchors, panel.triangles, (h_group, c_group), dt, iterations
        )

        native(h, c, losses, 0)
    else:
        for idx, a, _ in contacts(h, c):
            check(np.any(wh[idx] * a), "cloth starts on a pinned hair attachment")
    yield (
        rest.copy() if guides_only else packet,
        c.copy(),
        dict(
            candidates=0,
            contacts=0,
            hair_correction_m=0.0,
            cloth_correction_m=0.0,
            backstop_hits=0,
            backstop_correction_m=0.0,
            backstop_max_violation_m=(
                float(max(0, backstop.violation(c).max())) if backstop is not None else 0.0
            ),
        ),
    )
    for _frame in range(1, frames):
        losses.clear()
        for _sub in range(substeps):
            ph, pc = h.copy(), c.copy()
            h += hv * dt + np.asarray(hair_accel) * dt**2 * (wh[:, None] > 0)
            c += cv * dt + np.asarray(cloth_accel) * dt**2 * (wc[:, None] > 0)
            if attachments is not None:
                tick = (_frame - 1) * substeps + _sub + 1
                hair_pins, cloth_pins = attachments(tick)
                check(
                    hair_pins.shape == (2 * g, 3)
                    and cloth_pins.shape == (len(panel.pinned), 3)
                    and np.isfinite(hair_pins).all()
                    and np.isfinite(cloth_pins).all(),
                    "invalid moving attachment",
                )
                h[wh == 0] = hair_pins
                c[panel.pinned] = cloth_pins
            if native:
                native(ph, pc, losses)
            for _iteration in range(0 if native else iterations):
                pbd(h, wh, h_group, dt)
                pbd(c, wc, c_group, dt)
                if mode == "off":
                    if backstop is not None:
                        hits, correction = backstop.project(c, wc)
                        losses["backstop_hits"] += hits
                        losses["backstop_correction_m"] += correction
                    continue
                packed = []
                tangents = []
                for idx, a, best in contacts(ph, pc):
                    face, b, n, depth = best
                    if friction:
                        travel = a @ (h[idx] - ph[idx]) - b @ (c[face] - pc[face])
                        delta = friction_delta(travel, n, depth, friction)
                        tangents.append((idx, face, a, b, delta))
                    if projector is None and not precise:
                        h_delta, c_delta = solve_contact(h, c, idx, face, a, b, wh, sc, n, depth)
                        losses["contacts"] += bool(h_delta or c_delta)
                        losses["hair_correction_m"] += h_delta
                        losses["cloth_correction_m"] += c_delta
                    else:
                        desired = (a @ h[idx] - b @ c[face]) @ n + depth
                        packed.append((idx, face, a, b, n, desired))
                if packed:
                    project = projector.project if projector else _precise_cpu
                    applied, h_delta, c_delta = project(h, c, wh, sc, packed)
                    losses["contacts"] += applied
                    losses["hair_correction_m"] += h_delta
                    losses["cloth_correction_m"] += c_delta
                for idx, face, a, b, delta in tangents:
                    solve_contact(h, c, idx, face, a, b, wh, sc, delta, 1.0)
                if obstacles:
                    tick = (_frame - 1) * substeps + _sub + 1
                    for x, old, weight, r in ((h, ph, wh, rad), (c, pc, wc, panel.thickness)):
                        hits, peak = obstacles(tick, x, old, weight, r)
                        losses["patch_hits"] += hits
                        losses["peak_patch_correction_m"] = max(
                            peak, losses["peak_patch_correction_m"]
                        )
                if backstop is not None:
                    hits, correction = backstop.project(c, wc)
                    losses["backstop_hits"] += hits
                    losses["backstop_correction_m"] += correction
            check(np.isfinite(h).all() and np.isfinite(c).all(), "nonfinite coupled state")
            hv = (h - ph) * (0.87 / dt)
            cv = (c - pc) * (0.90 / dt)
        check(
            np.array_equal(h[wh == 0], hair_pins) and np.array_equal(c[panel.pinned], cloth_pins),
            "a fixed contact pin moved",
        )
        yield (
            h.reshape(rest.shape).copy() if guides_only else packet_pose(packet, h, rest),
            c.copy(),
            dict(
                **(
                    {
                        "patch_hits": int(losses["patch_hits"]),
                        "peak_patch_correction_m": float(losses["peak_patch_correction_m"]),
                    }
                    if obstacles
                    else {}
                ),
                candidates=int(losses["candidates"]),
                contacts=int(losses["contacts"]),
                hair_correction_m=losses["hair_correction_m"],
                cloth_correction_m=losses["cloth_correction_m"],
                backstop_hits=int(losses["backstop_hits"]),
                backstop_correction_m=losses["backstop_correction_m"],
                backstop_max_violation_m=(
                    float(max(0, backstop.violation(c).max())) if backstop is not None else 0.0
                ),
            ),
        )


def write_json(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2, allow_nan=False, ensure_ascii=False)
        stream.write("\n")


def stat_motion(baseline, frame, baseline_cloth, cloth):
    delta = frame.sim_guides[..., :3] - baseline.sim_guides[..., :3]
    c = cloth - baseline_cloth
    return {
        "hair_max_travel_m": float(np.linalg.norm(delta, axis=-1).max()),
        "cloth_max_travel_m": float(np.linalg.norm(c, axis=-1).max()),
    }


def save_run(packet, source_sha256, cloth_record, out, **opts):
    panel = cloth_data(cloth_record)
    projector = opts.pop("projector", None)
    backing_record = opts.pop("backing_record", None)
    backing = read_backstop(backing_record) if backing_record is not None else None
    process = simulate(packet, panel, projector=projector, backstop=backing, **opts)
    first = next(process)
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "cloth.json", cloth_record)
    mode = opts.get("mode", "two-way")
    manifest = dict(
        version=HEADER,
        source_sha256=source_sha256,
        cloth_sha256=sha256(out / "cloth.json"),
        solver_device=(projector.device if projector is not None else "CPU"),
        contact_compute=(
            "C++ swept bounds, Metal signed separation and shared inverse-mass projection"
            if projector is not None
            else "CPU reference"
        ),
        render_device="not rendered",
        mode=mode,
        solver_options=opts,
        frames=[],
        scope=(
            "CPU integration/broadphase/nearest triangles; "
            "sampled cross contact only, no self-collision, friction, or full CCD"
        ),
    )
    if backing_record is not None:
        write_json(out / "backstop.json", backing_record)
        manifest["backstop_sha256"] = sha256(out / "backstop.json")
        manifest["backstop_compute"] = "CPU 2.5D cloth vertex projection; frame 0 is imported rest"
    before_gpu = (projector.dispatches, projector.contacts) if projector is not None else None
    for k, (h, c, s) in enumerate(itertools.chain((first,), process)):
        hp, cp = out / f"hair-{k:03}.astrgroom", out / f"cloth-{k:03}.json"
        groom_ir.write_packet(hp, h)
        write_json(cp, dict(vertices_m=c.tolist()))
        manifest["frames"].append(
            dict(
                hair_sha256=sha256(hp),
                cloth_sha256=sha256(cp),
                index=k,
                **s,
                **stat_motion(packet, h, panel.vertices, c),
            )
        )
    if before_gpu is not None:
        manifest["metal_contact_gpu"] = dict(
            dispatches=projector.dispatches - before_gpu[0],
            tested_contacts=projector.contacts - before_gpu[1],
            state_corrections="host applies GPU-computed impulses to both particle sets",
        )
        check(
            mode == "off"
            or not any(row["contacts"] for row in manifest["frames"])
            or manifest["metal_contact_gpu"]["dispatches"] > 0,
            "missing Metal dispatch evidence",
        )
    write_json(out / "result.json", manifest)
    return manifest


def verify(folder):
    from .metal_curves import guide_follow

    info = read_json(folder / "result.json")
    path = folder / "cloth.json"
    check(
        info["version"] == HEADER and info["cloth_sha256"] == sha256(path), "changed contact input"
    )
    panel = cloth_data(read_json(path))
    backing = None
    if "backstop_sha256" in info:
        bp = folder / "backstop.json"
        check(info["backstop_sha256"] == sha256(bp), "changed cloth backstop")
        backing = read_backstop(read_json(bp))
        backing.check_pins(panel.vertices, panel.pinned)
    rows = info["frames"]
    check(2 <= len(rows) <= 60, "invalid contact frame count")
    start = groom_ir.read_packet(folder / "hair-000.astrgroom")
    check(info["source_sha256"] == sha256(folder / "hair-000.astrgroom"), "changed rest groom pin")
    for idx, row in enumerate(rows):
        hp, cp = folder / f"hair-{idx:03}.astrgroom", folder / f"cloth-{idx:03}.json"
        check(
            row["index"] == idx
            and sha256(hp) == row["hair_sha256"]
            and sha256(cp) == row["cloth_sha256"],
            "changed contact frame",
        )
        frame = groom_ir.read_packet(hp)
        cloth = np.asarray(read_json(cp)["vertices_m"], float)
        check(
            cloth.shape == panel.vertices.shape and np.isfinite(cloth).all(),
            "invalid contact surface frame",
        )
        check(
            np.array_equal(cloth[panel.pinned], panel.vertices[panel.pinned])
            and np.array_equal(frame.sim_guides[:, :2], start.sim_guides[:, :2]),
            "contact frame moved a fixed attachment",
        )
        if idx and backing is not None:
            check(
                np.max(backing.violation(cloth)) <= PIN_TOLERANCE,
                "exported cloth exceeds rigid backing",
            )
        guide_follow(start, frame, np.arange(len(start.strands)))
        if idx == 0:
            check(np.array_equal(cloth, panel.vertices), "changed rest cloth")
    return info


def preview_scene(args):
    from astrally.blender_bridge.runner import blender_worker, resolve_blender

    info = verify(args.run)
    check(0 <= args.frame < len(info["frames"]), "frame outside contact study")
    source = args.run.resolve()
    row = info["frames"][args.frame]
    args.out.mkdir(parents=True, exist_ok=False)
    control = dict(
        hair=str(source / f"hair-{args.frame:03}.astrgroom"),
        hair_sha256=row["hair_sha256"],
        cloth=str(source / "cloth.json"),
        cloth_sha256=info["cloth_sha256"],
        cloth_frame=str(source / f"cloth-{args.frame:03}.json"),
        cloth_frame_sha256=row["cloth_sha256"],
        result_sha256=sha256(source / "result.json"),
        frame=args.frame,
        mode=info["mode"],
    )
    write_json(args.out / "worker.json", control)
    worker = Path(__file__).with_name("hair_cloth_blender.py")
    cmd = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "31",
        "-t",
        "2",
        *blender_worker(
            worker,
            str(args.out.resolve()),
        ),
    ]
    with (args.out / "build.log").open("xb") as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=120)
    check(
        result.returncode == 0, f"Blender scene construction failed; see {args.out / 'build.log'}"
    )
    blend = args.out / "contact.blend"
    pose = read_json(args.out / "camera.json")
    recipe = dict(
        version="astrally.render/1",
        backend="blender",
        reference=dict(file="worker.json", sha256=sha256(args.out / "worker.json")),
        direction="single camera for both coupled-contact objects",
        origin="Astrally hair cloth frames / " + row["hair_sha256"],
        source=dict(
            kind="blend", scene=dict(file=blend.name, sha256=sha256(blend)), samples=args.samples
        ),
        width=768,
        height=768,
        fps=30,
        pivot=pose["pivot"],
        yaw=[0.0],
    )
    write_json(args.out / "blender.json", recipe)
    return dict(recipe=str(args.out / "blender.json"), frame=args.frame, mode=info["mode"])


def command(args):
    try:
        if args.hc_op == "verify":
            body = verify(args.run)
        elif args.hc_op == "blender":
            body = preview_scene(args)
        else:
            _, packet, path = groom_ir.verified(args.groom)
            pin = sha256(path)
            settings = dict(
                frames=args.frames,
                fps=args.fps,
                substeps=args.substeps,
                iterations=args.iterations,
                hair_accel=args.hair_accel,
                cloth_accel=args.cloth_accel,
            )
            if args.backend == "metal":
                from .hair_cloth_gpu import Projector

                context = Projector()
            else:
                context = nullcontext()
            if args.backstop is not None:
                settings["backing_record"] = read_json(args.backstop)
            with context as projector:
                if args.hc_op == "demo":
                    panel = demo_panel(packet)
                    args.out.mkdir(parents=True, exist_ok=False)
                    boxes = {}
                    for mode in MODES:
                        save_run(
                            packet,
                            pin,
                            panel,
                            args.out / mode,
                            mode=mode,
                            projector=projector,
                            **settings,
                        )
                        boxes[mode] = verify(args.out / mode)["frames"]
                    baseline = boxes["off"]
                    with_contact = boxes["two-way"]
                    one_way = boxes["hair-only"]
                    body = dict(
                        source_sha256=pin,
                        solver_device=(projector.device if projector is not None else "CPU"),
                        frames=args.frames,
                        modes={
                            mode: dict(
                                contacts=sum(f["contacts"] for f in seq),
                                hair_correction_m=sum(f["hair_correction_m"] for f in seq),
                                cloth_correction_m=sum(f["cloth_correction_m"] for f in seq),
                                last=seq[-1],
                            )
                            for mode, seq in boxes.items()
                        },
                    )
                    if all(x == 0 for x in args.cloth_accel) and args.backstop is None:
                        check(
                            any(f["cloth_correction_m"] > 0 for f in with_contact)
                            and all(f["cloth_max_travel_m"] == 0 for f in baseline + one_way),
                            "demo did not distinguish bidirectional cloth response",
                        )
                    write_json(args.out / "controls.json", body)
                else:
                    panel = read_json(args.cloth)
                    body = save_run(
                        packet,
                        pin,
                        panel,
                        args.out,
                        mode=args.mode,
                        projector=projector,
                        **settings,
                    )
                    verify(args.out)
        print(json.dumps(body, indent=2, ensure_ascii=False))
        return 0
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"astrally surface hair-cloth: {exc}", file=sys.stderr)
        return 2


def register(ops: argparse._SubParsersAction):
    group = ops.add_parser("hair-cloth", help="Bidirectional guide-to-garment contact study")
    sub = group.add_subparsers(dest="hc_op", required=True)
    for name in ("demo", "simulate"):
        run = sub.add_parser(name)
        run.add_argument("groom", type=Path)
        if name == "simulate":
            run.add_argument("cloth", type=Path)
            run.add_argument("--mode", choices=MODES, default="two-way")
        run.add_argument("out", type=Path)
        run.add_argument(
            "--backend",
            choices=("metal", "cpu-reference"),
            required=True,
            help="Explicit contact projection backend; no fallback",
        )
        run.add_argument("--backstop", type=Path, help="Pinned 2.5D rigid backing JSON in metres")
        run.add_argument("--frames", type=int, default=11)
        run.add_argument("--fps", type=int, default=30)
        run.add_argument("--substeps", type=int, default=2)
        run.add_argument("--iterations", type=int, default=4)
        run.add_argument("--hair-accel", type=float, nargs=3, default=[0.0, 0.0, -2.8])
        run.add_argument("--cloth-accel", type=float, nargs=3, default=[0.0, 0.0, 0.0])
        run.set_defaults(func=command)
    v = sub.add_parser("verify")
    v.add_argument("run", type=Path)
    v.set_defaults(func=command)
    b = sub.add_parser("blender")
    b.add_argument("run", type=Path)
    b.add_argument("out", type=Path)
    b.add_argument("--frame", type=int, default=6)
    b.add_argument("--samples", type=int, choices=range(1, 65), default=32)
    b.set_defaults(func=command)
