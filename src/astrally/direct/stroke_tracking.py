"""Opt-in correspondence for registered, unbranched polylines."""

import numpy as np

from .curves3 import correspond, resample


def _check(points, closed, other=None):
    """Reject intersections, T-junctions and retraced segments before sampling."""
    a, b = points[:-1], points[1:]
    if np.any(np.linalg.norm(b - a, axis=1) < 1e-7):
        raise ValueError("Duplicate stroke station")

    def cross(u, v):
        return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]

    segments = points if other is None else other
    for i, (p, q) in enumerate(zip(segments[:-1], segments[1:], strict=True)):
        d = q - p
        if other is None:
            if i and abs(cross(d, a[i] - a[i - 1])) < 1e-8 and d @ (a[i] - a[i - 1]) < 0:
                raise ValueError("Retraced stroke")
            stop = len(a) - int(closed and i == 0)
            u, v = a[i + 2 : stop], b[i + 2 : stop]
        else:
            u, v = a, b
        overlap = np.all(np.maximum(p, q) >= np.minimum(u, v), axis=1) & np.all(
            np.maximum(u, v) >= np.minimum(p, q), axis=1
        )
        if np.any(
            overlap
            & (cross(d, u - p) * cross(d, v - p) <= 0)
            & (cross(v - u, p - u) * cross(v - u, q - u) <= 0)
        ):
            raise ValueError("Stroke crossing or branch requires manual registration")


def track(master):
    previous = {}
    for key in master.drawings:
        paths = {}
        for name, raw in key.contours.items():
            stroke = master.strokes[name]
            if not stroke.samples:
                continue
            path = np.asarray(raw, float)
            if len(path) > 4096:
                raise ValueError("Use up to 4096 tracking stations")
            if stroke.closed and not np.array_equal(path[0], path[-1]):
                path = np.vstack((path, path[0]))
            _check(path, stroke.closed)
            for other in paths.setdefault(stroke.part, []):
                _check(path, stroke.closed, other)
            paths[stroke.part].append(path)
            ref = previous.get(name)
            if stroke.closed:
                if len(path) < 4:
                    raise ValueError("A closed guide requires at least three points")
                points = resample(path[:-1], stroke.samples)
                if ref is not None:
                    points = correspond(ref, points)
            else:
                arc = np.r_[0.0, np.linalg.norm(np.diff(path, axis=0), axis=1).cumsum()]
                grid = np.linspace(0, arc[-1], stroke.samples)
                points = np.column_stack([np.interp(grid, arc, col) for col in path.T])
                if ref is not None and np.linalg.norm(ref - points[::-1]) < np.linalg.norm(
                    ref - points
                ):
                    points = points[::-1]
            previous[name] = points
            if stroke.closed:
                points = np.vstack((points, points[0]))
            key.contours[name] = points.tolist()
