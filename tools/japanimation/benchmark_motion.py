"""Interleave two complete registered exports, verifying all arrays and PNGs."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from benchmark_export import verify

from astrally.movie.project import sha256


def run(args):
    client = Path(sys.executable).parent / "astrally"
    expected = None
    seconds = {"baseline": [], "accelerated": []}
    for trial in range(6):
        for name in list(seconds)[:: (-1 if trial % 2 else 1)]:
            with TemporaryDirectory(dir=args.out.parent) as tmp:
                take = Path(tmp) / "take"
                cmd = [
                    client,
                    "direct",
                    "continuous",
                    args.recipe,
                    take,
                    "--geometry",
                    args.geometry,
                    "--world",
                    args.world,
                    "--native",
                    "60",
                    "--device",
                    "cpu",
                    "--coherent",
                    "--flow-model",
                    args.model,
                    "--paint-profile",
                    args.profile,
                    "--trusted-flow-library",
                    args.library,
                ]
                if name == "accelerated":
                    cmd += ["--fast-export"]
                env = os.environ.copy()
                if name == "baseline" and args.baseline_src:
                    env["PYTHONPATH"] = str(args.baseline_src)
                start = perf_counter()
                subprocess.run(cmd, check=True, env=env, stdout=subprocess.DEVNULL, timeout=300)
                elapsed = perf_counter() - start
                result = verify(take, False)
                if expected is None:
                    expected = result
                if result != expected:
                    raise ValueError(f"Diverged on {trial} {name}")
                if trial:
                    seconds[name].append(elapsed)
                print(trial, name, elapsed, flush=True)
    medians = {k: float(np.median(v)) for k, v in seconds.items()}
    return dict(
        seconds=seconds,
        median_s=medians,
        speedup=medians["baseline"] / medians["accelerated"],
        warmups=1,
        arrays=len(expected[1]),
        pngs=len(expected[0]) - 1,
        model=sha256(args.model),
        library=sha256(args.library),
        recipe=sha256(args.recipe),
        profile=sha256(args.profile),
        geometry=sha256(args.geometry / "geometry.json"),
        world=sha256(args.world / "report.json"),
        baseline_src=str(args.baseline_src),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("recipe", "geometry", "world", "model", "library", "profile", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--baseline-src", type=Path)
    args = p.parse_args()
    with args.out.open("x") as f:
        json.dump(run(args), f, indent=2)
