"""Compare warm local 4x processing with the recorded Model S outputs and timings."""

import hashlib
import json
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from astrally.production.upscale import Upscaler

# Median seconds from three reference runs on the M6. See docs/Upscale.md.
REFERENCE = {
    960: (16.334478, 16.431617, "97c90f34a32becbf2704d1b9f27c22e23584ca7ab89243f90465716d2cb0f1e8"),
    1920: (
        73.803259,
        74.184520,
        "13d7cbba4b6636600539fe58305f028fce20277e090506c981dfba18fec6d8d4",
    ),
}


def measure(width, folder, engine):
    height = width * 9 // 16
    source = folder / f"{width}.png"
    asset = Path(__file__).resolve().parents[1] / "docs/assets/eyes-v1.png"
    with Image.open(asset) as eyes:
        eyes.crop((0, 0, 1472, 828)).resize((width, height), Image.Resampling.BICUBIC).save(source)
    steps, totals = [], []
    engine.run(source, folder / "warm.png")
    for index in range(11):
        target = folder / f"warm-{index}.png"
        report = engine.run(source, target)
        steps.append(report["inference_ms"])
        totals.append(report["total_ms"])
        target.unlink()
    times = []
    for index in range(3):
        target = folder / f"single-{index}.png"
        start = perf_counter()
        subprocess.run(
            [sys.executable, "-m", "astrally.cli", "upscale", "run", source, target],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        times.append((perf_counter() - start) * 1000)
    step, total = statistics.median(steps), statistics.median(totals)
    ref_step, ref_total, digest = REFERENCE[width]
    for saved in (folder / "warm.png", target):
        with Image.open(saved) as result:
            assert result.size == (width * 4, height * 4)
            if hashlib.sha256(np.asarray(result).tobytes()).hexdigest() != digest:
                raise ValueError("RGB differs from the reference. Check input and Pillow version.")
    return {
        "source": [width, height],
        "output": [4 * width, 4 * height],
        "rgb_sha256": digest,
        "inference_ms": step,
        "warm_file_ms": total,
        "fresh_cli_ms": statistics.median(times),
        "inference_vs_recorded_m6": ref_step * 1000 / step,
        "warm_file_vs_recorded_m6": ref_total * 1000 / total,
    }


if __name__ == "__main__":
    engine = Upscaler()
    for width in REFERENCE:
        with tempfile.TemporaryDirectory() as temp:
            print(json.dumps(measure(width, Path(temp), engine)), flush=True)
