"""Matched compute diagnostics, independent of any film or character."""

import argparse
from contextlib import nullcontext
from statistics import median
from time import perf_counter

import numpy as np

from astrally.finish.composite import blur
from astrally.finish.storage import write
from astrally.surface import groom_ir, hair_cloth
from astrally.surface.hair_cloth_gpu import Projector


def measure(function):
    function()
    times = []
    for _ in range(3):
        start = perf_counter()
        result = function()
        times.append(perf_counter() - start)
    return result, median(times)


def main():
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--metal", action="store_true")
    args = parser.parse_args()
    if args.report.exists():
        raise FileExistsError(args.report)
    packet = groom_ir.generate(
        groom_ir.normalize_profile(
            {"guide_points": 6, "length_mm": 130.0, "diameter_mm": 0.25, "curl": 0.25}
        ),
        2,
        4,
        12,
    )
    panel = hair_cloth.cloth_data(hair_cloth.demo_panel(packet))
    pixels = np.random.default_rng(7).random((1080, 1920, 3), dtype=np.float32)
    report = {}
    for backend in ["cpu", "metal"] if args.metal else ["cpu"]:
        img, image_time = measure(lambda backend=backend: blur(pixels, 4, backend))
        with Projector() if backend == "metal" else nullcontext() as gpu:

            def simulate(gpu=gpu):
                rows = list(
                    hair_cloth.simulate(
                        packet,
                        panel,
                        frames=11,
                        substeps=2,
                        iterations=3,
                        precise=True,
                        friction=0.25,
                        hair_accel=(0.0, 0.0, -3.5),
                        guides_only=True,
                        projector=gpu,
                    )
                )
                return (
                    np.stack([np.vstack((h.reshape(-1, 3), c)) for h, c, _ in rows]),
                    sum(d["contacts"] for _, _, d in rows),
                )

            (state, hits), contact_time = measure(simulate)
            if not hits or (gpu and not gpu.dispatches):
                raise ValueError("No contact workload")
            if backend == "cpu":
                baseline, ref = img, state
            report[backend] = dict(
                blur_seconds=image_time,
                world_seconds=contact_time,
                contacts=hits,
                device=gpu.device if gpu else "CPU",
                max_pixel_delta=float(np.abs(img - baseline).max()),
                max_position_delta_m=float(np.linalg.norm(state - ref, axis=2).max()),
            )
    write(args.report, report)
    print(report)


if __name__ == "__main__":
    main()
