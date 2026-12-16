"""Compare the original R10 final pass with Metal, writing fresh files in both cases."""

import argparse
import json
import tempfile
from contextlib import chdir
from pathlib import Path
from statistics import median

import metal
import run


def batch(f, lib, root, scratch, jobs, png):
    # Original shot() writes relative paths. Provide a private cwd for each run.
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        work = Path(tmp) / "R10"
        work.mkdir()
        for path in ("work", "stage", "dance", "illum"):
            (work / path).symlink_to(root / path)
        for path in ("R06", "R09"):
            (work.parent / path).symlink_to(root.parent / path)
        master = work / "Master"
        with chdir(work):

            def process(job):
                if lib is None:
                    return f.shot(job)
                return run.render(f, lib, master, job, png)

            seconds = run.run_batch(f, master, jobs, 5, process)
        issues = run.verify(root / "Master", master, 5, jobs)
        if issues:
            raise ValueError(f"Output mismatch: {issues}")
        return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("r10", type=Path)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--stride", type=int, default=10, help="Use 1 for the complete 800 frames")
    parser.add_argument(
        "--compact", action="store_true", help="Use identical PNG compression on both sides"
    )
    args = parser.parse_args()
    png = run.COMPACT_PNG if args.compact else run.FAST_PNG
    root, scratch, report = (p.resolve() for p in (args.r10, args.scratch, args.report))
    if args.stride < 1 or args.stride > 10:
        parser.error("Stride must be between 1 and 10")
    f = run.load(root)
    jobs = list(f.jobs("final"))[:: args.stride]
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "bench.dylib"
        metal.build(root / "src", target)
        lib, device = metal.setup(target)
        records = []
        for _ in range(5):
            for backend, engine in (("cpu", None), ("metal", lib)):
                elapsed = batch(f, engine, root, scratch, jobs, png)
                records.append(dict(backend=backend, seconds=elapsed))
                print(backend, elapsed, flush=True)
        stats = {}
        for name in ("cpu", "metal"):
            times = [r["seconds"] for r in records if r["backend"] == name]
            stats[name] = dict(min=min(times), median=median(times), max=max(times))
        result = dict(
            device=device,
            workers=5,
            metal_png_compression=png[1],
            opencv=run.cv.__version__,
            frames=[j[0] for j in jobs],
            measurements=records,
            summary=stats,
            speedup=stats["cpu"]["median"] / stats["metal"]["median"],
        )
        print(stats, result["speedup"])
        with report.open("x") as dest:
            json.dump(result, dest, indent=2)


if __name__ == "__main__":
    main()
