"""Compare completed, warm CPU and Metal work on identical inputs. No downloads."""

import argparse
import json
import statistics
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image, ImageChops, ImageOps

from astrally.core.portrait_qa import _distance, sample_lines, trace_distance
from astrally.harness.comparison import similarity
from astrally.production import opencv_accel
from astrally.production.contours import (
    _contour,
    _distances,
    _mean_distance,
    compare_ids,
    overlay_pixels,
)
from astrally.production.fit import _initial_score
from astrally.production.inspect import _emission_ids
from astrally.production.upscale import Upscaler
from astrally.production.volume import View, fuse
from astrally.scripts.compute import _host
from astrally.surface import catalog, dynamics, groom_ir


def measure(name, run, *, tolerance=0.0):
    """Time each backend once for warm-up and seven more times, alternating order."""
    samples = {"cpu": [], "metal": []}
    worst = 0.0
    for i in range(8):
        outputs = {}
        for device in ("cpu", "metal") if i % 2 == 0 else ("metal", "cpu"):
            start = perf_counter()
            outputs[device] = run(device)
            elapsed = (perf_counter() - start) * 1000
            if i:
                samples[device].append(round(elapsed, 4))
        if tolerance:
            error = float(np.max(abs(outputs["cpu"] - outputs["metal"])))
            if not error <= tolerance:
                raise ValueError(f"{name} diverged by {error} m")
            worst = max(worst, error)
        elif not np.array_equal(outputs["cpu"], outputs["metal"]):
            raise ValueError(f"{name} outputs differ")
    median = {k: statistics.median(v) for k, v in samples.items()}
    print(
        json.dumps(
            dict(
                work=name,
                device=_host().device_name,
                samples_ms=samples,
                median_ms=median,
                speedup=median["cpu"] / median["metal"],
                max_error=worst,
            )
        ),
        flush=True,
    )


def main() -> None:
    """Measure kernels including host preparation, allocation, synchronization and readback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "cases",
        nargs="*",
        default=["trace", "fit", "masks", "ssim", "contour", "motion", "upscale", "fusion"],
    )
    args = parser.parse_args()
    if not _host():
        parser.error("Apple silicon Metal device and local compiler required")
    path = Path(__file__).resolve().parents[1] / "docs/assets/eyes-v1.png"
    with Image.open(path) as image:
        atlas = image.convert("RGB")
    plate = atlas.crop((0, 0, 1472, 828)).resize((1920, 1080), Image.Resampling.BICUBIC)
    for case in args.cases:
        benchmark(case, atlas, plate)


def benchmark(case, atlas, plate):
    """Prepare one workload outside the timed region."""
    if case == "trace":
        # A continuous high-resolution outline and a displaced sampled curve.
        t = np.linspace(0, 2 * np.pi, 32768, endpoint=False)
        unit = np.column_stack((np.cos(t), np.sin(t)))
        reference = 4096 + unit * (3200 + 300 * np.sin(21 * t))[:, None]
        measured = reference + np.array([2.5, -1.25])
        measure(
            "32768 x 32768 one-way trace distance",
            lambda d: _distance(reference, measured, device=d),
        )
    elif case == "trace-report":
        t = np.linspace(0, 2 * np.pi, 513)
        unit = np.column_stack((np.cos(t), np.sin(t)))
        lines = [(4096 + unit * (3200 + 300 * np.sin(21 * t))[:, None]).tolist()]
        pixels = np.floor(sample_lines(lines) + [2.5, -1.25])
        # A rendered contour has one sample per pixel center, in row order.
        boundary = np.unique(pixels[:, ::-1], axis=0)[:, ::-1] + 0.5
        measure(
            "512-segment bidirectional trace report",
            lambda d: trace_distance(lines, boundary, device=d),
        )
    elif case == "fit":
        art = plate.convert("RGBA")
        art.putalpha(plate.convert("L"))
        capture = ImageChops.offset(art, 1, 0)
        measure("1920x1080 RGBA initial fit", lambda d: _initial_score(art, capture, device=d))
    elif case == "masks":
        rgb = np.asarray(plate)
        measure("1920x1080 emission IDs", lambda d: _emission_ids(rgb, device=d))
        ref = _emission_ids(rgb, device="cpu")
        got = ref.copy()
        got[:, 1:] = ref[:, :-1]
        measure("1920x1080 ID overlay", lambda d: overlay_pixels(ref, got, device=d))
        measure("1920x1080 silhouette metrics", lambda d: compare_ids(ref, got, device=d))
    elif case == "ssim":
        shifted = ImageChops.offset(plate, 1, 0)
        measure("1920x1080 RGB SSIM", lambda d: similarity(plate, shifted, device=d))
    elif case == "contour":
        # A registered mask translated three pixels, with a clear border.
        mask = np.asarray(atlas.convert("L").resize((2952, 4180))) < 140
        source = _contour(np.pad(mask, 4))
        target = np.roll(source, 3, axis=1)
        measure(
            "2960x4188 one-way contour distance",
            lambda d: _mean_distance(source, target, device=d),
        )
    elif case == "opencv":
        if not opencv_accel.probe():
            raise ValueError("Build the optional astrally.production.opencv_accel bridge first")
        mask = np.zeros((1080, 1920), bool)
        mask[128:962, 218:311] = True
        indices = np.flatnonzero(np.roll(mask, 533, axis=1))[::16]
        measure(
            "distant columns",
            lambda d: (
                _distances(mask, indices) if d == "cpu" else opencv_accel.distances(mask, indices)
            ),
        )
        for shape in [(1080, 1920, 3), (2160, 3840, 3), (2160, 3840)]:
            _orientation(shape)
    elif case == "fusion":
        y, x = np.mgrid[-256:256, -256:256]
        alpha = np.clip(180.1 - np.hypot(x, y), 0, 1)
        cameras = {i: View(azimuth=45 * i) for i in range(8)}
        args = (cameras, dict.fromkeys(cameras, alpha), [0, 0, 0], 1.0, 80, {})
        measure("80 cubed, eight-view fusion and mesh", lambda d: fuse(*args, device=d))
    elif case == "upscale":
        engines = {device: Upscaler(device) for device in ("cpu", "metal")}
        pixels = np.asarray(plate)
        measure("1920x1080 RGB 4x inference", lambda d: engines[d].infer(pixels))
    elif case == "motion":
        profile = dict(groom_ir.normalize_profile(catalog.get("ringlet")), guide_points=16)
        packet = groom_ir.generate(profile, 4, 1024, 1024)

        def simulate(device):
            return np.stack(list(dynamics.frames(packet, count=8, guides_only=True, device=device)))

        measure("1024 guides x 16 points x 8 frames", simulate, tolerance=1e-5)
    else:
        raise ValueError(f"unknown benchmark {case!r}")


def _orientation(shape):
    pixels = np.random.default_rng(12).integers(0, 256, shape, dtype=np.uint8)
    image = Image.fromarray(pixels)
    image.getexif()[274] = 6
    measure(
        f"EXIF 6 {shape}",
        lambda d: (
            np.asarray(ImageOps.exif_transpose(image))
            if d == "cpu"
            else opencv_accel.orient(np.asarray(image), 6)
        ),
    )


if __name__ == "__main__":
    main()
