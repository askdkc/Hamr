"""Run in Blender with --python tools/benchmark_tint.py -- /path/to/original/build_avatar.py."""

import runpy
import statistics
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from astrally.scripts import build_avatar, tint  # noqa: E402


def main():
    baseline = runpy.run_path(sys.argv[sys.argv.index("--") + 1])["_shift_image_hsv"]
    image = bpy.data.images.new("bench", 1024, 1024, alpha=True, float_buffer=True)
    src = np.random.default_rng(42).random(len(image.pixels), dtype=np.float32)
    target = build_avatar._hex_to_hsv("#E8B87A")
    times = {"scalar": [], "numpy": [], "metal": []}

    def measure(name):
        image.pixels.foreach_set(src)
        image.update()
        # Fail the Metal benchmark if initialization or dispatch fell back to CPU.
        guard = (
            patch.object(tint, "_cpu", side_effect=AssertionError("Metal did not complete"))
            if name == "metal"
            else patch.object(tint, "_metal", return_value=None)
        )
        function = baseline if name == "scalar" else build_avatar._shift_image_hsv
        with guard:
            start = perf_counter()
            ok = function(bpy, image, target, 0.6)
            duration = perf_counter() - start
        if not ok:
            raise RuntimeError("empty tint")
        times[name].append(duration * 1000)
        result = np.empty_like(src)
        image.pixels.foreach_get(result)
        return result.reshape(-1, 4)

    cold = measure("metal")
    print("first Metal call (ms)", times["metal"].pop())
    for i in range(6):
        order = list(times)
        if i % 2:
            order.reverse()
        offset = i // 2
        outputs = {name: measure(name) for name in order[offset:] + order[:offset]}
        a, b = outputs["scalar"], outputs["metal"]
        np.testing.assert_array_equal(cold, b)
        np.testing.assert_array_equal(a[:, 3], b[:, 3])
        np.testing.assert_allclose(a, b, atol=2e-6, rtol=0)
        np.testing.assert_allclose(a, outputs["numpy"], atol=1e-7, rtol=0)
    print("max absolute error", np.max(np.abs(a - b)))
    for name, samples in times.items():
        print(name, "ms", samples, "median", statistics.median(samples))
    print("ratio", statistics.median(times["scalar"]) / statistics.median(times["metal"]))


if __name__ == "__main__":
    main()
