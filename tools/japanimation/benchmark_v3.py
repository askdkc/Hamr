"""Clock a pinned short take, checking all rendered frames outside the timer."""

import argparse
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256


def run(args):
    shots = []
    artwork = None
    client = Path(sys.executable).parent / "astrally"
    fields = ["curve_s", "deform_s", "fields_s", "raster_s", "serialization_s"]
    for i in range(6):
        with TemporaryDirectory(dir=args.out.parent) as work:
            take = Path(work) / "pass"
            argv = [
                str(client),
                "direct",
                "continuous",
                str(args.recipe),
                str(take),
                "--geometry",
                str(args.geometry),
                "--world",
                str(args.world),
                "--native",
                "60",
                "--device",
                args.device,
            ]
            start = perf_counter()
            subprocess.run(argv, check=True, capture_output=True, timeout=300)
            elapsed = perf_counter() - start
            report = read_json(take / "report.json")
            rows = report["frames"]
            if len(rows) != 30 or any(r["missing"] or r["minimum_area2"] <= 0 for r in rows):
                raise ValueError("Incomplete or structurally invalid take")
            outputs = []
            for frame in rows:
                for sub, ext, key in (
                    ("frames", "png", "sha256"),
                    ("appearance", "npz", "appearance_sha256"),
                    ("passes", "npz", "passes_sha256"),
                ):
                    path = take / sub / f"frame-{frame['frame']:06d}.{ext}"
                    if frame[key] != sha256(path):
                        raise ValueError("Output hash mismatch")
                    outputs.append(frame[key])
            if artwork is None:
                artwork = outputs
            if artwork != outputs:
                raise ValueError("Non-deterministic take")
            if i:
                shots.append(
                    dict(wall_s=elapsed, **{key: sum(row[key] for row in rows) for key in fields})
                )
    return dict(
        device=args.device,
        runs=shots,
        median={k: float(np.median([r[k] for r in shots])) for k in shots[0]},
        warmup=1,
        verified_hashes=len(artwork),
        physics="reused",
        recipe_sha256=sha256(args.recipe),
        geometry_sha256=sha256(args.geometry / "geometry.json"),
        world_sha256=sha256(args.world / "report.json"),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("recipe", "geometry", "world", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--device", choices=["cpu", "metal"], default="cpu")
    args = parser.parse_args()
    save(args.out, run(args))
