"""Load the bundled Metal exposure pass once per process. No project-supplied code."""

from __future__ import annotations

import ctypes as ct
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

_BASE = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def _library() -> ct.CDLL:
    if sys.platform != "darwin":
        raise RuntimeError("Metal exposure requires macOS")
    with TemporaryDirectory(prefix="astrally-shutter-") as directory:
        library = Path(directory) / "shutter.dylib"
        build = subprocess.run(
            [
                "/usr/bin/clang++",
                "-std=c++20",
                "-O3",
                "-fobjc-arc",
                "-dynamiclib",
                "-framework",
                "Foundation",
                "-framework",
                "Metal",
                str(_BASE / "shutter.mm"),
                "-o",
                str(library),
            ],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if build.returncode:
            raise RuntimeError(f"Metal shutter build failed: {build.stderr[-1500:]}")
        lib = ct.CDLL(str(library))
    lib.shutter_create.argtypes = [ct.c_uint] * 4 + [
        ct.c_float,
        ct.c_char_p,
        ct.c_void_p,
        ct.c_char_p,
    ]
    lib.shutter_create.restype = ct.c_void_p
    lib.shutter_run.argtypes = [ct.c_void_p] * 5 + [ct.c_char_p]
    lib.shutter_run.restype = ct.c_double
    lib.shutter_destroy.argtypes = [ct.c_void_p]
    lib.shutter_destroy.restype = None
    return lib


class MetalExposure:
    def __init__(self, size, flow_size, shutter, linear):
        self.lib = _library()
        self.message = ct.create_string_buffer(2048)
        shader = (_BASE / "shutter.metal").read_bytes()
        self.rgb_shape = (*size[::-1], 3)
        self.flow_shape = (*flow_size[::-1], 2)
        if linear.shape != (256,) or linear.dtype != np.float32 or not linear.flags.c_contiguous:
            raise ValueError("Expected a contiguous float32 sRGB lookup table")
        self.handle = self.lib.shutter_create(
            *size, *flow_size, shutter, shader, linear.ctypes.data, self.message
        )
        if not self.handle:
            raise RuntimeError(self.message.value.decode(errors="replace"))
        self.device = self.message.value.decode(errors="replace")
        self.gpu_ms = 0.0
        self.frames = 0

    def close(self):
        self.lib.shutter_destroy(self.handle)
        self.handle = None

    def apply(self, rgb, velocity, mask):
        if not self.handle or rgb.shape != self.rgb_shape or velocity.shape != self.flow_shape:
            raise ValueError("Invalid Metal shutter context or frame dimensions")
        if mask is not None:
            if mask.shape != self.rgb_shape[:2]:
                raise ValueError("Invalid protection mask dimensions")
            mask = np.ascontiguousarray(mask, dtype=np.uint8)
        rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
        velocity = np.ascontiguousarray(velocity, dtype=np.float32)
        output = np.empty_like(rgb)
        elapsed = self.lib.shutter_run(
            self.handle,
            rgb.ctypes.data,
            velocity.ctypes.data,
            None if mask is None else mask.ctypes.data,
            output.ctypes.data,
            self.message,
        )
        if elapsed < 0:
            raise RuntimeError(self.message.value.decode(errors="replace"))
        self.gpu_ms += elapsed
        self.frames += 1
        return output
