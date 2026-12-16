"""GPU dispatch times from Metal counters, separate from throughput measurement."""

import argparse
import ctypes as ct
import json
import statistics
import tempfile
from collections import defaultdict
from pathlib import Path

import compute
import metal
import run


def setup(lib, g):
    lib.profileStart.argtypes = [metal.P]
    lib.profileStart.restype = ct.c_bool
    lib.profileRead.argtypes = [metal.P, ct.POINTER(ct.c_char_p), ct.POINTER(ct.c_double)]
    lib.profileRead.restype = ct.c_int
    if not lib.profileStart(g.handle):
        raise RuntimeError("Stage boundary timestamps unavailable")


def samples(g):
    names = (ct.c_char_p * 64)()
    ns = (ct.c_double * 65)()
    count = g.lib.profileRead(g.handle, names, ns)
    values = defaultdict(float)
    for k in range(count):
        values[names[k].decode()] += ns[k] / 1e6
    return dict(values), ns[count] / 1e6


def measure(f, lib, stride, repeats):
    g = metal.Frame(lib)
    setup(lib, g)
    master = Path("Master")
    ref = {r["start"]: r for r in json.loads((master / "exposures.json").read_text())}
    assets, titles = {}, {}
    rows = []
    for job in list(f.jobs("final"))[::stride]:
        data = compute.inputs(f, job, assets, titles)
        data.cue = run.cue(data, lib, job)
        expected = compute.saved(master, job, ref)
        series = []
        for i in range(repeats + 1):
            actual = run.compute(data, g, job)
            values, wall = samples(g)
            compute.check(actual, expected, job, "GPU profile")
            if i:
                series.append(dict(**values, command=wall))
        rows.append(
            dict(
                frame=job[0],
                shot=job[1],
                ms={key: statistics.median(s[key] for s in series) for key in series[0]},
            )
        )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--stride", type=int, default=10, choices=range(1, 11))
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    root, report = args.root.resolve(), args.report.resolve()
    if args.repeats < 1 or report.exists():
        parser.error("Use positive repeats and a fresh report")
    f = run.load(root)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "trace.dylib"
        metal.build(root / "src", target)
        lib, device = metal.setup(target)
        rows = measure(f, lib, args.stride, args.repeats)
    keys = sorted({k for r in rows for k in r["ms"]})
    means = {k: statistics.mean(r["ms"].get(k, 0) for r in rows) for k in keys}
    print(means)
    with report.open("x") as fp:
        json.dump(
            dict(device=device, repeats=args.repeats, mean_ms=means, frames=rows), fp, indent=2
        )


if __name__ == "__main__":
    main()
