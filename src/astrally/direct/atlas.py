"""Atlas Appendix E view selection and local RGB-D reconstruction for static sets."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from astrally.movie.project import read_json, sha256

from .backends import Data, save
from .hybrid import Layout, Plate, _check
from .rife import _png

MAX_CANDIDATES = 128
DEPTH_TOLERANCE = 0.05
MIN_OVERLAP = 0.20


@dataclass
class View:
    frame: int
    projection: np.ndarray
    perspective: bool
    near: float
    far: float
    depth: np.ndarray

    def unproject(self) -> np.ndarray:
        y, x = np.nonzero(self.depth)
        z = self.depth[y, x]
        pixels = np.column_stack((x + 0.5, y + 0.5, z))
        if self.perspective:
            pixels[:, :2] *= z[:, None]
        matrix = self.projection
        return (pixels - matrix[:, 3]) @ np.linalg.inv(matrix[:, :3]).T

    def project(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return source indices, flat destination pixels and camera Z inside the frame."""
        xyz = points @ self.projection[:, :3].T + self.projection[:, 3]
        x, y, z = xyz.T
        valid = (z >= self.near) & (z < self.far)
        if self.perspective:
            np.divide(x, z, out=x, where=valid)
            np.divide(y, z, out=y, where=valid)
        h, w = self.depth.shape
        src = np.flatnonzero(valid & (x >= 0) & (x < w) & (y >= 0) & (y < h))
        return src, y[src].astype(int) * w + x[src].astype(int), z[src]


def _sample(size: list[int], limit: int) -> int:
    return max(1, (max(size) + limit - 1) // limit)


def _read_view(root: Path, plate: Plate, size: list[int], step: int) -> View:
    camera = plate.calibration
    if camera is None:
        raise ValueError(f"Re-export calibrated Cycles plates for frame {plate.frame}")
    matrix = np.asarray(camera.projection)
    if np.linalg.matrix_rank(matrix[:, :3]) != 3:
        raise ValueError(f"Singular camera at frame {plate.frame}")
    path = root / f"frame-{plate.frame:06d}.npy"
    _check(path, plate.depth)
    data = np.load(path, mmap_mode="r", allow_pickle=False)
    if (
        not isinstance(data, np.ndarray)
        or data.dtype != np.float32
        or data.shape != tuple(size[::-1])
        or not np.isfinite(data).all()
        or (data < 0).any()
    ):
        raise ValueError(f"Invalid depth: {path}")
    # Keep exact pixel centres, including lens shift and even strides.
    depth = data[::step, ::step].copy()
    # Cycles uses 1e10 for a ray that never hits a surface.
    far = min(camera.clip_end, 1e10)
    if camera.clip_start >= far:
        raise ValueError(f"Invalid camera clip range at frame {plate.frame}")
    depth[(depth < camera.clip_start) | (depth >= far)] = 0
    matrix[:2] /= step
    shift = 0.5 - 0.5 / step
    if camera.perspective:
        matrix[:2] += shift * matrix[2]
    else:
        matrix[:2, 3] += shift
    return View(plate.frame, matrix, camera.perspective, camera.clip_start, far, depth)


def _matches(predicted: np.ndarray, observed: np.ndarray) -> np.ndarray:
    # Relative error of inverse depth, with the destination as reference.
    return np.abs(predicted - observed) <= DEPTH_TOLERANCE * predicted


def covisibility(views: list[View]) -> np.ndarray:
    """C[i,j] measures the fraction of i's surface samples also seen by j."""
    matrix = np.zeros((len(views), len(views)))
    for i, view in enumerate(views):
        points = view.unproject()
        if not len(points):
            continue
        for j, target in enumerate(views):
            _, pixels, z = target.project(points)
            matrix[i, j] = _matches(z, target.depth.ravel()[pixels]).sum() / len(points)
    return matrix


def select(matrix: np.ndarray, limit: int) -> list[int]:
    """E1–E3. Break ties in timeline order and never bridge disconnected views."""
    overlap = (matrix + matrix.T) / 2
    connected = np.minimum(matrix, matrix.T) >= MIN_OVERLAP
    eligible = np.diag(matrix) > 0
    covered = np.zeros(len(matrix))
    selected: list[int] = []
    while eligible.any() and len(selected) < limit:
        score = np.maximum(overlap, covered).mean(axis=1)
        index = int(np.argmax(np.where(eligible, score, -1)))
        selected.append(index)
        covered = np.maximum(covered, overlap[index])
        eligible = connected[selected].any(axis=0)
        eligible[selected] = False
    return selected


@dataclass
class Cloud:
    frame: int
    points: np.ndarray
    colors: np.ndarray


def _color(root: Path, plate: Plate, size: list[int], step: int) -> np.ndarray:
    path = root / f"frame-{plate.frame:06d}.png"
    _check(path, plate.beauty)
    image = _png(path, (size[0], size[1]))
    if image.mode != "RGB":
        raise ValueError(f"Expected an opaque RGB plate: {path}")
    return np.asarray(image)[::step, ::step]


def _write_cloud(path: Path, clouds: list[Cloud], count: int) -> None:
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {count}\nproperty float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "property int frame\nend_header\n"
    )
    with path.open("xb") as stream:
        stream.write(header.encode("ascii"))
        for cloud in clouds:
            rows = np.empty(len(cloud.points), [("xyz", "<f4", 3), ("rgb", "u1", 3), ("f", "<i4")])
            rows["xyz"], rows["rgb"], rows["f"] = cloud.points, cloud.colors, cloud.frame
            rows.tofile(stream)


