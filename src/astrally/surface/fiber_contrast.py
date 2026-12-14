"""Measure signed contrast across projected, isolated hair segments in the 2K study."""

from pathlib import Path

import numpy as np
from PIL import Image

from astrally.movie.project import read_json, sha256

from . import fiber_video as video
from .fiber_panel import save


def project(lines, span):
    """Orthographic studio camera. Integer coordinates are pixel centres."""
    x, y, z = np.moveaxis(lines, -1, 0)
    up = (y * 0.128 + z * 0.013) / np.hypot(0.128, 0.013)
    w, h = video.DIM
    return np.stack((x, -up), axis=-1) * (w / span) + np.array([w - 1, h - 1]) * 0.5


def probes(lines):
    """Reject crossings and crowded centres before inspecting any image values."""
    import cv2 as cv

    w, h = video.DIM
    # Stamp both minimum and maximum strand IDs. A shared pixel must not get
    # classified as isolated merely because one of the IDs was rasterized last.
    lower = np.full((h, w), 65535, np.uint16)
    upper = np.zeros_like(lower)
    a = lines[:, :-1]
    delta = np.diff(lines, axis=1)
    steps = int(np.ceil(np.linalg.norm(delta, axis=2).max()))
    if not 1 <= steps <= 256 or len(lines) >= 65535:
        raise ValueError("unexpected projected geometry")
    ids = np.arange(1, len(lines) + 1, dtype=np.uint16)[:, None, None]
    for start in range(0, steps + 1, 12):
        t = np.arange(start, min(start + 12, steps + 1)) / steps
        xy = np.rint(a[:, :, None, :] + t[:, None] * delta[:, :, None, :]).astype(np.int32)
        x, y = xy[..., 0], xy[..., 1]
        ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
        address = y[ok], x[ok]
        strand = np.broadcast_to(ids, x.shape)[ok]
        np.minimum.at(lower, address, strand)
        np.maximum.at(upper, address, strand)
    kernel = np.ones((11, 11), np.uint8)
    bottom = cv.erode(lower, kernel)
    top = cv.dilate(upper, kernel)
    # Last third of each shaft. Sample nine positions in a 10-pixel window.
    center = a + delta * 0.5
    length = np.linalg.norm(delta, axis=2)
    x, y = np.moveaxis(np.rint(center).astype(int), -1, 0)
    keep = (x >= 10) & (x < w - 10) & (y >= 10) & (y < h - 10) & (length >= 12)
    keep[:, : 2 * delta.shape[1] // 3] = False
    i, j = np.nonzero(keep)
    tx, ty = x[i, j], y[i, j]
    free = (bottom[ty, tx] == i + 1) & (top[ty, tx] == i + 1)
    i, j = i[free], j[free]
    tangent = delta[i, j] / length[i, j, None]
    side = np.stack((-tangent[:, 1], tangent[:, 0]), axis=1)
    run = center[i, j, None, :] + tangent[:, None, :] * np.arange(-4, 5)[:, None]
    pts = run[:, None, :, :] + side[:, None, None, :] * np.array([-3, 0, 3])[:, None, None]
    return np.stack((i, j), axis=1), pts.astype("f")


def contrast(y, coords):
    import cv2 as cv

    lum = cv.remap(y, coords.reshape(len(coords), -1, 2), None, cv.INTER_LINEAR)
    edge, center, other = lum.reshape(-1, 3, 9).mean(axis=-1).T
    return center - 0.5 * (edge + other)


def summarize(measures):
    raw = measures[:, 0]
    ok = np.abs(raw) >= 8
    if not ok.any():
        raise ValueError("no high-contrast strand evidence")
    result = dict(
        probes=len(raw), strong=int(ok.sum()), median_abs_raw=float(np.median(abs(raw[ok])))
    )
    for name, val in zip(("oidn", "restored", "decoded"), measures.T[1:], strict=True):
        ratio = val[ok] / raw[ok]
        result[name] = dict(
            median_ratio=float(np.median(ratio)),
            below_half=int((ratio < 0.5).sum()),
            inverted=int((ratio < 0).sum()),
        )
    return result


def measure(stage: Path, source: Path, out: Path):
    """Tie strand coordinates to the reviewed study and its decoded MP4."""
    import cv2 as cv

    cv.setNumThreads(4)
    rows = video.source_frames(source)
    build = read_json(source.parent / "build.json")
    job = read_json(stage / "contact.json")
    restoration = read_json(out / "restoration.json")
    audit = read_json(out / "verification.json")
    movie = out / "silk-2k.mp4"
    if (
        sha256(stage / "stage.npz") != job["stage_sha256"]
        or build["scene_sha256"] != sha256(source.parent / "study.blend")
        or build["model_sha256"] != job["model_sha256"]
        or restoration["render_sha256"] != sha256(source / "render.json")
        or audit["restoration_sha256"] != sha256(out / "restoration.json")
        or audit["mp4"]["sha256"] != sha256(movie)
    ):
        raise ValueError("changed stage or movie")
    with np.load(stage / "stage.npz", allow_pickle=False) as data:
        hair = data["hair"]
    observations = []
    results = []
    for i, (record, lines, mp4, entry) in enumerate(
        zip(rows, hair, video.decode(movie), restoration["frames"], strict=True)
    ):
        path = out / f"frame_{i + 1:04}.png"
        if sha256(path) != entry["sha256"]:
            raise ValueError("changed restored frame")
        ids, coords = probes(project(lines, job["span_m"]))
        if len(ids) == 0:
            raise ValueError("no isolated strands")
        _, oidn, raw = video.read_pair(source, record)
        with Image.open(path) as plate:
            restored = video.gray(np.array(plate, dtype="f"))
        values = np.column_stack(
            [contrast(y, coords) for y in (raw, oidn, restored, video.gray(mp4.astype("f")))]
        )
        observations.append(np.column_stack((np.full(len(ids), i + 1), ids, values)))
        results.append(dict(frame=i + 1, **summarize(values)))
    all_rows = np.vstack(observations)
    csv = out / "probe-contrast.csv"
    with csv.open("x") as f:
        np.savetxt(
            f,
            all_rows,
            delimiter=",",
            header="frame,strand,segment,raw,oidn,restored,decoded",
            comments="",
            fmt=["%d", "%d", "%d", "%.6f", "%.6f", "%.6f", "%.6f"],
        )
    summary = summarize(all_rows[:, 3:])
    report = dict(
        stage_sha256=job["stage_sha256"],
        verification_sha256=sha256(out / "verification.json"),
        csv_sha256=sha256(csv),
        summary=summary,
        frames=results,
        approved=False,
    )
    save(out / "contrast.json", report)
    return summary
