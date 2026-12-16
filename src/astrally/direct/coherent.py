"""Interval trajectories for registered strokes and residual paint correspondence."""

from functools import lru_cache

import numpy as np


def shape_path(first, last, u):
    """Interpolate a similarity in log space and the residual in its rotating frame."""
    x, y = (p[:, 0] + 1j * p[:, 1] for p in (first, last))
    a, b = x - x.mean(), y - y.mean()
    scale = np.vdot(a, b) / max(1e-9, np.vdot(a, a).real)
    if not 0.25 <= abs(scale) <= 4:
        return first + u[..., None] * (last - first)
    z = (
        (1 - u) * x.mean()
        + u * y.mean()
        + np.exp(u * np.log(scale)) * ((1 - u) * a + u * b / scale)
    )
    return np.stack((z.real, z.imag), axis=-1)


@lru_cache(maxsize=32)
def smoother(n):
    # Minimise displacement from the geometric guide and first/second differences
    # of the residual with hard zero endpoints. Factor once per interval length.
    basis = np.eye(n)[:, 1:-1]
    d1 = np.diff(basis, axis=0)
    d2 = np.diff(d1, axis=0)
    matrix = np.eye(n - 2) + 0.35 * d1.T @ d1 + 2.5 * d2.T @ d2
    return np.linalg.solve(matrix, np.eye(n - 2))


def smooth_residual(values):
    n = len(values) + 2
    if n <= 128:
        return smoother(n) @ values
    # With zero endpoints the second-difference matrix is the negative
    # Dirichlet Laplacian. The odd extension diagonalizes both penalties
    # without a dense inverse for long exposures.
    extended = np.zeros((2 * (n - 1), values.shape[1]))
    extended[1 : n - 1] = values
    extended[n:] = -values[::-1]
    eigen = 4 * np.sin(np.arange(n) * np.pi / (2 * (n - 1))) ** 2
    spectrum = np.fft.rfft(extended, axis=0)
    spectrum /= (1 + 0.35 * eigen + 2.5 * eigen**2)[:, None]
    return np.fft.irfft(spectrum, axis=0)[1 : n - 1]


def interval(stroke, mesh, a, b):
    ticks = range(a, b + 1)
    guide = np.stack([stroke.between(mesh, a, b, t) for t in ticks])
    if b - a < 2 or a not in stroke.samples or b not in stroke.samples:
        return guide
    u = np.linspace(0, 1, len(ticks))[:, None]
    linear = guide[:1] + u[..., None] * (guide[-1:] - guide[:1])
    path = linear
    if stroke.id.endswith("/ink") or "/guide_" in stroke.id:
        path = shape_path(guide[0], guide[-1], u)
    residual = (guide - linear)[1:-1]
    filtered = smooth_residual(residual.reshape(len(ticks) - 2, -1))
    guide[1:-1] = path[1:-1] + filtered.reshape(residual.shape)
    return guide


def solve(strokes, mesh, schedule, protected):
    result = []
    for row in schedule:
        a, b = row["start"], row["end"]
        result.append(
            {
                sid: interval(s, mesh, a, b)
                for sid, s in strokes.items()
                if s.owner in row["parts"]
                and row["parts"][s.owner]["event"] == "persist"
                and (a, s.owner) not in protected
            }
        )
    return result


def register(first, second):
    """Refine the two projected material charts only over a short residual distance."""
    import cv2

    def guide(p):
        image = cv2.resize(p, (p.shape[1] // 2, p.shape[0] // 2), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
        return cv2.addWeighted(gray, 0.75, image[:, :, 3], 0.25, 0)

    a, b = guide(first), guide(second)
    solver = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    solver.setFinestScale(0)
    fwd = solver.calc(a, b, None)
    back = solver.calc(b, a, None)
    # A disagreement is weak evidence at a disocclusion. Fit a smoothly
    # varying local offset from neighbours supported in both directions.
    error = fwd + back
    confidence = 1 / (1 + 0.16 * np.sum(error * error, axis=2))
    weight = cv2.GaussianBlur(confidence, (0, 0), 2.8)
    weighted = cv2.GaussianBlur((fwd - back) * confidence[:, :, None], (0, 0), 2.8)
    delta = weighted / np.maximum(weight[:, :, None], 0.38)
    # Drop large, unstable displacements while preserving subpixel corrections.
    delta /= np.sqrt(1 + np.sum(delta * delta, axis=2, keepdims=True) / 400)
    return cv2.resize(delta, first.shape[1::-1])


def paint(first, second, u, choice, hidden, locked):
    import ctypes as ct

    from .continuous import check_materials
    from .sakuga_render import _arr, _i, _library

    a, x = first[:2]
    b, y = second[:2]
    check_materials(a, b, x, y, choice, hidden)
    if locked.shape != hidden.shape or not 0 <= u <= 1:
        raise ValueError("Invalid material interval")
    delta = register(a, b)
    color = np.empty_like(a)
    labels = np.empty_like(x)
    byte, index, flag = map(_arr, (np.uint8, np.uint32, np.bool_))
    native = _library(False).registered_paint
    native.argtypes = [
        _i,
        _i,
        ct.c_float,
        byte,
        byte,
        index,
        index,
        _arr(np.float32),
        flag,
        flag,
        flag,
        byte,
        index,
    ]
    native.restype = None
    native(x.shape[1], x.shape[0], u, a, b, x, y, delta, choice, hidden, locked, color, labels)
    return color, labels
