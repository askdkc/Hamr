"""Compare first-time zero-degree movie builds from a directory of finished 4K frames."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from astrally.movie.project import read_json, sha256


def build(source: Path, frames: Path, out: Path, fps: int) -> tuple[float, dict]:
    env = dict(os.environ, PYTHONPATH=str(source.resolve()), PYTHONDONTWRITEBYTECODE="1")
    start = time.perf_counter()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "astrally.cli",
            "direct",
            "smooth",
            str(frames),
            str(out),
            "--fps",
            str(fps),
            "--shutter",
            "0",
        ],
        check=True,
        env=env,
        stdout=subprocess.DEVNULL,
        cwd=out.parent,
    )
    elapsed = time.perf_counter() - start
    return elapsed, read_json(out / "report.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path, help="Directory containing frame-NNNNNN.png")
    parser.add_argument("baseline", type=Path, help="Previous src directory")
    parser.add_argument(
        "--candidate", type=Path, default=Path(__file__).resolve().parents[2] / "src"
    )
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    paths = sorted(args.frames.resolve().glob("frame-*.png"))
    if not paths or args.runs < 1:
        parser.error("Expected frames and a positive run count")
    sources = {"baseline": args.baseline, "candidate": args.candidate}
    for source in sources.values():
        if not (source / "astrally/cli.py").is_file():
            parser.error(f"Expected an Astrally source tree: {source}")
    pins = []
    for path in paths:
        with Image.open(path) as image:
            if image.size != (3840, 2160):
                parser.error(f"Expected a UHD image: {path}")
        pins.append(sha256(path))
    samples: dict[str, list[float]] = {name: [] for name in sources}
    expected = None
    for i in range(args.runs):
        for name in sources if i % 2 == 0 else reversed(sources):
            with TemporaryDirectory() as temp:
                elapsed, report = build(
                    sources[name], args.frames.resolve(), Path(temp) / "take", args.fps
                )
                if pins != [row["source_sha256"] for row in report["frames"]]:
                    raise ValueError("Input frames changed")
                playback = report["playback"]
                if expected is None:
                    expected = playback
                if playback != expected or playback["frames"] != len(pins):
                    raise ValueError("Decoded sequence or frame clock changed")
                samples[name].append(elapsed)
    speedup = statistics.median(samples["baseline"]) / statistics.median(samples["candidate"])
    print(
        json.dumps(
            dict(
                playback=expected,
                seconds=samples,
                speedup=speedup,
                start=paths[0].name,
                end=paths[-1].name,
                sources={k: sha256(p / "astrally/direct/shutter.py") for k, p in sources.items()},
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
