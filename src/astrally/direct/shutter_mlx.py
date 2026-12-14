"""MLX launchers for the same optical flow and linear compositing passes as shutter.mm."""

from functools import lru_cache
from pathlib import Path
from time import perf_counter

import numpy as np

from astrally.core.mlx_backend import runtime


@lru_cache(maxsize=7)
def _kernel(shader, name, inputs, outputs, body):
    header = Path(__file__).with_name(shader + ".metal").read_text()
    return runtime().fast.metal_kernel(
        name="astrally_" + name,
        input_names=inputs.split(),
        output_names=outputs.split(),
        header="#define ASTRALLY_MLX\n" + header,
        source=body,
    )


def _flow(name, inputs, output, args, arrays, size, shape, dtype, parent=None):
    mx = runtime()
    w, h = size
    params = mx.array([w, h, *(parent or size), int(parent is None), 0], mx.uint32)
    grid = ((w + 3) // 4, (h + 3) // 4, 2) if name == "matchPatches" else (w, h, 2)
    pos = "thread_position_in_grid"
    if name == "reduceLuma":
        grid = (w, h, 1)
        pos += ".xy"
    call = f"{name}At(*((constant FlowLevel*)params), {args}, {pos});"
    kernel = _kernel("flow", name, "params " + inputs, output, call)
    return kernel(
        inputs=[params, *arrays],
        grid=grid,
        threadgroup=(8, 8, 1),
        output_shapes=[shape],
        output_dtypes=[dtype],
    )[0]


class MLXExposure:
    def __init__(self, size, flow_size, shutter, linear, track=False):
        if not (
            min(size) >= 16
            and max(size) <= 8192
            and min(flow_size) >= 16
            and max(flow_size) <= 1024
            and 0 <= shutter <= 360
        ):
            raise ValueError("Invalid MLX exposure dimensions or shutter")
        if linear.shape != (256,) or linear.dtype != np.float32:
            raise ValueError("Expected a float32 sRGB lookup table")
        mx = runtime()
        self.version = mx.__version__
        self.device = mx.device_info()["device_name"]
        self.size, self.flow_size = size, flow_size
        self.shutter = shutter
        self.track = track
        self.lut = mx.array(linear)
        self.pairs = self.frames = 0
        self.flow_ms = self.wall_ms = 0.0

    def estimate(self, a, b):
        if not self.track or a.shape != self.flow_size[::-1] or b.shape != a.shape:
            raise ValueError("Invalid MLX tracking context or frame dimensions")
        begin = perf_counter()
        mx = runtime()
        w, h = self.flow_size
        levels = [mx.array(np.stack((a, b), axis=-1), mx.uint8)]
        while min(w, h) >= 24 and len(levels) < 6:
            parent = w, h
            w, h = (w + 1) // 2, (h + 1) // 2
            levels.append(
                _flow(
                    "reduceLuma",
                    "src",
                    "dst",
                    "(device const uchar2*)src, (device uchar2*)dst",
                    [levels[-1]],
                    (w, h),
                    (h, w, 2),
                    mx.uint8,
                    parent,
                )
            )
        prior = mx.zeros((16,), mx.float32)
        parent = None
        for level in reversed(levels):
            h, w, _ = level.shape
            prior = _flow(
                "matchPatches",
                "luma prior",
                "matches",
                "(device const uchar2*)luma, (device const float2*)prior, (device float2*)matches",
                [level, prior],
                (w, h),
                (2, (h + 3) // 4, (w + 3) // 4, 2),
                mx.float32,
                parent,
            )
            parent = w, h
        weighted = _flow(
            "checkFlow",
            "luma matches",
            "weighted",
            "(device const uchar2*)luma, (device const float2*)matches, (device float4*)weighted",
            [levels[0], prior],
            (w, h),
            (2, h, w, 4),
            mx.float32,
        )
        fields = _flow(
            "filterFlow",
            "weighted",
            "fields",
            "(device const float4*)weighted, (device float2*)fields",
            [weighted],
            (w, h),
            (2, h, w, 2),
            mx.float32,
        )
        result = np.asarray(fields)
        self.flow_ms += 1000 * (perf_counter() - begin)
        self.pairs += 1
        return result[0], result[1]

    def apply(self, rgb, velocity, mask):
        mx = runtime()
        begin = perf_counter()
        w, h = self.size
        fw, fh = self.flow_size
        if self.lut is None or rgb.shape != (h, w, 3) or velocity.shape != (fh, fw, 2):
            raise ValueError("Invalid MLX exposure frame dimensions")
        if mask is not None and mask.shape != (h, w):
            raise ValueError("Invalid protection mask dimensions")
        params = mx.array(
            [w, h, fw, fh, np.float32(self.shutter).view(np.uint32).item(), int(mask is not None)],
            mx.uint32,
        )
        protection = mx.zeros((16,), mx.uint8) if mask is None else mx.array(mask, mx.uint8)
        settings = "*((constant Settings*)params)"
        pos = "thread_position_in_grid.xy"
        shape = _kernel(
            "shutter",
            "shapeMotion",
            "params flow",
            "trail",
            f"shapeMotionAt({settings}, (device const float2*)flow, (device float2*)trail, {pos});",
        )
        (trail,) = shape(
            inputs=[params, mx.array(velocity, mx.float32)],
            grid=(fw, fh, 1),
            threadgroup=(16, 16, 1),
            output_shapes=[velocity.shape],
            output_dtypes=[mx.float32],
        )
        prepare = _kernel(
            "shutter",
            "prepareMotion",
            "params trail mask",
            "motion maxima",
            f"prepareMotionAt({settings}, (device const float2*)trail, mask, "
            f"(device float2*)motion, (device atomic_uint*)maxima, {pos});",
        )
        motion, maxima = prepare(
            inputs=[params, trail, protection],
            grid=(w, h, 1),
            threadgroup=(16, 16, 1),
            init_value=0,
            output_shapes=[(h, w, 2), (max(16, ((h + 255) // 256) * ((w + 255) // 256)),)],
            output_dtypes=[mx.float32, mx.uint32],
        )
        integrate = _kernel(
            "shutter",
            "integrateShutter",
            "params rgb mask motion maxima lut",
            "out",
            f"integrateShutterAt({settings}, (device const packed_uchar3*)rgb, mask, "
            "(device const float2*)motion, (device const float*)maxima, "
            f"(device packed_uchar3*)out, lut, {pos});",
        )
        (out,) = integrate(
            inputs=[params, mx.array(rgb, mx.uint8), protection, motion, maxima, self.lut],
            grid=(w, h, 1),
            threadgroup=(16, 16, 1),
            output_shapes=[rgb.shape],
            output_dtypes=[mx.uint8],
        )
        result = np.asarray(out)
        self.wall_ms += 1000 * (perf_counter() - begin)
        self.frames += 1
        return result

    def close(self):
        self.lut = None
        self.track = False