def preview(target: View, clouds: list[Cloud]) -> tuple[np.ndarray, np.ndarray]:
    """Forward project other views only. Never use target colors or depths for visibility."""
    zbuffer = np.full(target.depth.size, np.inf)
    rgba = np.zeros((target.depth.size, 4), dtype=np.uint8)
    sources = [cloud for cloud in clouds if cloud.frame != target.frame]
    for cloud in sources:
        _, dst, z = target.project(cloud.points)
        np.minimum.at(zbuffer, dst, z)
    # Reduce sampling noise on the front surface without blending across occlusions.
    total = np.zeros((target.depth.size, 3))
    count = np.zeros(target.depth.size, dtype=int)
    for cloud in sources:
        src, dst, z = target.project(cloud.points)
        visible = z <= zbuffer[dst] * 1.005
        np.add.at(total, dst[visible], cloud.colors[src[visible]])
        np.add.at(count, dst[visible], 1)
    seen = count > 0
    rgba[seen, :3] = np.rint(total[seen] / count[seen, None])
    rgba[seen, 3] = 255
    shape = target.depth.shape
    return rgba.reshape(*shape, 4), zbuffer.reshape(shape)


def _review(work: Path | None, view: View, rgb: np.ndarray, clouds: list[Cloud]) -> Data:
    rgba, z = preview(view, clouds)
    valid = view.depth > 0
    seen = np.isfinite(z)
    match = valid & seen & _matches(z, view.depth)
    missing = valid & ~seen
    conflict = valid & seen & ~match
    extra = seen & ~valid
    delta = np.abs(rgb.astype(np.int16) - rgba[:, :, :3]).max(axis=2)
    row: Data = dict(
        frame=view.frame,
        observed=int(valid.sum()),
        consistent=int(match.sum()),
        missing=int(missing.sum()),
        depth_conflict=int(conflict.sum()),
        extra=int(extra.sum()),
        coverage=float(match.sum() / valid.sum())
        if valid.any() and any(cloud.frame != view.frame for cloud in clouds)
        else None,
        mean_max_rgb_error=float(delta[match].mean()) if match.any() else None,
    )
    if work is not None:
        issues = np.zeros_like(rgb)
        issues[match] = delta[match, None]
        issues[missing] = [255, 0, 255]
        issues[conflict] = [255, 128, 0]
        issues[extra] = [0, 192, 255]
        name = f"frame-{view.frame:06d}.png"
        Image.fromarray(rgba).save(work / "preview" / name)
        Image.fromarray(issues).save(work / "difference" / name)
        row["preview_sha256"] = sha256(work / "preview" / name)
        row["difference_sha256"] = sha256(work / "difference" / name)
    return row


