"""Single-valued rigid backing for cloth, sampled in the current world XY."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

VERSION = "astrally.cloth-backstop/1"
PIN_TOLERANCE = 1e-8


@dataclass(frozen=True)
class Backstop:
    x0: float
    y0: float
    dx: float
    dy: float
    grid: np.ndarray
    clearance: float

    def ceiling(self, xy):
        xy = np.asarray(xy, dtype=np.float64)
        uv = (xy - [self.x0, self.y0]) / [self.dx, self.dy]
        ny, nx = self.grid.shape
        # Round-off on the outer right/top sample must not turn it into a hole.
        ok = np.all((uv >= -1e-10) & (uv <= [nx - 1 + 1e-10, ny - 1 + 1e-10]), axis=-1)
        clipped = np.clip(uv, [0.0, 0.0], [nx - 1.0, ny - 1.0])
        base = np.minimum(np.floor(clipped).astype(int), [nx - 2, ny - 2])
        ix, iy = base.T
        s, t = (clipped - base).T
        z = np.column_stack(
            (
                self.grid[iy, ix],
                self.grid[iy, ix + 1],
                self.grid[iy + 1, ix],
                self.grid[iy + 1, ix + 1],
            )
        )
        valid = np.isfinite(z)
        ceiling = np.full(len(xy), np.inf)
        full = ok & valid.all(axis=1)
        weights = np.column_stack(((1 - s) * (1 - t), s * (1 - t), (1 - s) * t, s * t))
        ceiling[full] = np.sum(z[full] * weights[full], axis=1)
        partial = ok & ~full & valid.any(axis=1)
        ceiling[partial] = np.min(np.where(valid[partial], z[partial], np.inf), axis=1)
        return ceiling - self.clearance

    def violation(self, vertices):
        return vertices[:, 2] - self.ceiling(vertices[:, :2])

    def check_pins(self, vertices, pinned):
        if np.any(self.violation(vertices[pinned]) > PIN_TOLERANCE):
            raise ValueError("cloth backstop intersects a fixed pin")

    def project(self, vertices, mass):
        zmax = self.ceiling(vertices[:, :2])
        selected = (mass > 0) & (vertices[:, 2] > zmax)
        levels = vertices[selected, 2] - zmax[selected]
        vertices[selected, 2] = zmax[selected]
        return int(np.count_nonzero(selected)), float(levels.sum())


def read_backstop(row):
    expected = {"version", "x0", "y0", "dx", "dy", "nx", "ny", "values_z_m", "clearance_m"}
    if set(row) != expected or row["version"] != VERSION:
        raise ValueError("unsupported or unexpected cloth backstop schema")
    nx, ny = row["nx"], row["ny"]
    if (
        type(nx) is not int
        or type(ny) is not int
        or not (2 <= nx <= 2048 and 2 <= ny <= 2048 and nx * ny <= 400_000)
    ):
        raise ValueError("invalid cloth backstop grid size")
    values = row["values_z_m"]
    if (
        not isinstance(values, list)
        or len(values) != nx * ny
        or not all(
            v is None or (type(v) in (int, float) and math.isfinite(v) and abs(v) <= 10)
            for v in values
        )
    ):
        raise ValueError("invalid row-major cloth backstop values")
    x0, y0, dx, dy, c = (row[k] for k in ("x0", "y0", "dx", "dy", "clearance_m"))
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (x0, y0, dx, dy, c)) or not (
        -10 <= x0 <= 10
        and -10 <= y0 <= 10
        and 1e-5 <= dx <= 1
        and 1e-5 <= dy <= 1
        and 0 <= c <= 0.05
        and x0 + dx * (nx - 1) <= 10
        and y0 + dy * (ny - 1) <= 10
    ):
        raise ValueError("invalid cloth backstop bounds or clearance")
    a = np.asarray(values, dtype=float).reshape(ny, nx)
    if not np.isfinite(a).any():
        raise ValueError("cloth backstop contains no occupied cells")
    a.setflags(write=False)
    return Backstop(x0, y0, dx, dy, a, c)
