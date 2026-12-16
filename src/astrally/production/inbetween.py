"""Expose hand-keyed joint or Bezier controls. Render downstream in the original ink engine."""

import argparse
import ctypes
import json
from contextlib import contextmanager, nullcontext
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np


def native_function(lib):
    expose = ctypes.CDLL(str(Path(lib).resolve())).expose
    ptr = np.ctypeslib.ndpointer
    floats = ptr(dtype=np.float32, ndim=2, flags="C_CONTIGUOUS")
    expose.argtypes = [
        floats,
        floats,
        ptr(np.int32, 1, flags="C_CONTIGUOUS"),
        ptr(np.uint8, 1, flags="C_CONTIGUOUS"),
        *([ctypes.c_int] * 3),
        floats,
    ]
    expose.restype = ctypes.c_int
    return expose


class Track:
    def __init__(self, frames, keys, cuts=(0,)):
        if type(frames) is not int or not 0 < frames <= 1000000:
            raise ValueError("invalid frame count")
        times = [k["frame"] for k in keys]
        if (
            not times
            or any(type(i) is not int for i in times)
            or times != sorted(set(times))
            or times[0] != 0
            or times[-1] != frames - 1
        ):
            raise ValueError("use distinct ordered keys at both ends of the timeline")
        if not cuts or cuts[0] != 0 or list(cuts) != sorted(set(cuts)):
            raise ValueError("cuts must start at zero and increase")
        if any(type(i) is not int or i not in times or (i and i - 1 not in times) for i in cuts):
            raise ValueError("key both sides of every cut")
        self.t = np.asarray(times, dtype=np.int32)
        self.v = np.asarray([k["values"] for k in keys], dtype=np.float32)
        if self.v.ndim != 2 or not self.v.shape[1] or not np.isfinite(self.v).all():
            raise ValueError("expected finite control vectors of equal length")
        self.m = np.asarray(
            [k.get("velocity", np.zeros_like(self.v[0])) for k in keys], dtype=np.float32
        )
        if self.m.shape != self.v.shape or not np.isfinite(self.m).all():
            raise ValueError("invalid velocity")
        if any(type(k.get("hold", False)) is not bool for k in keys):
            raise ValueError("hold must be boolean")
        self.h = np.asarray([k.get("hold", False) for k in keys], dtype=np.uint8)
        self.out = np.empty((frames, self.v.shape[1]), dtype=np.float32)

    def sample(self, kernel):
        if kernel(
            self.v, self.m, self.t, self.h, len(self.t), self.v.shape[1], len(self.out), self.out
        ):
            raise ValueError("native sampler rejected track")
        return self.out

    def scalar(self):
        # Plain Python arithmetic is also useful for checking roundoff on the native path.
        data, velocity, t = self.v.tolist(), self.m.tolist(), self.t.tolist()
        for i, a in enumerate(data):
            yield a
            if i == len(data) - 1:
                break
            span = t[i + 1] - t[i]
            for offset in range(1, span):
                if self.h[i]:
                    yield a
                    continue
                u = offset / span
                w, left, right = (
                    u * u * (3 - 2 * u),
                    u * (1 - u) ** 2 * span,
                    -u * u * (1 - u) * span,
                )
                yield [
                    x + w * (y - x) + left * p + right * q
                    for x, y, p, q in zip(a, data[i + 1], velocity[i], velocity[i + 1], strict=True)
                ]


def benchmark(track, kernel):
    expected = np.array(list(track.scalar()))
    actual = track.sample(kernel)
    delta = float(np.max(np.abs(expected - actual)))
    if not np.allclose(expected, actual, rtol=2e-6, atol=1e-4):
        raise ValueError(f"numeric mismatch {delta}")

    def bench(fn, count):
        durations = []
        for _ in range(5):
            begin = perf_counter()
            for _ in range(count):
                fn()
            durations.append((perf_counter() - begin) / count)
        return median(durations)

    scalar = bench(lambda: list(track.scalar()), 2)
    native = bench(lambda: track.sample(kernel), 300)
    return dict(
        scalar_ms=scalar * 1000,
        native_ms=native * 1000,
        speedup=scalar / native,
        max_error=delta,
        scope="pose controls only, excluding drawing and encoding",
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--lib", help="Trusted local library (default: build packaged C++20)")
    cli.add_argument("--bench", action="store_true")
    args = cli.parse_args()
    obj = json.loads(args.input.read_text())
    track = Track(obj["frames"], obj["keys"], obj.get("cuts", [0]))
    library = nullcontext(native_function(args.lib)) if args.lib else bundled_kernel()
    with library as kernel:
        np.save(args.output, track.sample(kernel))
        if args.bench:
            print(json.dumps(benchmark(track, kernel)))


@contextmanager
def bundled_kernel():
    """Build only the bundled kernel, never a library specified by shot data."""
    import subprocess
    import tempfile

    source = Path(__file__).with_name("curves.cpp")
    with tempfile.TemporaryDirectory() as work:
        lib = Path(work) / "curves.so"
        result = subprocess.run(
            ["c++", "-std=c++20", "-O3", "-shared", "-fPIC", str(source), "-o", str(lib)],
            capture_output=True,
            text=True,
        )
        if result.returncode:
            raise RuntimeError(f"Cannot compile control sampler: {result.stderr[-1000:]}")
        yield native_function(lib)


def sample_controls(track):
    with bundled_kernel() as kernel:
        result = track.sample(kernel)
    if not np.isfinite(result).all():
        raise ValueError("control interpolation produced non-finite values")
    if not np.array_equal(result[track.t], track.v):
        raise ValueError("control interpolation changed a key")
    return result


if __name__ == "__main__":
    main()
