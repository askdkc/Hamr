"""Small geometry QA primitives for manually traced contours and rendered ID passes.

Use a single frozen similarity transform per view across all candidates. Results
are expressed in the trace coordinate system. No image model or network required.
"""

import struct

import numpy as np

from astrally.scripts.compute import available, dispatch


def sample_lines(lines):
    """Sample every defined polyline at approximately one-pixel intervals."""
    parts = []
    for line in lines:
        points = np.asarray(line, dtype=float)
        if (
            points.ndim != 2
            or points.shape[1] != 2
            or len(points) < 2
            or not np.isfinite(points).all()
        ):
            raise ValueError("Expected a finite 2-D polyline with at least two points")
        delta = np.diff(points, axis=0)
        norms = np.linalg.norm(delta, axis=1)
        # Dot-product rounding at half pixels can change the sample count.
        for i in np.flatnonzero(abs(norms % 1 - 0.5) <= np.spacing(norms) * 2):
            norms[i] = np.linalg.norm(delta[i])
        lengths = np.maximum(1, np.rint(norms)).astype(np.int64)
        # Match np.linspace(endpoint=False), including its denormal step path.
        steps = delta / lengths[:, None]
        if np.any(steps == 0):
            for a, b, n in zip(points[:-1], points[1:], lengths, strict=True):
                parts.append(np.linspace(a, b, n, endpoint=False))
        else:
            starts = lengths.cumsum() - lengths
            indices = np.repeat(np.arange(len(lengths)), lengths)
            offsets = np.arange(len(indices)) - starts[indices]
            parts.append(
                points.take(indices, axis=0) + offsets[:, None] * steps.take(indices, axis=0)
            )
        parts.append(points[-1:])
    if not parts:
        raise ValueError("Empty target")
    return np.concatenate(parts)


def dilate(mask):
    padded = np.pad(mask, 1, mode="constant")
    h, w = mask.shape
    return np.logical_or.reduce([padded[y : y + h, x : x + w] for y in range(3) for x in range(3)])


def contour(mask, exclude=None):
    """Foreground boundary, with optional exclusions such as an adjacent iris."""
    edge = mask & dilate(~mask)
    if exclude is not None:
        edge &= ~dilate(exclude)
    return np.argwhere(edge)[:, ::-1] + 0.5


def _distance(a, b, *, device="auto"):
    if not len(a) or not len(b):
        raise ValueError("Missing contour")
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("Non-finite contour")
    if device not in ("auto", "cpu", "metal", "mlx"):
        raise ValueError("Expected auto, cpu, metal or mlx")
    if device in ("metal", "mlx") or (
        device == "auto" and len(a) * len(b) >= 500_000 and available()
    ):
        if (
            a.dtype == b.dtype == np.float64
            and a.shape[1:] == b.shape[1:] == (2,)
            and len(b) < 2**30
            and len(a) < 2**32
        ):
            result = _metal_distance(a, b, device)
            if result is not None:
                return result
        elif device in ("metal", "mlx"):
            raise ValueError("Metal trace search requires float64 coordinate pairs")
    return _cpu_distance(a, b)


