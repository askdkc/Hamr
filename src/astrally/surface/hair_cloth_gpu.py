"""Explicit Metal contact projector (CPU broad/narrow phase and bulk integration)."""

from __future__ import annotations

import ctypes as ct
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np


def _ptr(a):
    return a.ctypes.data_as(ct.POINTER(ct.c_float))


_load_lock = Lock()
_library = None


def _contact_library():
    # Objective-C keeps native classes registered for the process lifetime.
    # Load one library even when parallel shots request their first projector.
    global _library
    with _load_lock:
        if _library is not None:
            return _library
        if sys.platform != "darwin" or not (clang := shutil.which("clang++")):
            raise RuntimeError("explicit Metal contact solve requires macOS and clang++")
        root = Path(__file__).resolve().parent
        with TemporaryDirectory(prefix="astrally-hair-contact-") as work:
            lib = Path(work) / "contact.dylib"
            p = subprocess.run(
                [
                    clang,
                    "-std=c++20",
                    "-O2",
                    "-fobjc-arc",
                    "-dynamiclib",
                    "-framework",
                    "Foundation",
                    "-framework",
                    "Metal",
                    str(root / "hair_cloth_metal.mm"),
                    "-o",
                    str(lib),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
            if p.returncode:
                raise RuntimeError(p.stderr.decode(errors="replace")[-3000:])
            library = ct.CDLL(str(lib))
            library.hc_open.argtypes = [
                ct.c_char_p,
                ct.c_char_p,
                ct.c_size_t,
                ct.c_char_p,
                ct.c_size_t,
            ]
            library.hc_open.restype = ct.c_void_p
            library.hc_close.argtypes = [ct.c_void_p]
            library.hc_close.restype = None
            fl = ct.POINTER(ct.c_float)
            library.hc_project.argtypes = [
                ct.c_void_p,
                fl,
                ct.c_uint,
                fl,
                ct.c_uint,
                fl,
                fl,
                fl,
                ct.c_uint,
                fl,
                ct.c_char_p,
                ct.c_size_t,
            ]
            library.hc_project.restype = ct.c_int
            doubles = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
            ints = np.ctypeslib.ndpointer(np.int32, flags="C_CONTIGUOUS")
            library.hc_scan.argtypes = [
                doubles,
                doubles,
                doubles,
                ct.c_uint,
                doubles,
                doubles,
                ct.c_uint,
                ct.c_double,
                ints,
                ints,
            ]
            library.hc_scan.restype = ct.c_int
        _library = library
        return library


class Projector:
    def __enter__(self):
        self.lib = _contact_library()
        self.dispatches = 0
        self.contacts = 0
        root = Path(__file__).resolve().parent
        name, error = ct.create_string_buffer(256), ct.create_string_buffer(3000)
        self.handle = self.lib.hc_open(
            str(root / "hair_cloth_metal.metal").encode(), name, len(name), error, len(error)
        )
        if not self.handle:
            raise RuntimeError(error.value.decode(errors="replace"))
        self.device = name.value.decode()
        return self

    def __exit__(self, *exc):
        if self.handle:
            self.lib.hc_close(self.handle)
            self.handle = None

    def scan(self, points, prev, radius, faces, old_faces, cell):
        n, m = len(points), len(faces)
        if (
            points.shape != (n, 3)
            or prev.shape != points.shape
            or radius.shape != (n,)
            or faces.shape != (m, 3, 3)
            or old_faces.shape != faces.shape
            or not 0 < n <= 1024
            or not 0 < m <= 900
        ):
            raise ValueError("Invalid swept contact buffers")
        counts = np.empty(n, np.int32)
        pairs = np.empty((n * m, 2), np.int32)
        size = self.lib.hc_scan(points, prev, radius, n, faces, old_faces, m, cell, counts, pairs)
        if size < 0:
            raise ValueError("contact broadphase cell footprint exceeded")
        return counts, pairs[:size]

    def project(self, h, c, wh, wc, contacts):
        """Greedy color constraint conflicts, then dispatch each disjoint batch."""
        dh = dc = 0.0
        count = 0
        for batch in batches_for(contacts):
            raw = []
            for idx, face, a, b, n, limit in batch:
                ii = idx if len(idx) == 2 else [idx[0], idx[0]]
                aa = a if len(a) == 2 else [1.0, 0.0]
                raw.append([*ii, *face, *aa, *b, *n, limit])
            host = [np.array(x, dtype=np.float32, order="C") for x in (h, c, wh, wc, raw)]
            result = np.empty((len(batch), 3), np.float32)
            error = ct.create_string_buffer(3000)
            rc = self.lib.hc_project(
                self.handle,
                _ptr(host[0]),
                len(h),
                _ptr(host[1]),
                len(c),
                *(_ptr(x) for x in host[2:]),
                len(batch),
                _ptr(result),
                error,
                len(error),
            )
            if rc or not np.isfinite(result).all():
                raise RuntimeError(error.value.decode(errors="replace") or "Metal contact failed")
            self.dispatches += 1
            self.contacts += len(batch)
            for (idx, face, a, b, _, _), k in zip(batch, result, strict=True):
                if not np.any(k):
                    continue
                count += 1
                ha, cb = a * wh[idx], b * wc[face]
                h[idx] += ha[:, None] * k
                c[face] -= cb[:, None] * k
                dh += float(np.linalg.norm(k) * ha.sum())
                dc += float(np.linalg.norm(k) * cb.sum())
        return count, dh, dc


def batches_for(contacts):
    batches = []
    for item in contacts:
        idx, face, *_ = item
        for a, used_h, used_c in batches:
            if not used_h.intersection(idx) and not used_c.intersection(face):
                a.append(item)
                used_h.update(idx)
                used_c.update(face)
                break
        else:
            batches.append(([item], set(idx), set(face)))
    return [items for items, _, _ in batches]