@contextmanager
def _review_directory(out: Path | None) -> Iterator[Path | None]:
    """Publish a complete review together, or use no files for an in-memory check."""
    if out is None:
        yield None
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        work = Path(temp)
        (work / "preview").mkdir()
        (work / "difference").mkdir()
        yield work
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
        os.rename(work, out)


def reconstruct(root: Path, views: int, holdout: list[int], out: Path | None = None) -> Data:
    """Reconstruct and evaluate every frame. Only an explicit destination publishes files."""
    if out is not None and (out.exists() or out.is_symlink()):
        raise FileExistsError("Use a new review directory")
    if not 1 <= views <= MAX_CANDIDATES:
        raise ValueError("Expected 1–128 source views")
    path = root / "layout.json"
    pin = sha256(path)
    layout = Layout.model_validate(read_json(path))
    frames = {plate.frame: plate for plate in layout.frames}
    if [p.frame for p in layout.frames] != list(range(layout.start, layout.end)):
        raise ValueError("Expected consecutive calibrated frames on the plate clock")
    reserved = set(holdout)
    if len(frames) < 2 or not reserved < frames.keys():
        raise ValueError("Need at least two frames and a nonempty source set outside holdouts")
    candidates = sorted(frames.keys() - reserved)
    if len(candidates) > MAX_CANDIDATES:
        indices = np.linspace(0, len(candidates) - 1, MAX_CANDIDATES, dtype=int)
        candidates = [candidates[i] for i in indices]
    # Nest the grids so every sampled candidate point survives in the review cloud.
    step = _sample(layout.size, 640)
    stride = step * _sample(layout.size, 96 * step)
    matrix = covisibility([_read_view(root, frames[i], layout.size, stride) for i in candidates])
    chosen = select(matrix, views)
    if not chosen:
        raise ValueError("No sampled surfaces in source views")
    selected = [candidates[i] for i in chosen]
    clouds = []
    for i in selected:
        source = _read_view(root, frames[i], layout.size, step)
        rgb = _color(root, frames[i], layout.size, step)
        clouds.append(Cloud(i, source.unproject(), rgb[source.depth > 0]))

    count = sum(len(cloud.points) for cloud in clouds)
    with _review_directory(out) as work:
        if work is not None:
            _write_cloud(work / "world.ply", clouds, count)
        rows = []
        for plate in layout.frames:
            view = _read_view(root, plate, layout.size, step)
            rgb = _color(root, plate, layout.size, step)
            rows.append(_review(work, view, rgb, clouds))
        _check(path, pin)
        report: Data = dict(
            version="astrally.atlas/1",
            layout_sha256=pin,
            scene_sha256=layout.scene_sha256,
            fps=layout.fps,
            size=layout.size,
            selection_stride=stride,
            candidates=candidates,
            covisibility=matrix.tolist(),
            selected=selected,
            holdout=sorted(reserved),
            review_stride=step,
            points=count,
            frames=rows,
            visual_review="pending",
        )
        if work is not None:
            report["cloud_sha256"] = sha256(work / "world.ply")
            save(work / "report.json", report)
    return report


def command(args: argparse.Namespace) -> Data:
    result = reconstruct(args.layout, args.views, args.holdout, args.out)
    return dict(
        report=str(args.out / "report.json"),
        selected=result["selected"],
        points=result["points"],
        frames=len(result["frames"]),
    )
