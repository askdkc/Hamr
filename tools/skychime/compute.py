"""Time R10 rendering with decoded inputs and completed outputs resident in RAM."""

import argparse
import json
import statistics
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from types import FunctionType, SimpleNamespace

import cv2 as cv
import metal
import numpy as np
import run

W, H = 1920, 1080


def inputs(f, job, assets, titles):
    frame, i, j, n, _, _ = job
    dance = i == 14 and j < 120
    plate = None
    if dance:
        plate = f.plate(i, j)[0]
    elif i not in assets:
        ink, bg, masks, coords = f.inputs(i)
        assets[i] = (ink, bg, masks, {k: v.copy() for k, v in coords.items()})
    for name in {5: ["warning"], 12: ["oath"], 20: ["title", "theatre", "english", "promise"]}.get(
        i, []
    ):
        if name not in titles:
            titles[name] = f.letters(name, W, H)
    exr = run.read_exr(f, i, j)

    def source(shot):
        return assets[shot]

    def get_plate(shot, offset):
        if dance:
            return plate.copy(), {}
        return cpu_plate(shot, offset)

    cpu_plate = FunctionType(
        f.plate.__code__, dict(f.plate.__globals__, inputs=source), argdefs=f.plate.__defaults__
    )
    passes = FunctionType(
        f.passes.__code__, dict(f.passes.__globals__, exr=SimpleNamespace(File=lambda path: exr))
    )
    return SimpleNamespace(
        plate=get_plate,
        passes=passes,
        inputs=source,
        letters=lambda key, w, h: titles[key],
        markers=f.markers,
        lib=f.lib,
        face=f.face,
        ptr=f.ptr,
        ease=f.ease,
        heads=f.heads,
        layers=f.layers,
        decoded=exr,
    )


