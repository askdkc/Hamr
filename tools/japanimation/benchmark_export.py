"""Compare complete CPU exports. Check decoded NPZ data, graph and PNGs outside the timer."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from astrally.movie.project import read_json, sha256


def verify(take, frames_only):
    report = read_json(take / "report.json")
    if len(report["frames"]) != 30 or report["device"] != "cpu":
        raise ValueError("Expected 30 CPU frames")
    if report["graph_sha256"] != sha256(take / "strokes.json"):
        raise ValueError("Stroke graph changed")
    frames = [report["graph_sha256"]]
    arrays = []
    for row in report["frames"]:
        if row["missing"] or row["minimum_area2"] <= 0:
            raise ValueError("Invalid take")
        stem = f"frame-{row['frame']:06d}"
        digest = sha256(take / "frames" / (stem + ".png"))
        if digest != row["sha256"]:
            raise ValueError("PNG changed")
        frames.append(digest)
        if frames_only:
            continue
        for key in ("appearance", "passes"):
            path = take / key / (stem + ".npz")
            if sha256(path) != row[key + "_sha256"]:
                raise ValueError("Archive changed")
            with np.load(path, allow_pickle=False) as bundle:
                for name in sorted(bundle.files):
                    a = bundle[name]
                    arrays.append(
                        (name, a.dtype.str, a.shape, hashlib.sha256(a.tobytes()).hexdigest())
                    )
    return frames, arrays


def run(args):
    base = None
    modes = {
        "baseline": [],
        "fast": ["--fast-export"],
        "frames": ["--fast-export", "--frames-only"],
    }
    if args.coherent:
        for flags in modes.values():
            flags.append("--coherent")
    samples = {m: [] for m in modes}
    for i in range(6):
        for name in list(modes) if i % 2 == 0 else list(modes)[::-1]:
            with TemporaryDirectory(dir=args.out.parent) as tmp:
                take = Path(tmp) / "take"
                cmd = [
                    str(Path(sys.executable).parent / "astrally"),
                    "direct",
                    "continuous",
                    str(args.recipe),
                    str(take),
                    "--native",
                    "60",
                    "--device",
                    "cpu",
                    "--geometry",
                    str(args.geometry),
                    "--world",
                    str(args.world),
                    *modes[name],
                ]
                start = perf_counter()
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, timeout=300)
                wall = perf_counter() - start
                frames, arrays = verify(take, name == "frames")
                if base is None:
                    base = frames, arrays
                if frames != base[0] or (name != "frames" and arrays != base[1]):
                    raise ValueError(f"Output mismatch {i} {name}")
                print(i, name, wall, flush=True)
                if i:
                    samples[name].append(wall)
    return dict(
        coherent=args.coherent,
        seconds=samples,
        median_s={m: float(np.median(s)) for m, s in samples.items()},
        warmups=1,
        verified_arrays_per_full_run=len(base[1]),
        recipe=sha256(args.recipe),
        geometry=sha256(args.geometry / "geometry.json"),
        world=sha256(args.world / "report.json"),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recipe", "geometry", "world", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--coherent", action="store_true")
    args = parser.parse_args()
    with args.out.open("x") as f:
        json.dump(run(args), f, indent=2)