def _metal_distance(a, b, device):
    # Quantizing a stroke to pixel centers can give many consecutive copies
    # of one point. Drop only exact target duplicates before checking ties.
    changed = (b[1:, 0] != b[:-1, 0]) | (b[1:, 1] != b[:-1, 1])
    if not changed.all():
        b = b[np.r_[True, changed]]
    scale = max(1.0, abs(a.min()), abs(a.max()), abs(b.min()), abs(b.max()))
    if scale > 1e15:
        if device in ("metal", "mlx"):
            raise ValueError("Trace coordinates outside Metal range")
        return None
    # Group raster contours in 32px cells. Sorting only affects pruning
    # efficiency, so cells can share a sort key on very large canvases.
    if len(b) >= 1024 and np.all(b[1:, 1] >= b[:-1, 1]):
        cells = np.floor(b / 32).astype(np.int64)
        order = np.argsort(cells[:, 1] * 65536 + cells[:, 0], kind="stable")
        b = b.take(order, axis=0)
    # Bound absolute error from float32 input conversion, subtraction, dot
    # product and square root on both sides of a pruning comparison.
    guard = 32 * np.finfo(np.float32).eps * scale
    starts = np.arange(0, len(b), 32)
    blocks = len(starts)
    groups = (blocks + 15) // 16
    data = np.empty((2 * (groups + blocks) + len(b), 2), np.float32)
    low = np.minimum.reduceat(b, starts, axis=0)
    high = np.maximum.reduceat(b, starts, axis=0)
    coarse = np.arange(0, blocks, 16)
    data[: 2 * groups : 2] = np.minimum.reduceat(low, coarse, axis=0)
    data[1 : 2 * groups : 2] = np.maximum.reduceat(high, coarse, axis=0)
    fine = data[2 * groups :]
    fine[: 2 * blocks : 2] = low
    fine[1 : 2 * blocks : 2] = high
    fine[2 * blocks :] = b
    candidates = dispatch(
        "trace_nearest",
        a.astype(np.float32),
        data,
        struct.pack("If", len(b), guard),
        (len(a), 2),
        np.uint32,
        len(a),
        device=device,
    )
    if candidates is None:
        return None
    primary, alternate = candidates.T
    delta = a - b.take(primary, axis=0)
    best = delta[:, 0] ** 2 + delta[:, 1] ** 2
    tied = (alternate != primary) & (alternate < len(b))
    if tied.any():
        delta = a[tied] - b[alternate[tied]]
        best[tied] = np.minimum(best[tied], delta[:, 0] ** 2 + delta[:, 1] ** 2)
    # A third candidate may tie. Recheck every possible block in float64,
    # using the actual distance to the first candidate as an upper bound.
    ambiguous = np.flatnonzero(alternate == len(b))
    if len(ambiguous) > 64:
        # Dense ties are cheaper as one bounded batch than a Python loop.
        result = np.sqrt(best)
        result[ambiguous] = _cpu_distance(a[ambiguous], b)
        return result
    for i in ambiguous:
        gap = np.maximum(np.maximum(low - a[i], a[i] - high), 0)
        possible = gap[:, 0] ** 2 + gap[:, 1] ** 2 <= best[i]
        for start in starts[possible]:
            delta = a[i] - b[start : start + 32]
            best[i] = min(best[i], (delta[:, 0] ** 2 + delta[:, 1] ** 2).min())
    return np.sqrt(best)


def _cpu_distance(a, b):
    # Stream both axes for large eye and hair masks.
    result = []
    for i in range(0, len(a), 256):
        p = a[i : i + 256]
        best = np.full(len(p), np.inf)
        for j in range(0, len(b), 2048):
            q = b[j : j + 2048]
            dd = (p[:, 0, None] - q[:, 0]) ** 2 + (p[:, 1, None] - q[:, 1]) ** 2
            best = np.minimum(best, dd.min(axis=1))
        result.extend(np.sqrt(best))
    return np.asarray(result)


def trace_distance(lines, boundary, margin=12, *, device="auto"):
    """Mean and 90th percentile trace-to-visible-edge, plus a local reverse statistic."""
    p = sample_lines(lines)
    x, y = boundary.T
    low = np.array([p[:, 0].min(), p[:, 1].min()]) - margin
    high = np.array([p[:, 0].max(), p[:, 1].max()]) + margin
    inside = (x >= low[0]) & (x <= high[0]) & (y >= low[1]) & (y <= high[1])
    q = boundary if inside.all() else boundary[inside]
    dist = _distance(p, q, device=device)
    reverse = _distance(q, p, device=device)
    return dict(
        mean=float(dist.mean()),
        p90=float(np.percentile(dist, 90)),
        n=len(p),
        reverse=float(reverse.mean()),
        within5=float(np.mean(dist <= 5)),
    )


def coverage(mask, points, radius=2):
    """Sample the foreground fraction around signed probes in image coordinates."""
    result = []
    if not isinstance(radius, int) or not 0 <= radius <= 32:
        raise ValueError("Expected a radius from 0 to 32")
    for x, y, expected in points:
        x, y = int(np.floor(x)), int(np.floor(y))
        if expected not in (0, 1) or not (
            radius <= x < mask.shape[1] - radius and radius <= y < mask.shape[0] - radius
        ):
            raise ValueError("Invalid expected value or probe outside image")
        area = mask[y - radius : y + radius + 1, x - radius : x + radius + 1]
        result.append(
            dict(
                x=x,
                y=y,
                want=int(expected),
                fraction=float(area.mean()),
                match=bool((area.mean() > 0.5) == bool(expected)),
            )
        )
    return result


def crossing(front, back, tolerance=1e-5):
    """Check the depth order of two surfaces on registered orthographic rays.

    Distances increase away from the camera. Use NaN for misses. A probe with
    no common visible sample supplies no evidence for the desired ordering.
    """
    a, b = np.asarray(front, float), np.asarray(back, float)
    if a.shape != b.shape or not np.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Expected matching ray grids and a nonnegative tolerance")
    overlap = np.isfinite(a) & np.isfinite(b)
    distances = b[overlap] - a[overlap]
    count = int(overlap.sum())
    return dict(
        samples=count,
        front=int((distances > tolerance).sum()),
        min_margin=float(distances.min()) if count else None,
        mean_margin=float(distances.mean()) if count else None,
        ordered=bool(count and (distances > tolerance).all()),
    )