def previous_renderer(src, previous, target, block):
    """Build the previous snapshot separately. Refuse an unrecognized baseline."""
    import importlib.util
    from hashlib import sha256

    hashes = (
        {
            "effects.metal": "ddda6683b41637b3a5170052135539bdc327b742c77bcb21b31993ac55771cff",
            "run.py": "193c71600aeefa8dc659f400eec07dd54f72792756727598e5646abaf87e0c42",
            "filter.metal": "c207e99a60222e6c86516467c755a224a3b765f861a9b3b6bf3fcd6b473ae6a7",
            "backend.mm": "08a29d772cddcd8be3ccfc4ae93994a1d171578c8676653380a5c57a0b207d24",
            "filter.hpp": "0437aadbce67dde4577da82b3c661ba17434c82039189b1dda82e76f66fcfde7",
            "effects.hpp": "144e594fe1002e0f5aafd3815deac9ec015fe51bd5d34b2fedc5307c3bdeaff8",
            "metal.py": "5f7d20f016cd82639165c892c0df014fd37e7988879cae3e0bc6b097f7ab3f40",
            "tiles.hpp": "de830ee98d417e5b9fed26fe511f3a0f160eb6ecf9e89b0bde80ca12fc6fee18",
            "finish.metal": "10d91953b0e83a39b0a7b12250426371b799673e352f2be1b4e521e220394b9d",
        }
        if (previous / "effects.hpp").exists()
        else {
            "metal.py": "a28177eb4d80bf31f4fbbaf2c770af404a86ac58a9c0eb9a6c1c2b21f3494e65",
            "backend.mm": "cebe6a55e8dddb361c75eae693441a5521f4d1e6679cd5a5bd5621e0b2a46e78",
            "tiles.hpp": "c51294968c54d71ccec010447302a913dd28e3e0d8223aa466aa7913ffbcb241",
            "run.py": "6edfac8bbef9081437230de0fa63cc21b87670bfc853b6928131d7429ec05763",
            "finish.metal": "a1832f99f6c80439a3411bc22f7e9dde0e960862c8c8b8b3c8663771ab794f9b",
        }
    )
    for name, digest in hashes.items():
        if sha256((previous / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected previous implementation in {name}")

    def load(name):
        spec = importlib.util.spec_from_file_location("previous_" + name, previous / (name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    old = load("metal")
    renderer = load("run")
    old.build(src, target)
    lib, _ = old.setup(target)
    return renderer, [old.Frame(lib) for _ in range(block)]


def reference(f, g, job, previous):
    """The operations in R10 shot(), without file decoding, compression or writes."""
    _, i, j, n, _, _ = job
    if g is not None and hasattr(previous, "compute"):
        return previous.compute(f, g, job)
    if g is None:
        image, points = f.plate(i, j)
    else:
        points = previous.plate(f, g, i, j)
        image = g.image
    if previous and hasattr(previous, "effects"):
        previous.effects(f, image, points, i, j, j / (n - 1))
    else:
        u = j / (n - 1)
        x = y = 0
        if i in f.markers:
            a, b = f.markers[i]
            grid = points["cast" if i in (3, 4, 5, 7, 12, 15, 16, 18) else "set"]
            x, y = grid[round(b * 79 / 315), round(a / 4), :2] * W / 1920
        titles = run.labels(f, job)
        f.lib.fx(f.ptr(image), W, H, i, j, u, x, y)
        for text, amount, mode in titles:
            f.lib.caption(f.ptr(image), f.ptr(text), W, H, amount, mode)
    light, shine = f.passes(i, j, W, H)
    if g is None:
        base = np.empty(image.shape, "f")
        bright = np.empty_like(base)
        f.lib.light(
            W,
            H,
            i,
            j,
            f.ptr(image),
            f.ptr(light),
            f.ptr(shine) if shine is not None else None,
            f.ptr(base),
            f.ptr(bright),
            0.78,
        )
        near, far = None, None
    else:
        g.light[:] = light
        if shine is not None:
            g.spec[:] = shine
        g.illuminate(i)
        bright, near, far = g.bright, g.near, g.far

    def diffuse(size, radius, dst):
        small = cv.resize(bright, (W // size, H // size), interpolation=cv.INTER_AREA)
        return cv.resize(cv.GaussianBlur(small, (0, 0), radius / size), (W, H), dst=dst)

    near = diffuse(3, 6.8, near)
    far = diffuse(10, 29, far)
    if g is not None:
        return g.sdr, g.pq, g.finish(i, j)
    view = np.empty_like(image)
    pq = np.empty(W * H * 2, "<u2")
    info = np.empty(4, "f")
    f.lib.finish(W, H, i, j, *map(f.ptr, [base, bright, near, far, view, pq, info]))
    return view, pq, info


def check(actual, expected, job, name):
    for a, b, channel in zip(actual, expected, ("SDR", "PQ", "exposures"), strict=True):
        if not np.array_equal(a, b):
            delta = np.abs(a.astype("f") - b)
            raise ValueError(
                f"{name} {job[:3]} {channel} count={np.count_nonzero(delta)}, "
                f"max={delta.max()}, first={np.argwhere(delta)[0]}"
            )


def saved(master, job, records):
    frame = job[0]
    row = records[frame]
    return (
        run.read_samples(master / f"SDR/{frame:04}.png"),
        run.read_samples(master / f"PQ/{frame:04}.422"),
        np.array([row[k] for k in ("peak", "fall", "y", "fraction")], "f"),
    )


def measure(f, lib, jobs, names, repeats, block, previous, old_buffers):
    assets, titles = {}, {}
    master = Path("Master")
    records = {r["start"]: r for r in json.loads((master / "exposures.json").read_text())}
    elapsed = {name: [0.0] * repeats for name in names}
    buffers = [metal.Frame(lib) for _ in range(block)]
    with ThreadPoolExecutor(5) as pool:
        for start in range(0, len(jobs), block):
            batch = jobs[start : start + block]
            data = [inputs(f, j, assets, titles) for j in batch]
            ref = list(pool.map(lambda job: saved(master, job, records), batch))

            def render(k, name, batch=batch, data=data):
                job = batch[k]
                g = buffers[k]
                if name in ("clip", "metal"):
                    source = data[k]
                    if "clip" in names:
                        source.motion = f.motion if name == "clip" else None
                    return run.compute(source, g, job)
                return reference(data[k], None if name == "cpu" else old_buffers[k], job, previous)

            if start == 0:
                for name in names:
                    for k, v in enumerate(
                        pool.map(lambda k, name=name: render(k, name), range(len(batch)))
                    ):
                        check(v, ref[k], batch[k], name)
            for r in range(repeats):
                shift = r % len(names)
                for name in names[shift:] + names[:shift]:
                    begin = perf_counter()
                    results = list(
                        pool.map(lambda k, name=name: render(k, name), range(len(batch)))
                    )
                    elapsed[name][r] += perf_counter() - begin
                    for k, v in enumerate(results):
                        check(v, ref[k], batch[k], name)
                    del results
            if (start + len(batch)) % 80 == 0:
                print("verified", start + len(batch), elapsed, flush=True)
            del data, ref
    return elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--stride", type=int, default=10, choices=range(1, 11))
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--block", type=int, default=10, choices=(5, 10, 20))
    parser.add_argument(
        "--backends",
        nargs="+",
        choices=("cpu", "previous", "metal", "clip"),
        default=["cpu", "metal"],
    )
    parser.add_argument("--previous", type=Path, help="Path to the R10-Metal-03/skychime snapshot")
    parser.add_argument("--motion", type=Path)
    args = parser.parse_args()
    if args.repeats < 1 or len(set(args.backends)) != len(args.backends):
        parser.error("Expected positive repeats and unique backends")
    root = args.root.resolve()
    report = args.report.resolve()
    if report.exists():
        parser.error("Choose a fresh report path")
    previous_path = (
        args.previous.resolve() if args.previous else root.parent / "R10-Metal-03" / "skychime"
    )
    motion_path = (
        args.motion.resolve() if args.motion else Path(__file__).with_name("motion.zip").resolve()
    )
    f = run.load(root)
    if "clip" in args.backends:
        from motion import Clip

        f.motion = Clip(motion_path, root)
    jobs = list(f.jobs("final"))[:: args.stride]
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "compute.dylib"
        metal.build(root / "src", target)
        lib, device = metal.setup(target)
        previous, buffers = None, []
        if "previous" in args.backends:
            previous, buffers = previous_renderer(
                root / "src", previous_path, Path(tmp) / "old.dylib", args.block
            )
        elapsed = measure(f, lib, jobs, args.backends, args.repeats, args.block, previous, buffers)
    summary = {}
    for name, times in elapsed.items():
        seconds = statistics.median(times)
        summary[name] = dict(
            min=min(times),
            median=seconds,
            max=max(times),
            fps=len(jobs) / seconds,
            ms_per_frame=1000 * seconds / len(jobs),
        )
    result = dict(
        device=device,
        workers=5,
        scope="Decoded inputs to completed SDR, PQ and exposure values. "
        "Excludes I/O, codecs, build, static assets, warmup and verification.",
        animation="metal includes generating every cue. clip imports "
        "the precompiled records from RAM, including the upload and GPU application.",
        timed_frames=len(jobs) * args.repeats * len(args.backends),
        previous=str(previous_path) if previous else None,
        block=args.block,
        frames=[job[0] for job in jobs],
        opencv=cv.__version__,
        repeats=args.repeats,
        seconds=elapsed,
        summary=summary,
        verified_against=str(root / "Master"),
        differences=0,
    )
    with report.open("x") as dest:
        json.dump(result, dest, indent=2)
    print(summary)


if __name__ == "__main__":
    main()
