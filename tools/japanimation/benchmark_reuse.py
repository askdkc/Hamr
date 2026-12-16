"""Compare full and incremental RIFE takes on the same registered keys (requires Metal)."""

import argparse
import json
import statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image, ImageDraw

from astrally.direct import cli, rife
from astrally.movie.project import read_json, sha256


def fixture(keys: Path, pairs: int) -> None:
    keys.mkdir()
    ideals = []
    for i in range(pairs + 1):
        path = keys / f"frame-{2 * i:06d}.png"
        image = Image.new("RGBA", (128, 128))
        x = 24 + i % 48
        ImageDraw.Draw(image).ellipse((x, 20, x + 40, 108), fill=(255, 70, 30, 255))
        image.save(path)
        if i % 2 == 0:
            ideals.append(
                dict(
                    frame=2 * i,
                    path=path.name,
                    sha256=sha256(path),
                    approved_by="technical fixture",
                    protect="marker",
                )
            )
    (keys / "character.json").write_text(json.dumps(dict(character="marker", ideals=ideals)))


def run(parser, root, name, mode):
    out = root / name
    argv = [
        "direct",
        "inbetween",
        str(root / "keys"),
        str(out),
        "--fps",
        "24",
        "--character",
        "marker",
    ]
    if mode == "batch":
        argv.append("--batch")
    if mode == "reuse":
        argv.extend(["--reuse", str(root / "seed")])
    args = parser.parse_args(argv)
    start = perf_counter()
    rife.command(args)
    elapsed = perf_counter() - start
    report = read_json(out / "report.json")
    frames = [sha256(path) for path in sorted((out / "frames").glob("*.png"))]
    if frames != [row["sha256"] for row in report["frames"]]:
        raise RuntimeError("Output digest mismatch")
    return elapsed, report, frames


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--pairs", type=int, default=24)
    options.add_argument("--runs", type=int, default=5)
    args = options.parse_args()
    if args.pairs < 1 or args.runs < 1:
        options.error("Use positive counts")
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    with TemporaryDirectory() as temp:
        root = Path(temp)
        fixture(root / "keys", args.pairs)
        seed, initial, expected = run(parser, root, "seed", "full")
        print(json.dumps({"seed_seconds": seed, "engine": initial["execution"]}), flush=True)
        methods = ["full", "batch", "reuse"]
        totals: dict[str, list[float]] = {m: [] for m in methods}
        intervals: dict[str, list[float]] = {m: [] for m in methods}
        for i in range(args.runs):
            for mode in methods if i % 2 == 0 else reversed(methods):
                elapsed, report, frames = run(parser, root, f"take-{i}-{mode}", mode)
                if (
                    frames != expected
                    or len(frames) != args.pairs * 2 + 1
                    or report["reused"] != args.pairs * (mode == "reuse")
                    or report["execution"]["pairs"] != args.pairs * (mode != "reuse")
                ):
                    raise RuntimeError(f"{mode}: inference count or PNG mismatch")
                totals[mode].append(elapsed)
                intervals[mode].append(report["execution"]["seconds"])
            print(json.dumps({m: totals[m][-1] for m in methods}), flush=True)
        for scope, values in (("command", totals), ("pairs", intervals)):
            baseline = statistics.median(values["full"])
            ratios = {m: baseline / statistics.median(values[m]) for m in methods}
            print(json.dumps({"scope": scope, "seconds": values, "speedup": ratios}))


if __name__ == "__main__":
    main()
