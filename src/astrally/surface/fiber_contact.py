"""Coupled surface coordinates in metres. Cloth and skin are compliant height fields.

All displayed strand points carry mass. Contact is constrained along the chart's
Z axis. A final segment audit splits at every edge of the triangular grid.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Chart:
    origin: tuple[float, float]
    pitch: tuple[float, float]
    shape: tuple[int, int]

    def __post_init__(self):
        if (
            len(self.origin) != 2
            or len(self.pitch) != 2
            or not np.isfinite((*self.origin, *self.pitch)).all()
            or min(self.pitch) <= 0
            or len(self.shape) != 2
            or min(self.shape) < 2
        ):
            raise ValueError("invalid surface domain")

    def local(self, xy):
        return (xy - self.origin) / self.pitch

    def mapping(self, xy):
        q = self.local(xy)
        h, w = self.shape
        if not np.isfinite(q).all() or q.min() < -1e-7 or np.any(q > [w - 1 + 1e-7, h - 1 + 1e-7]):
            raise ValueError("strand left the surface chart")
        cell = np.minimum(np.maximum(q.astype(np.int32), 0), [w - 2, h - 2])
        u, v = (q - cell).T
        first = cell[:, 1] * w + cell[:, 0]
        ids = np.column_stack((first, first + np.where(u >= v, 1, w), first + w + 1))
        weights = np.column_stack((1 - np.maximum(u, v), abs(u - v), np.minimum(u, v)))
        return ids, weights

    def cuts(self, lines):
        """All interior segment parameters at U, V and U-V integer boundaries."""
        uv = self.local(lines[..., :2])
        a = uv[:, :-1].reshape(-1, 2)
        b = uv[:, 1:].reshape(-1, 2)
        edge = []
        fraction = []
        for axis in ([1, 0], [0, 1], [1, -1]):
            x, y = a @ axis, b @ axis
            lo, hi = np.minimum(x, y), np.maximum(x, y)
            start = np.floor(lo) + 1
            for k in range(max(0, int(np.ceil((hi - start).max())))):
                selected = np.flatnonzero(start + k < hi)
                edge.append(selected)
                fraction.append((start[selected] + k - x[selected]) / (y[selected] - x[selected]))
        if not edge:
            return np.array([], int), np.array([], float)
        return np.concatenate(edge), np.concatenate(fraction)

    def gaps(self, hair, layer, radius):
        """Exact vertical gap extrema on straight, linearly tapered segments."""
        n = hair.shape[1]
        xyz = hair.reshape(-1, 3)
        radii = radius.ravel()
        i, t = self.cuts(hair)
        left = i + i // (n - 1)
        probes = xyz[left] + (xyz[left + 1] - xyz[left]) * t[:, None]
        points = np.concatenate((xyz, probes))
        widths = np.r_[radii, radii[left] + (radii[left + 1] - radii[left]) * t]
        ids, weights = self.mapping(points[:, :2])
        gaps = points[:, 2] - np.sum(layer.ravel()[ids] * weights, axis=1) - widths
        return gaps, left, t

    def clear(self, hair, layer, radius, fixed):
        gap, left, t = self.gaps(hair, layer, radius)
        pins = fixed.ravel()
        lift = np.maximum(0, -gap[: len(pins)])
        # If one endpoint is fixed the full correction must reach the crossing via the other.
        if len(left):
            active = (~pins[left]) * (1 - t) + (~pins[left + 1]) * t
            if np.any((active == 0) & (gap[len(pins) :] < -1e-8)):
                raise ValueError("surface intersects a fixed segment")
            delta = np.maximum(0, -gap[len(pins) :]) / np.maximum(active, 1e-12)
            for end in (left, left + 1):
                np.maximum.at(lift, end, np.where(pins[end], 0, delta))
        if np.any(lift[pins] > 1e-8):
            raise ValueError("surface intersects a fixed root")
        lift[pins] = 0
        hair[..., 2] += lift.reshape(radius.shape)
        return float(lift.max())


def exchange(hz, surface, ids, weights, wh, wc, radius):
    """Simultaneous mass-weighted normal solve. Limit relaxation at shared nodes."""
    base = surface.ravel()
    depth = radius + np.sum(base[ids] * weights, axis=1) - hz
    hits = np.flatnonzero(depth > 0)
    if not len(hits):
        return 0, 0.0
    idx = ids[hits]
    b = weights[hits]
    wc = wc.ravel()
    occupied = np.bincount(idx.ravel(), weights=b.ravel(), minlength=len(base))
    denom = wh[hits] + (b * wc[idx] * occupied[idx]).sum(axis=1)
    if np.any(denom <= 0):
        raise ValueError("incompatible contact pins")
    multiplier = depth[hits] / denom
    hz[hits] += wh[hits] * multiplier
    reaction = np.bincount(
        idx.ravel(), weights=(b * multiplier[:, None]).ravel(), minlength=len(base)
    )
    correction = wc * reaction
    base -= correction
    return int(len(hits)), float(correction.sum())


def support(cloth, skin, wc, ws, half):
    depth = np.maximum(0, skin + half - cloth)
    if np.any((depth > 1e-8) & (wc + ws == 0)):
        raise ValueError("incompatible skin and cloth anchors")
    d = depth / np.maximum(wc + ws, 1e-12)
    cloth += d * wc
    skin -= d * ws
    return int(np.count_nonzero(depth)), float((d * ws).sum())


def membrane(z, goal, prev, stiffness, relaxation):
    dz = z - goal
    lap = np.zeros_like(z)
    lap[1:-1, 1:-1] = (dz[:-2, 1:-1] + dz[2:, 1:-1] + dz[1:-1, 2:] + dz[1:-1, :-2]) * 0.25 - dz[
        1:-1, 1:-1
    ]
    return z + 0.72 * (z - prev) - stiffness * dz + relaxation * lap


def length_project(hair, target, inv_mass):
    for start in (0, 1):
        a, b = slice(start, -1, 2), slice(start + 1, None, 2)
        v = hair[:, b] - hair[:, a]
        factor = 1 - target[:, start::2] / np.maximum(np.linalg.norm(v, axis=2), 1e-12)
        correction = v * (factor / np.maximum(inv_mass[:, a] + inv_mass[:, b], 1e-14))[..., None]
        hair[:, a] += correction * inv_mass[:, a, None]
        hair[:, b] -= correction * inv_mass[:, b, None]


def solve(
    chart,
    rest,
    radii,
    sheet,
    skin,
    ornament,
    targets,
    *,
    thickness,
    areal_density,
    fps=24,
    substeps=3,
    iterations=4,
    friction=0.15,
    linear_density=1300.0,
    follow_skin=False,
):
    """Yield every pose with measured residuals, including the final projection."""
    rest = np.asarray(rest, float)
    radii = np.asarray(radii, float)
    if (
        rest.ndim != 3
        or rest.shape[-1] != 3
        or rest.shape[1] < 4
        or not len(rest)
        or radii.shape != rest.shape[:2]
        or min(radii.ravel()) <= 0
        or not np.isfinite(rest).all()
        or not np.isfinite(radii).all()
        or any(x.shape != chart.shape or not np.isfinite(x).all() for x in [sheet, skin, ornament])
        or np.any(ornament < 0)
        or not (1 <= substeps <= 16 and 1 <= iterations <= 24 and 1 <= fps <= 240)
        or not (
            0 < areal_density <= 100
            and 0 < thickness < 0.02
            and 0 <= friction <= 1
            and 0 < linear_density < 1e5
        )
    ):
        raise ValueError("invalid coupling inputs")
    length = np.linalg.norm(np.diff(rest, axis=1), axis=-1)
    if np.min(length) < 1e-8:
        raise ValueError("degenerate strand")
    fixed = np.zeros_like(radii, dtype=bool)
    fixed[:, :2] = True
    half = thickness / 2
    cloth_mass = areal_density * np.prod(chart.pitch)
    ds = 0.5 * (np.c_[length[:, 0], length] + np.c_[length, length[:, -1]])
    wh = cloth_mass / (linear_density * np.pi * radii**2 * ds)
    wh[fixed] = 0
    wc = np.ones(chart.shape)
    wc[[0, -1], :] = 0
    wc[:, [0, -1]] = 0
    ws = np.full_like(wc, 0.06)
    h = rest.copy()
    c = np.array(sheet, float, order="C")
    s = np.array(skin, float, order="C")
    old_h, old_c, old_s = h.copy(), c.copy(), s.copy()
    prior = rest, skin
    if follow_skin:
        mapping, factors = chart.mapping(rest[..., :2].reshape(-1, 2))
    dt = 1 / (fps * substeps)
    for frame, (goal, back) in enumerate(targets):
        if (
            goal.shape != rest.shape
            or back.shape != chart.shape
            or not np.isfinite(goal).all()
            or not np.isfinite(back).all()
        ):
            raise ValueError("invalid animated target")
        counts = np.zeros(4)
        if follow_skin:
            goal = goal.copy()
            displacement = (
                ((back - skin).ravel()[mapping] * factors).sum(axis=1).reshape(radii.shape)
            )
            displacement[:, 1] = displacement[:, 0]
            goal[..., 2] += displacement
        for step in range(substeps):
            t = (step + 1) / substeps
            target = prior[0] * (1 - t) + goal * t
            base = prior[1] * (1 - t) + back * t
            s, old_s = membrane(s, base, old_s, 0.45, 0.25), s
            anchored = sheet + (base - skin) if follow_skin else sheet
            c, old_c = membrane(c, anchored, old_c, 0.095, 0.42), c
            c -= 9.81 * dt**2 * wc
            c[wc == 0] = anchored[wc == 0]
            h, old_h = h + 0.76 * (h - old_h) + 0.19 * (target - h), h
            h[..., 2] -= 9.81 * dt**2
            h[fixed] = target[fixed] if follow_skin else rest[fixed]
            for _ in range(iterations):
                length_project(h, length, wh)
                ids, b = chart.mapping(h.reshape(-1, 3)[:, :2])
                # Positions are in C order. Commit the mass-coupled normal corrections.
                hz = h[..., 2].reshape(-1)
                top = c + half + ornament
                prior_z = hz.copy()
                counts[:2] += exchange(hz, top, ids, b, wh.ravel(), wc, radii.ravel())
                c[:] = top - half - ornament
                counts[2:] += support(c, s, wc, ws, half)
                # Coulomb cap on tangential sliding against the fixed XY chart.
                if friction:
                    slip = h[..., :2] - old_h[..., :2]
                    distance = np.maximum(1e-12, np.linalg.norm(slip, axis=2))
                    factor = np.minimum(
                        1, friction * (hz - prior_z).reshape(distance.shape) / distance
                    )
                    h[..., :2] -= slip * factor[..., None]
        prior = goal, back
        top = c + half + ornament
        lift = chart.clear(h, top, radii, fixed)
        # Remove residual stretch along the whole free length, then recheck every
        # crossed edge. Do not change the length of the pinned first segment.
        for _ in range(5):
            diff = np.diff(h[:, 1:], axis=1)
            arc = np.linalg.norm(diff, axis=-1)
            error = length[:, 1:].sum(axis=1) - arc.sum(axis=1)
            jac = (np.sum(diff[..., :2] ** 2, axis=-1) / np.maximum(arc, 1e-12)).sum(axis=1)
            scale = np.clip(error / np.maximum(jac, 1e-12), -0.025, 0.025)
            h[:, 2:, :2] += scale[:, None, None] * (h[:, 2:, :2] - h[:, 1:2, :2])
            lift = max(lift, chart.clear(h, top, radii, fixed))
            if abs(error).max() < 1e-7:
                break
        gap, _, _ = chart.gaps(h, top, radii)
        drift = np.linalg.norm(np.diff(h, axis=1), axis=-1).sum(axis=1) / length.sum(axis=1) - 1
        result = dict(
            frame=frame + 1,
            strands=len(h),
            hair_contacts=int(counts[0]),
            cloth_response_m=float(counts[1]),
            skin_contacts=int(counts[2]),
            skin_response_m=float(counts[3]),
            max_segment_projection_m=lift,
            min_hair_gap_m=float(gap.min()),
            min_body_gap_m=float((c - half - s).min()),
            max_length_drift=float(abs(drift).max()),
            max_root_error_m=float(abs(h[fixed] - (goal if follow_skin else rest)[fixed]).max()),
        )
        if (
            min(result["min_hair_gap_m"], result["min_body_gap_m"]) < -1e-8
            or result["max_root_error_m"] > 1e-9
        ):
            raise ValueError(f"unresolved contact or displaced root at frame {frame + 1}")
        yield h.copy(), c.copy(), s.copy(), result
