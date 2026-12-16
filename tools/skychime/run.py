"""Render SkyChime R10 final frames into a new Master, independently of editorial."""

import argparse
import json
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import cv2 as cv
import metal
import numpy as np

# The shader specializes these sources, including the C14 transition and the R10 grade.
PIN = {
    "finish.py": "ffb824c19341bd85e78a9ed68eb783afded00ffe0c52fcba64e997694e9afe16",
    "light.cpp": "0bdf3d27f0c84547b4b23fdc3ab37b50fd426a53a72774cdd8cc0d78aee3aa7f",
    "render.py": "5e13d4609aac6bf2068fcee3a19c9b56f21ab5747b35dbeb22ac1385de299727",
    "draw.cpp": "5922261b84ecb7ce2ba82088099e6b3206783383149f54272ce79e03c0073360",
}
W, H = 1920, 1080
FAST_PNG = [cv.IMWRITE_PNG_COMPRESSION, 0, cv.IMWRITE_PNG_FILTER, cv.IMWRITE_PNG_FILTER_NONE]
COMPACT_PNG = [cv.IMWRITE_PNG_COMPRESSION, 1]
local = threading.local()


def load(root):
    for name, digest in PIN.items():
        if sha256((root / "src" / name).read_bytes()).hexdigest() != digest:
            raise ValueError(
                f"R10 {name} changed. Revalidate Metal against the revised CPU implementation."
            )
    if not cv.__version__.startswith("5.1.") or not __debug__:
        raise RuntimeError("Use OpenCV 5.1 with Python assertions enabled")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root / "src"))
    import finish

    if Path.cwd() != root:
        raise RuntimeError("R10 stage did not select the expected input directory")
    return finish


def read_exr(f, i, j):
    dance = i == 14 and j < 120
    folder = "../R06/gi" if dance else "illum"
    offset = j - 120 if i == 14 and not dance else j
    return f.exr.File(f"{folder}/C{i:02}-{offset + 1:03}.exr")


def plate(f, g, i, j):
    if i == 14 and j < 120:
        image, _ = f.plate(i, j)
        if image is None or image.shape != g.image.shape:
            raise ValueError(f"Invalid dance plate {j}")
        g.image[:] = image
        return {}
    offset = j - 120 if i == 14 else j
    ink, bg, masks, coords = f.inputs(i)
    points = {name: coords[name][offset] for name in f.layers(i)}
    for index, (name, grid) in enumerate(points.items()):
        g.layer(grid, bg if name == "set" else ink, masks.get(name), index)
    return points


def cue(f, lib, job):
    if getattr(f, "motion", None) is not None:
        return f.motion.load(f, lib, job)
    return metal.Cue(lib, f, job, labels(f, job))


def labels(f, job):
    _, i, j, n, _, _ = job
    u = j / (n - 1)
    titles = []

    def label(key, amount, mode):
        text = f.letters(key, W, H)
        if text.shape != (H, W, 4) or text.dtype != np.uint8:
            raise ValueError(f"Invalid title {key}")
        titles.append((text, amount, mode))

    if i == 5:
        label("warning", f.ease((u - 0.13) * 4) * f.ease((1 - u) * 8), 2)
    if i == 12:
        label("oath", f.ease((u - 0.12) * 4) * f.ease((0.95 - u) * 7), 3)
    if i == 20:
        amount = f.ease((u - 0.045) * 4.8)
        label("title", amount, 1)
        label("theatre", amount, 0)
        label("english", amount, 0)
        label("promise", f.ease((u - 0.24) * 5), 0)

    return titles


def compute(f, g, job):
    _, i, j, n, _, _ = job
    key = f.cue if hasattr(f, "cue") else cue(f, g.lib, job)
    points = plate(f, g, i, j)
    exr = f.decoded if hasattr(f, "decoded") else read_exr(f, i, j)
    return g.sdr, g.pq, g.process(i, j, exr, key, len(points))


def render(f, lib, master, job, png):
    frame, i, j, n, w, mode = job
    if w != W or mode != "final":
        raise ValueError("Expected 1080p final frames")
    if not hasattr(local, "frame"):
        local.frame = metal.Frame(lib)
    g = local.frame
    _, _, info = compute(f, g, job)
    if not np.isfinite(info).all() or info[0] >= 1000:
        raise ValueError(f"Invalid exposure for {frame}")
    if not cv.imwrite(str(master / f"SDR/{frame:04}.png"), g.sdr, png):
        raise OSError(f"SDR write failed for {frame}")
    g.pq.tofile(master / f"PQ/{frame:04}.422")
    return dict(
        start=frame,
        shot=i,
        offset=j,
        peak=float(info[0]),
        fall=float(info[1]),
        y=float(info[2]),
        fraction=float(info[3]),
    )


