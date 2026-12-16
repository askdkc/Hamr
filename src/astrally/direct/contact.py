"""Fused CPU constraint sweeps for validated moving world guides."""

import ctypes as ct
from functools import lru_cache

import numpy as np

from .host_cache import compiled_host


@lru_cache(maxsize=1)
def _library():
    with compiled_host("contact") as binary:
        step = ct.CDLL(str(binary)).project_step
    arr = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
    indices = np.ctypeslib.ndpointer(np.int32, flags="C_CONTIGUOUS")
    step.argtypes = [
        arr,
        arr,
        arr,
        ct.c_int,
        ct.c_int,
        arr,
        indices,
        ct.c_int,
        arr,
        ct.c_int,
        ct.c_int,
        arr,
    ]
    step.restype = ct.c_int
    return step


def native_step(h, c, wh, wc, stations, anchors, triangles, groups, dt, iterations):
    step = _library()
    mass = np.concatenate((wh, wc)).astype(float)
    radius = np.array([r for _, _, r in anchors])
    faces = np.ascontiguousarray(triangles, dtype=np.int32)
    if (
        faces.ndim != 2
        or faces.shape[1] != 3
        or faces.min() < 0
        or faces.max() >= len(c)
        or len(h) % stations
        or len(radius) != 2 * len(h) - len(h) // stations
    ):
        raise ValueError("Invalid native contact topology")
    edges = []
    for offset, group in zip((0, len(h)), groups, strict=True):
        for a, b, length, alpha in group:
            i, j = a + offset, b + offset
            edges.append(np.column_stack((i, j, length, mass[i] + mass[j] + alpha / dt**2)))
    links = np.ascontiguousarray(np.vstack(edges), dtype=float)
    if links[:, :2].min() < 0 or links[:, :2].max() >= len(mass):
        raise ValueError("Invalid native distance indices")
    x = np.empty((len(mass), 3))
    prev = np.empty_like(x)

    def project(ph, pc, losses, steps=iterations):
        x[: len(h)], x[len(h) :] = h, c
        prev[: len(h)], prev[len(h) :] = ph, pc
        stats = np.zeros(4)
        result = step(
            x,
            prev,
            mass,
            len(h),
            stations,
            radius,
            faces,
            len(faces),
            links,
            len(links),
            steps,
            stats,
        )
        if result == -2:
            raise ValueError("cloth starts on a pinned hair attachment")
        if result:
            raise ValueError("Native contact broadphase footprint exceeded")
        h[:], c[:] = x[: len(h)], x[len(h) :]
        for key, value in zip(
            ("candidates", "contacts", "hair_correction_m", "cloth_correction_m"),
            stats,
            strict=True,
        ):
            losses[key] += float(value)

    return project
