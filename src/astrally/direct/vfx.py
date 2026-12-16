"""Check one uncut 60/120 fps pair, including samples between common timestamps."""

from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np
from PIL import Image

from astrally.movie.project import fingerprint, read_json, sha256

from .backends import Data
from .rife import _png
from .sandbox import SOURCES, Job


def _take(folder: Path, fps: int) -> tuple[Job, Data]:
    report = read_json(folder / "report.json")
    source = folder / "source"
    job = Job.model_validate(read_json(source / "job.json"))
    if job.fps != fps or "shots" in report or "exposure" in report:
        raise ValueError(f"Expected a single {fps} fps sandbox take before shutter processing")
    if report["gpu"]["frames"] != job.count or report["gpu"]["command_status"] != "completed":
        raise ValueError("Incomplete GPU run")
    files = report["source"]
    if not isinstance(files, dict) or not {*SOURCES, "job.json"} <= files.keys():
        raise ValueError("Incomplete source snapshot")
    for name, digest in files.items():
        path = source / name
        if Path(name).name != name or path.is_symlink() or sha256(path) != digest:
            raise ValueError(f"Changed sandbox source: {name}")
    return job, report


def _sequence(folder: Path) -> tuple[range, tuple[int, int], Data]:
    paths = sorted(folder.glob("frame-*.png"))
    if not paths or not re.fullmatch(r"frame-[0-9]{6}\.png", paths[0].name):
        raise ValueError(f"Expected frame-NNNNNN.png in {folder}")
    start = int(paths[0].stem[6:])
    frames = range(start, start + len(paths))
    hashes = {}
    for i, path in zip(frames, paths, strict=True):
        if path.name != f"frame-{i:06}.png" or path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected continuous PNGs from {start} in {folder}")
        hashes[path.name] = sha256(path)
    return frames, _png(paths[0]).size, hashes


def _frame(folder: Path, hashes: Data, size: tuple[int, int], index: int) -> Image.Image:
    name = f"frame-{index:06}.png"
    path = folder / name
    if path.is_symlink() or sha256(path) != hashes[name]:
        raise ValueError(f"Changed VFX frame: {path}")
    return _png(path, size).convert("RGBA")


class Pulses:
    """Peak local departure from the midpoint of adjacent luma frames, in code values."""

    def __init__(self, limit: float | None) -> None:
        self.limit = limit
        self.last: np.ndarray | None = None
        self.previous: np.ndarray | None = None
        self.peak: Data = {}
        self.exceeded: list[int] = []
        self.repeats: list[int] = []

    def reset_history(self) -> None:
        """Start a new interval without sampling across an edit or a gap."""
        self.last = self.previous = None

    def sample(self, image: Image.Image, index: int) -> None:
        y = np.asarray(
            image.convert("RGB").convert("L", (0.2126, 0.7152, 0.0722, 0)), dtype=np.float32
        )
        if self.last is not None:
            if np.array_equal(y, self.last):
                self.repeats.append(index)
            if self.previous is not None:
                residual = np.abs(self.last - (self.previous + y) * 0.5)
                # Include partial tiles without diluting their signal with black padding.
                rows, cols = (np.arange(0, size, 16) for size in y.shape)
                sums = np.add.reduceat(np.add.reduceat(residual, rows, axis=0), cols, axis=1)
                areas = np.outer(np.minimum(16, len(y) - rows), np.minimum(16, y.shape[1] - cols))
                means = sums / areas
                r, c = np.unravel_index(means.argmax(), means.shape)
                value = float(means[r, c])
                if value > self.peak.get("value", -1):
                    self.peak = dict(value=value, frame=index - 1, x=int(cols[c]), y=int(rows[r]))
                if self.limit is not None and value > self.limit:
                    self.exceeded.append(index - 1)
        self.previous, self.last = self.last, y

    def result(self) -> Data:
        return dict(peak=self.peak, exceeded=self.exceeded, repeated_luma=self.repeats)


def check(slow: Path, fast: Path, limit: float | None = None, *, png: bool = False) -> Data:
    if limit is not None and (not math.isfinite(limit) or not 0 <= limit <= 255):
        raise ValueError("Expected --max-pulse in [0, 255]")
    if png:
        frames, size, left = _sequence(slow)
        other_frames, other_size, right = _sequence(fast)
        if size != other_size or other_frames != range(2 * frames.start, 2 * frames.stop):
            raise ValueError("Match PNG sizes and absolute intervals at 60/120 fps")
        evidence = {"png_sha256": [fingerprint(left), fingerprint(right)]}
    else:
        reports = [sha256(path / "report.json") for path in (slow, fast)]
        a, first = _take(slow, 60)
        b, second = _take(fast, 120)
        if b != a.model_copy(update=dict(fps=120, start=2 * a.start, count=2 * a.count)):
            raise ValueError("Match size, sigma and interval")
        if first["inputs"] or second["inputs"]:
            raise ValueError("Compare generated backgrounds before compositing plates")
        if first["source"] | {"job.json": second["source"]["job.json"]} != second["source"]:
            raise ValueError("Compare the same sandbox sources")
        frames = range(a.start, a.start + a.count)
        size = a.width, a.height
        left, right = first["outputs"], second["outputs"]
        evidence = {"reports": reports}
    if len(frames) < 3:
        raise ValueError("Expected at least three 60 fps frames")
    low, high = Pulses(limit), Pulses(limit)
    mismatch = []
    for i in frames:
        frame = _frame(slow, left, size, i)
        low.sample(frame, i)
        for j in (2 * i, 2 * i + 1):
            other = _frame(fast, right, size, j)
            high.sample(other, j)
            if j == 2 * i and frame.tobytes() != other.tobytes():
                mismatch.append(i)
    if not png and reports != [sha256(path / "report.json") for path in (slow, fast)]:
        raise ValueError("Sandbox report changed during inspection")
    return dict(
        **evidence,
        start_60=frames.start,
        pairs=len(frames),
        mismatched_at_60=mismatch,
        max_pulse=limit,
        luma_60=low.result(),
        luma_120=high.result(),
        within_limits=not (mismatch or low.exceeded or high.exceeded),
        review="pending",
    )