def read_samples(path):
    if path.suffix == ".png":
        data = cv.imread(str(path), cv.IMREAD_UNCHANGED)
        if data is None or data.shape != (H, W, 3) or data.dtype != np.uint8:
            raise ValueError(f"Bad SDR {path}")
        return data
    if path.stat().st_size != W * H * 4:
        raise ValueError(f"Bad PQ {path}")
    return np.fromfile(path, "<u2")


def verify_frame(reference, master, frame):
    diffs = {}
    for name in (f"SDR/{frame:04}.png", f"PQ/{frame:04}.422"):
        a, b = read_samples(reference / name), read_samples(master / name)
        if not np.array_equal(a, b):
            diff = cv.absdiff(a, b)
            diffs[name] = [int(np.count_nonzero(diff)), int(diff.max())]
    return diffs


def verify(reference, master, workers, jobs):
    ref = {row["start"]: row for row in json.loads((reference / "exposures.json").read_text())}
    rows = json.loads((master / "exposures.json").read_text())
    if not jobs or [r["start"] for r in rows] != [j[0] for j in jobs]:
        raise ValueError("The exposure log does not cover the requested frame sequence")
    issues = {str(row["start"]): row for row in rows if row != ref[row["start"]]}
    with ThreadPoolExecutor(workers) as pool:
        for diff in pool.map(lambda row: verify_frame(reference, master, row["start"]), rows):
            issues.update(diff)
    return issues


def run_batch(f, master, jobs, workers, process):
    """Time the same region for the original CPU shot and the Metal path."""
    master.mkdir()
    for folder in ("SDR", "PQ"):
        (master / folder).mkdir()
    f.inputs.cache_clear()
    f.letters.cache_clear()
    start = perf_counter()
    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(process, jobs))
    (master / "exposures.json").write_text(json.dumps(rows, indent=1))
    return perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("r10", type=Path)
    parser.add_argument("out", type=Path, help="Fresh output directory")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument(
        "--verify", action="store_true", help="Compare against R10/Master after rendering"
    )
    parser.add_argument("--compact", action="store_true", help="Use R10 PNG compression level 1")
    parser.add_argument("--motion", type=Path, help="Load an R10 motion clip")
    parser.add_argument("--frames", type=int, nargs="+", help="Timeline frame numbers")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("Expected a positive worker count")
    png = COMPACT_PNG if args.compact else FAST_PNG
    root = args.r10.resolve()
    out = args.out.resolve()
    start = perf_counter()
    motion_path = (
        args.motion.resolve() if args.motion else Path(__file__).with_name("motion.zip").resolve()
    )
    f = load(root)
    if args.motion or motion_path.is_file():
        from motion import Clip

        f.motion = Clip(motion_path, root)
    jobs = list(f.jobs("final"))
    if len(jobs) != 800 or len({j[0] for j in jobs}) != 800:
        raise ValueError("Expected the R10 timeline")
    if args.frames:
        jobs = [j for j in jobs if j[0] in args.frames]
        if len(jobs) != len(args.frames):
            parser.error("Unknown or repeated timeline frame")
    out.mkdir(parents=True)
    master = out / "Master"
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "backend.dylib"
        metal.build(root / "src", target)
        lib, device = metal.setup(target)
        seconds = run_batch(
            f, master, jobs, args.workers, lambda job: render(f, lib, master, job, png)
        )
    result = dict(
        device=device,
        workers=args.workers,
        png_compression=png[1],
        frames=len(jobs),
        seconds=seconds,
        with_setup=perf_counter() - start,
    )
    print(result, flush=True)
    if args.verify:
        result["differences"] = verify(root / "Master", master, args.workers, jobs)
    (out / "report.json").write_text(json.dumps(result, indent=2))
    if result.get("differences"):
        raise SystemExit(f"Comparison failed. See {out / 'report.json'}")
    if args.verify:
        print("SDR, PQ and exposures match.")


if __name__ == "__main__":
    main()
