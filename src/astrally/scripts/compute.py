"""Optional local Metal kernels with a shared command queue and synchronous readback."""

from __future__ import annotations

import ctypes as ct
import hashlib
import logging
import math
import mmap
import os
import platform
import struct
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np

_lock = Lock()


def _host():
    # ctypes releases the GIL during compilation and command submission.
    with _lock:
        return _load()


@lru_cache(maxsize=1)
def _load():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return None
    source = Path(__file__).with_suffix(".m")
    cache = Path(os.environ.get("ASTRALLY_METAL_HOME", Path.home() / ".cache/astrally/metal"))
    try:
        shader = source.with_suffix(".metal").read_bytes()
        key = hashlib.sha256(source.read_bytes() + shader).hexdigest()[:20]
        library = cache / f"compute-{key}.dylib"
        if not library.is_file():
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=cache) as work:
                target = Path(work) / "compute.dylib"
                subprocess.run(
                    [
                        "/usr/bin/clang",
                        "-dynamiclib",
                        "-fobjc-arc",
                        "-O3",
                        "-framework",
                        "Foundation",
                        "-framework",
                        "Metal",
                        str(source),
                        "-o",
                        str(target),
                    ],
                    capture_output=True,
                    check=True,
                    timeout=45,
                )
                target.replace(library)
        host = ct.CDLL(str(library.resolve()))
        host.prepare.argtypes = [ct.c_char_p]
        host.prepare.restype = ct.c_char_p
        host.compute.argtypes = [
            ct.c_char_p,
            *([ct.c_void_p, ct.c_size_t] * 4),
            ct.c_size_t,
            ct.c_size_t,
        ]
        host.compute.restype = ct.c_int
        device = host.prepare(shader)
        if device:
            host.device_name = device.decode()
            return host
    except (OSError, AttributeError, subprocess.SubprocessError) as exc:
        logging.getLogger(__name__).warning("Metal initialization failed: %s", exc)
        return None
    return None


def available() -> bool:
    """Avoid allocating GPU-only inputs on machines without Metal."""
    return _host() is not None


def dispatch(name, a, b, params, shape, dtype, threads, group=128, *, device="auto"):
    """Return a completed array or None for automatic CPU fallback."""
    if device == "mlx":
        from astrally.core.mlx_backend import geometry

        return geometry(name, a, b, params, shape, dtype, threads)
    if device not in ("auto", "cpu", "metal"):
        raise ValueError("Expected auto, cpu or metal")
    if device == "cpu":
        return None
    host = _host()
    if host is not None:
        if not (0 < len(params) <= 4096 and threads > 0 and group > 0):
            raise ValueError("Invalid Metal dispatch dimensions")
        a, b = np.ascontiguousarray(a), np.ascontiguousarray(b)
        length = math.prod(shape) * np.dtype(dtype).itemsize
        page = mmap.PAGESIZE
        capacity = ((length + page - 1) // page) * page
        try:
            storage = mmap.mmap(-1, capacity)
        except (OSError, MemoryError):
            if device == "auto":
                return None
            raise
        out = np.ndarray(shape, dtype, buffer=storage)
        status = host.compute(
            name.encode(),
            a.ctypes.data,
            a.nbytes,
            b.ctypes.data,
            b.nbytes,
            out.ctypes.data,
            capacity,
            params,
            len(params),
            threads,
            group,
        )
        if status == 0:
            return out
        if device == "metal":
            raise ValueError(f"Metal {name} failed (status {status})")
    if device == "metal":
        raise ValueError("Metal unavailable. Check Apple silicon, compiler and GPU access")
    return None


def probe() -> str | None:
    """Report the native device only after a verified computation and readback."""
    pixels = np.arange(8 * 8 * 3, dtype=np.uint8).reshape(-1, 3)
    sums = dispatch("moments", pixels, pixels, struct.pack("2I", 8, 8), (5, 3), np.uint32, 1)
    if sums is None:
        return None
    total = pixels.sum(axis=0)
    squares = (pixels.astype(np.uint32) ** 2).sum(axis=0)
    if np.array_equal(sums, [total, total, squares, squares, squares]):
        return _host().device_name
    return None
