"""Bound all schooling trajectories on the physics clock with fixed working memory."""

import ctypes
import math
from pathlib import Path
from time import perf_counter

import numpy as np

from astrally.direct.host_cache import compiled_host

from .observe import sample_count
from .runtime import sample


def _cpu(rows, p, env, hz, duration, steps):
    bounds = rows.copy()
    bounds[:, 4:7] = rows[:, :3]
    bounds[:, 7] = rows[:, 6]
    for i in range(1, steps + 1):
        xyz = sample(rows, p, env, min(i / hz, duration))[:, :3]
        np.minimum(bounds[:, :3], xyz, out=bounds[:, :3])
        np.maximum(bounds[:, 4:7], xyz, out=bounds[:, 4:7])
    return bounds


def _metal(rows, p, hz, duration, steps):
    motion = p["motion"]
    vx, vy, vz = p["velocity"]
    settings = np.array(
        [
            vx + motion["speed"],
            vy,
            vz,
            motion["amplitude"],
            math.tau / motion["period"],
            hz,
            duration,
            steps,
        ],
        dtype=np.float32,
    )
    floats = np.ctypeslib.ndpointer(dtype=np.float32, flags="C_CONTIGUOUS")
    with compiled_host("school") as binary:
        kernel = ctypes.CDLL(str(binary)).sweep_school
        shader = Path(__file__).parents[1] / "direct/school.metal"
        kernel.argtypes = [ctypes.c_char_p, floats, ctypes.c_uint, floats, floats]
        kernel.restype = ctypes.c_int
        bounds = np.empty_like(rows)
        error = kernel(shader.read_bytes(), rows, len(rows), settings, bounds)
    if error:
        raise RuntimeError(f"school Metal sweep failed at stage {error}")
    return bounds


def sweep(root, world, hz, device):
    duration = world["duration"]
    steps = sample_count(duration, hz)
    result = {}
    for key, p in world["prototypes"].items():
        if (p["motion"] or {}).get("kind") != "school":
            continue
        chunks = [c for c in world["chunks"] if c["prototype"] == key]
        if sum(c["count"] for c in chunks) * steps > 500_000_000:
            raise ValueError("use a shorter duration for the full school sweep")
        rows = np.concatenate([np.fromfile(root / c["file"], "<f4").reshape(-1, 8) for c in chunks])
        start = perf_counter()
        if device == "metal":
            bounds = _metal(rows, p, hz, duration, steps)
        else:
            bounds = _cpu(rows, p, world["environment"], hz, duration, steps)
        elapsed = perf_counter() - start
        if not np.isfinite(bounds).all() or not np.array_equal(bounds[:, 7], rows[:, 6]):
            raise ValueError("invalid trajectory bounds or instance order")
        # Check independent lanes against the render sampler before accepting a native pass.
        error = 0.0
        if device == "metal":
            stride = max(len(rows) // 64, 1)
            reference = _cpu(rows[::stride], p, world["environment"], hz, duration, steps)
            error = float(np.max(np.abs(reference - bounds[::stride])))
            if error > 1e-4:
                raise ValueError(f"{key}: Metal trajectory mismatch of {error} m")
        result[key] = dict(
            device=device,
            instances=len(rows),
            samples=steps + 1,
            minimum_m=bounds[:, :3].min(axis=0).tolist(),
            maximum_m=bounds[:, 4:7].max(axis=0).tolist(),
            elapsed_s=elapsed,
            probe_error_m=error,
        )
    if not result:
        raise ValueError("a school sweep requires fauna.school")
    return result
