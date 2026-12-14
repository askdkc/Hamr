"""Capture matching presentation instants and retain the weakest frame of each step."""

import json
import struct
from bisect import bisect_right
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import numpy as np
from PIL import Image, ImageChops

from astrally.movie.project import sha256
from astrally.reference_video.media import extract, local_input, probe
from astrally.scripts.compute import available, dispatch

THRESHOLD = 0.95


class MismatchError(ValueError):
    """Only a measured image mismatch is eligible for automatic repair."""

    def __init__(self, report, path):
        self.report = report
        self.path = path
        self.frame = report["worst_frame"]
        super().__init__(
            f"{report['step']} frame {self.frame}: SSIM {report['minimum']:.8f} below 95%. "
            f"Rebuild this step and recapture before continuing. Evidence: {path}"
        )


def similarity(a: Image.Image, b: Image.Image, *, device: str = "auto") -> float:
    """RGB SSIM with 8x8 population statistics and replicated border pixels."""
    if a.size != b.size:
        raise ValueError("Screenshots must have matching dimensions")

    w, h = a.size
    if device == "metal" or (device == "auto" and w * h >= 65536 and available()):
        count = ((w + 7) // 8) * ((h + 7) // 8)
        left, right = (np.asarray(im if im.mode == "RGB" else im.convert("RGB")) for im in (a, b))
        sums = dispatch(
            "moments",
            left,
            right,
            struct.pack("2I", w, h),
            (count, 5, 3),
            np.uint32,
            count,
            device=device,
        )
        if sums is not None:
            # All means and products are exactly representable binary fractions.
            # Preserve the CPU order of operations and the final float64 reduction.
            mx, my, xx, yy, xy = (sums[:, i, :] / 64.0 for i in range(5))
            return _ssim(mx, my, xx - mx * mx, yy - my * my, xy - mx * my)
    elif device not in ("cpu", "auto"):
        raise ValueError("Expected auto, cpu or metal")

    def blocks(image):
        pixels = np.asarray(image.convert("RGB"), dtype=np.float64)
        h, w = pixels.shape[:2]
        padded = np.pad(pixels, ((0, -h % 8), (0, -w % 8), (0, 0)), mode="edge")
        return padded.reshape((h + 7) // 8, 8, (w + 7) // 8, 8, 3)

    def mean(x):
        return x.mean(axis=(1, 3), keepdims=True)

    x, y = blocks(a), blocks(b)
    mx, my = mean(x), mean(y)
    x -= mx
    y -= my
    return _ssim(mx, my, mean(x * x), mean(y * y), mean(x * y))


def _ssim(mx, my, xx, yy, xy):
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    level = (2 * mx * my + c1) / (mx**2 + my**2 + c1)
    detail = (2 * xy + c2) / (xx + yy + c2)
    return float(np.mean(level * detail))


def _capture(path, indices, stream, folder):
    folder.mkdir()
    names = {i: f"{i}.png" for i in indices}
    extract(local_input(path), stream, folder, names)
    return {i: folder / name for i, name in names.items()}


def compare(original: Path, preview: Path, root: Path, step: str, offset=Fraction(0)):
    if offset < 0:
        raise ValueError("Negative step offset")
    pins = [sha256(p) for p in (original, preview)]
    source, clock = probe(local_input(original))
    still = preview.suffix.lower() == ".png"
    if still:
        times = [offset]
    else:
        candidate, timeline = probe(local_input(preview))
        times = [offset + (t - timeline.pts[0]) * timeline.tick for t in timeline.pts[:-1]]
        if (
            offset + (timeline.pts[-1] - timeline.pts[0]) * timeline.tick
            > (clock.pts[-1] - clock.pts[0]) * clock.tick
        ):
            raise ValueError("Step extends beyond original video")
    indices = [bisect_right(clock.pts, clock.pts[0] + t / clock.tick) - 1 for t in times]
    if indices[-1] >= len(clock.pts) - 1:
        raise ValueError("Screenshot outside original video")

    root.mkdir(parents=True, exist_ok=True)
    out = Path(mkdtemp(prefix="comparison-", dir=root))
    scores = []
    worst = 0
    for start in range(0, len(times), 120):
        frames = range(start, min(start + 120, len(times)))
        with TemporaryDirectory(dir=out) as tmp:
            refs = _capture(
                original,
                indices[frames.start : frames.stop],
                source["video"]["index"],
                Path(tmp) / "original",
            )
            shots = (
                {0: preview}
                if still
                else _capture(preview, frames, candidate["video"]["index"], Path(tmp) / "preview")
            )
            for i in frames:
                with Image.open(refs[indices[i]]) as ref, Image.open(shots[i]) as shot:
                    a, b = ref.convert("RGB"), shot.convert("RGB")
                if a.size != b.size:
                    if abs(a.width * b.height - b.width * a.height) > max(*a.size, *b.size):
                        raise ValueError("Original and screenshot aspect ratios differ")
                    b = b.resize(a.size, Image.Resampling.LANCZOS)
                score = similarity(a, b)
                if not scores or score < scores[worst]:
                    worst = i
                    a.save(out / "original.png")
                    b.save(out / "screenshot.png")
                    ImageChops.difference(a, b).save(out / "difference.png")
                scores.append(score)

    if pins != [sha256(p) for p in (original, preview)]:
        raise ValueError("Comparison inputs changed during capture")
    report = dict(
        step=step,
        original_sha256=pins[0],
        preview_sha256=pins[1],
        metric="RGB SSIM 8x8",
        threshold=THRESHOLD,
        minimum=scores[worst],
        worst_frame=worst,
        time_s=str(times[worst]),
        passed=scores[worst] >= THRESHOLD,
    )
    path = out / "report.json"
    path.write_text(json.dumps(dict(report, scores=scores, original_frames=indices), indent=2))
    if not report["passed"]:
        raise MismatchError(report, path)
    return dict(report, report=str(path))
