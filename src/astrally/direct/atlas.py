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
    sky: np.ndarray | None = None

    def unproject(self, depth: np.ndarray | None = None) -> np.ndarray:
        depth = self.depth if depth is None else depth
        y, x = np.nonzero(depth)
        z = depth[y, x]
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
    sky = depth == 1e10
    depth[(depth < camera.clip_start) | (depth >= far)] = 0
    matrix[:2] /= step
    shift = 0.5 - 0.5 / step
    if camera.perspective:
        matrix[:2] += shift * matrix[2]
    else:
        matrix[:2, 3] += shift
    return View(plate.frame, matrix, camera.perspective, camera.clip_start, far, depth, sky)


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


def _border_visibility(views: list[View], size: list[int], step: int) -> np.ndarray:
    """Fraction of each candidate's outer surface samples inside another camera."""
    result = np.zeros((len(views), len(views)))
    right, bottom = (np.asarray(size) - 1) / step + 0.5
    for i, view in enumerate(views):
        h, w = view.depth.shape
        y, x = np.nonzero(view.depth)
        border = np.minimum.reduce([x, y, w - x - 1, h - y - 1]) < 2
        points = view.unproject()[border]
        if not len(points):
            result[i] = 1  # No finite rim to protect.
            continue
        for j, other in enumerate(views):
            if i == j:
                continue
            matrix = other.projection
            u, v, z = (points @ matrix[:, :3].T + matrix[:, 3]).T
            valid = (z >= other.near) & (z < other.far)
            if other.perspective:
                np.divide(u, z, out=u, where=valid)
                np.divide(v, z, out=v, where=valid)
            # Allow the two-pixel reconstruction footprint at the image edge.
            margin = np.minimum.reduce([u - 0.5, v - 0.5, right - u, bottom - v])
            result[i, j] = (valid * np.clip(1 + margin * step / 2, 0, 1)).mean()
    return result


def _guard_borders(matrix: np.ndarray, border: np.ndarray, chosen: list[int]) -> list[int]:
    """Repair severe leave-one-out exposure without adding sources or breaking connectivity."""
    if len(chosen) < 2 or len(chosen) == len(matrix):
        return chosen
    connected = np.minimum(matrix, matrix.T) >= MIN_OVERLAP
    eligible = connected[chosen].any(axis=0)
    # Ignore disconnected components that the original selection cannot cover.
    rim = border[eligible]
    initial = chosen
    worst = rim[:, initial].max(axis=1).min()
    if worst >= 0.5:
        return chosen
    overlap = matrix.copy()
    np.fill_diagonal(overlap, 0)
    overlap = overlap[eligible]

    def score(group):
        # The mean directed overlap protects interiors while the worst
        # independently covered rim discourages a single exposed frame.
        return overlap[:, group].max(axis=1).mean() + 0.1 * rim[:, group].max(axis=1).min()

    for _ in range(4):
        best, value = chosen, score(chosen)
        for new in np.flatnonzero(eligible):
            if new in chosen:
                continue
            for slot in range(len(chosen)):
                group = chosen.copy()
                group[slot] = int(new)
                candidate = score(group)
                if candidate <= value:
                    continue
                if all(connected[g, group[:j]].any() for j, g in enumerate(group) if j):
                    best, value = group, candidate
        if best is chosen:
            break
        chosen = best
    return chosen if rim[:, chosen].max(axis=1).min() > worst else initial


def _edge_colors(rgb: np.ndarray, depth: np.ndarray, sky: np.ndarray) -> np.ndarray:
    """Separate antialiased silhouette colors before rotating the environment.

    A pixel's single depth sample need not represent all the color samples.
    Use interior donors on both sides. Correct only mixtures along the local
    foreground-to-sky color axis, leaving unrelated highlights intact.
    """
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(sky, 1, mode="edge"), (3, 3))
    interior = windows.all(axis=(-1, -2))
    edge = windows.any(axis=(-1, -2)) & ~interior
    y, x = np.nonzero(edge)
    if not len(x):
        return rgb
    samples = rgb[y, x].astype(float)
    sums = np.zeros((2, len(x), 3))
    count = np.zeros((2, len(x), 1))
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            p = (y + dy).clip(0, depth.shape[0] - 1), (x + dx).clip(0, depth.shape[1] - 1)
            same = (~edge[p]) & (depth[p] > 0) & _matches(depth[p], depth[y, x])
            valid = np.stack((same, interior[p]))[:, :, None]
            sums += valid * rgb[p]
            count += valid
    foreground, background = sums / np.maximum(count, 1)
    axis = background - foreground
    fraction = ((samples - foreground) * axis).sum(axis=1) / np.maximum((axis**2).sum(axis=1), 1)
    spill = axis * fraction[:, None]
    residual = np.linalg.norm(foreground + spill - samples, axis=1)
    mixed = (fraction > 0) & (fraction < 1) & (residual < 25) & (count.min(axis=0)[:, 0] > 0)
    # Leave most of the pixel filter intact for thin elements.
    samples[mixed] -= 0.20 * spill[mixed]
    clear = sky[y, x] & (count[1, :, 0] > 0)
    samples[clear] = background[clear]
    result = rgb.copy()
    result[y, x] = np.rint(samples).clip(0, 255)
    return result


@dataclass
class Cloud:
    frame: int
    points: np.ndarray
    colors: np.ndarray
    center: np.ndarray | None = None
    directions: np.ndarray | None = None
    sky_colors: np.ndarray | None = None
    filtered: np.ndarray | None = None
    plate: tuple[View, np.ndarray] | None = None

    @classmethod
    def from_view(cls, source: View, rgb: np.ndarray) -> Cloud:
        """Retain sky samples as directions, separate from the metric point cloud."""
        cloud = cls(source.frame, source.unproject(), rgb[source.depth > 0])
        if source.perspective:
            inverse = np.linalg.inv(source.projection[:, :3])
            cloud.center = -inverse @ source.projection[:, 3]
            if source.sky is not None and source.sky.any():
                y, x = np.nonzero(source.sky)
                cloud.directions = np.column_stack((x + 0.5, y + 0.5, np.ones(len(x)))) @ inverse.T
                filtered = _edge_colors(rgb, source.depth, source.sky)
                cloud.sky_colors = filtered[source.sky]
                cloud.filtered = filtered[source.depth > 0]
                cloud.plate = source, np.ascontiguousarray(rgb)
        return cloud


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


def _splat(
    target: View, points: np.ndarray, colors: np.ndarray, *, sky: bool = False
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rasterize one layer. A ray at infinity rotates but never translates."""
    matrix = target.projection
    xyz = points @ matrix[:, :3].T
    if not sky:
        xyz += matrix[:, 3]
    x, y, z = xyz.T
    valid = (z > 0) if sky else (z >= target.near) & (z < target.far)
    if target.perspective:
        np.divide(x, z, out=x, where=valid)
        np.divide(y, z, out=y, where=valid)
    h, w = target.depth.shape
    size = h * w
    keep = valid & (x >= 0) & (x < w) & (y >= 0) & (y < h)
    inv = 1.0 / z[keep]
    rgb = colors[keep]
    # Each sample contributes a tent centred at its exact subpixel location.
    x, y = x[keep] - 0.5, y[keep] - 0.5
    left, top = np.floor(x).astype(int), np.floor(y).astype(int)
    x -= left
    y -= top
    inv_z = np.zeros(size)
    strength = np.zeros(size)
    taps = []
    weights = np.zeros(size)
    total = np.zeros((3, size))
    for dx, wx in ((0, 1 - x), (1, x)):
        for dy, wy in ((0, 1 - y), (1, y)):
            weight = wx * wy
            good = (
                (weight > 1e-7)
                & (left + dx >= 0)
                & (left + dx < w)
                & (top + dy >= 0)
                & (top + dy < h)
            )
            dst = (top[good] + dy) * w + left[good] + dx
            a = weight[good]
            taps.append((dst, a, np.flatnonzero(good)))
            if not sky:
                np.maximum.at(strength, dst, a)
    if not sky:
        # Nearer surfaces win similarly strong footprints. Smaller contributions
        # retain partial visibility at their edges.
        for dst, a, src in taps:
            central = a >= strength[dst] * 0.85
            np.maximum.at(inv_z, dst[central], inv[src[central]])
    for dst, a, src in taps:
        if not sky:
            behind = inv[src] < inv_z[dst] * (1 - DEPTH_TOLERANCE)
            a[behind] *= 1 - strength[dst[behind]]
        weights += np.bincount(dst, a, minlength=size)
        for channel in range(3):
            total[channel] += np.bincount(dst, a * rgb[src, channel], minlength=size)
    np.divide(total, weights, out=total, where=weights > 0)
    return inv_z, np.minimum(weights, 1), total.T


def _consensus(layers: np.ndarray, votes: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Pick an observed depth, favouring the front layer on an exact tie."""
    z = np.full(weight.size, np.inf)
    # Bound sorting scratch space even for 128 source cameras.
    for start in range(0, weight.size, 16384):
        block = slice(start, start + 16384)
        order = np.argsort(-layers[:, block], axis=0)
        cumulative = np.cumsum(np.take_along_axis(votes[:, block], order, axis=0), axis=0)
        col = np.arange(order.shape[1])
        winner = order[(cumulative >= weight[block] * 0.5).argmax(axis=0), col]
        inv = layers[winner, start + col]
        np.divide(1.0, inv, out=z[block], where=inv > 0)
    return z


def _sample_silhouettes(
    target: View,
    sources: list[Cloud],
    priority: np.ndarray,
    rgba: np.ndarray,
    z: np.ndarray,
    uncertain: np.ndarray,
) -> None:
    """Gather antialiased color at the reconstructed surface in each source camera."""
    use = uncertain & np.isfinite(z)
    if not use.any():
        return
    points = target.unproject(np.where(use, z, 0).reshape(target.depth.shape))
    total = np.zeros_like(points)
    weight = np.zeros(len(points))
    for cloud, importance in zip(sources, priority, strict=True):
        if cloud.plate is None:
            continue
        view, rgb = cloud.plate
        if view.sky is None:
            continue
        h, w = view.depth.shape
        u, v, d = (points @ view.projection[:, :3].T + view.projection[:, 3]).T
        valid = (d >= view.near) & (d < view.far)
        u = np.divide(u, d, out=u, where=valid) - 0.5
        v = np.divide(v, d, out=v, where=valid) - 0.5
        valid &= (u >= 0) & (u < w - 1) & (v >= 0) & (v < h - 1)
        idx = np.flatnonzero(valid)
        left, top = u[idx].astype(int), v[idx].astype(int)
        fx, fy = u[idx] - left, v[idx] - top
        support = np.zeros(len(idx))
        sky = np.zeros(len(idx))
        samples = np.zeros((len(idx), 3))
        for dx, wx in ((0, 1 - fx), (1, fx)):
            for dy, wy in ((0, 1 - fy), (1, fy)):
                tap = top + dy, left + dx
                match = _matches(d[idx], view.depth[tap])
                support += wx * wy * match
                sky += wx * wy * view.sky[tap]
                samples += (wx * wy * (match | view.sky[tap]))[:, None] * rgb[tap]
        # Allow partial sky coverage, never a vote from an occluded surface.
        confidence = importance * support
        total[idx] += confidence[:, None] * samples
        weight[idx] += confidence * (support + sky)
    # Retain the forward projection where the reverse footprint is poorly supported.
    prior = weight[:, None] + 0.1
    rgba[use, :3] = np.rint((total + rgba[use, :3] * prior) / (weight[:, None] + prior))


def _reject_isolated(rgba: np.ndarray, uncertain: np.ndarray) -> None:
    """Limit isolated color excursions at poorly supported silhouettes only."""
    y, x = np.nonzero(uncertain & (rgba[:, :, 3] > 0))
    if not len(x):
        return
    padded = np.pad(rgba, ((1, 1), (1, 1), (0, 0)), mode="edge")
    neighbors = np.stack(
        [padded[y + j, x + i] for j in range(3) for i in range(3) if (i, j) != (1, 1)]
    )
    # Only constrain excursions outside the entire local range. One
    # supporting neighbor suffices to preserve a branch or leaf tip.
    valid = (neighbors[:, :, 3] > 0).all(axis=0)
    colors = neighbors[:, :, :3].astype(np.int16)
    center = rgba[y, x, :3].astype(np.int16)
    limited = np.clip(center, colors.min(axis=0) - 8, colors.max(axis=0) + 8)
    rgba[y[valid], x[valid], :3] = limited[valid]


def preview(target: View, clouds: list[Cloud]) -> tuple[np.ndarray, np.ndarray]:
    """Use only camera calibration and image dimensions from the target."""
    sources = [c for c in clouds if c.frame != target.frame]
    shape = target.depth.shape
    size = target.depth.size
    rgba = np.zeros((size, 4), dtype=np.uint8)
    if not sources:
        return rgba.reshape(*shape, 4), np.full(shape, np.inf)
    distances = np.ones(len(sources))
    if target.perspective and all(c.center is not None for c in sources):
        origin = np.linalg.solve(target.projection[:, :3], -target.projection[:, 3])
        distances = np.linalg.norm(np.array([c.center for c in sources]) - origin, axis=1)
    # Prefer nearby cameras, but avoid a singular weight when the camera passes a source.
    scale = max(float(np.median(distances)) * 0.35, 1e-8)
    priority = 1 / (1 + (distances / scale) ** 2) ** 1.5
    # Approach a leave-one-out frame gradually instead of removing a dominant
    # source abruptly for one exposure.
    priority *= [min(1, abs(c.frame - target.frame) / 3) for c in sources]
    layers = np.empty((len(sources), size), dtype=np.float32)
    votes = np.empty_like(layers)
    color = np.zeros((size, 3))
    color_weight = np.zeros(size)
    background = np.zeros_like(color)
    sky_weight = np.zeros(size)
    for j, cloud in enumerate(sources):
        samples = cloud.colors if cloud.filtered is None else cloud.filtered
        depth, support, rgb = _splat(target, cloud.points, samples)
        layers[j] = depth
        votes[j] = priority[j] * support
        # Partially covered footprints carry less reliable color at occlusions.
        confidence = votes[j] * support
        color_weight += confidence
        color += confidence[:, None] * rgb
        if target.perspective and cloud.directions is not None and cloud.sky_colors is not None:
            _, alpha, sky_rgb = _splat(target, cloud.directions, cloud.sky_colors, sky=True)
            alpha *= priority[j]
            background += alpha[:, None] * sky_rgb
            sky_weight += alpha
    weight = votes.sum(axis=0)
    seen = weight > 0
    np.divide(color, color_weight[:, None], where=seen[:, None], out=color)
    np.divide(background, sky_weight[:, None], where=(sky_weight > 0)[:, None], out=background)
    # Sky has no finite depth. At a silhouette use fractional foreground
    # coverage to composite it and reject weak foreground outliers.
    support = np.divide(
        weight, weight + sky_weight, out=np.zeros_like(weight), where=(weight + sky_weight) > 0
    )
    # Foreground at half coverage or higher lies in front of the environment.
    t = np.minimum(support * 2, 1)
    alpha = (t * t * (3 - 2 * t))[:, None]
    rgba[:, :3] = np.rint(color * alpha + background * (1 - alpha)).clip(0, 255)
    rgba[seen | (sky_weight > 0), 3] = 255
    z = _consensus(layers, votes, weight)
    z[support < 0.25] = np.inf
    image = rgba.reshape(*shape, 4)
    if len(sources) > 1:
        # Multiple layers or a single weak vote at a sky boundary.
        uncertain = (weight < priority.sum() * 0.8) | (sky_weight > 0)
        if target.perspective and any(c.plate is not None for c in sources):
            _sample_silhouettes(target, sources, priority, rgba, z, uncertain)
        _reject_isolated(image, uncertain.reshape(shape))
    return image, z.reshape(shape)


def _presentation(rgba: np.ndarray, depth: np.ndarray) -> np.ndarray:
    """Interpolate only from original samples, never propagating filled colors."""
    valid = rgba[:, :, 3] > 0
    if not valid.any() or valid.all():
        return rgba
    filled = rgba.copy()
    h, w = valid.shape
    # Integral sums let each hole sample an expanding area of real colors.
    # A deeper gap needs a wider support area than a one-pixel pinhole.
    sky = valid & ~np.isfinite(depth)
    # Mixed silhouette pixels carry some foreground color. Do not copy
    # those colors into the middle of a newly revealed sky opening.
    interior = np.lib.stride_tricks.sliding_window_view(np.pad(sky, 1, mode="edge"), (3, 3)).all(
        axis=(-2, -1)
    )
    samples = np.zeros((h, w, 8), dtype=np.int32)
    samples[:, :, :3] = rgba[:, :, :3] * valid[:, :, None]
    samples[:, :, 3] = valid
    samples[:, :, 4:7] = rgba[:, :, :3] * interior[:, :, None]
    samples[:, :, 7] = interior
    sums = np.pad(samples, ((1, 0), (1, 0), (0, 0)))
    np.cumsum(sums, axis=0, out=sums)
    np.cumsum(sums, axis=1, out=sums)

    def area(y, x, r):
        top, bottom = np.maximum(y - r, 0), np.minimum(y + r + 1, h)
        left, right = np.maximum(x - r, 0), np.minimum(x + r + 1, w)
        return sums[bottom, right] - sums[top, right] - sums[bottom, left] + sums[top, left]

    y, x = np.nonzero(~valid)
    for radius in range(1, max(h, w) // 32 + 1):
        if not len(x):
            break

        found = area(y, x, radius)[:, 3] > 0
        if found.any():
            yy, xx = y[found], x[found]
            donors = area(yy, xx, radius + radius // 2)
            color = donors[:, :3] / donors[:, 3:4]
            # Receding foreground edges reveal the background. Prefer nearby
            # sky observations to pulling the foreground across an opening.
            outer = area(yy, xx, max(2 * radius + 2, min(15, max(h, w) // 32)))
            sky_color = outer[:, 4:7] / np.maximum(outer[:, 7:], 1)
            sky_share = np.minimum(1, 12 * outer[:, 7:] / outer[:, 3:4])
            color += sky_share * (sky_color - color)
            filled[yy, xx, :3] = np.rint(color)
            filled[y[found], x[found], 3] = 255
            y, x = y[~found], x[~found]
    return filled


def _review(work: Path | None, view: View, rgb: np.ndarray, clouds: list[Cloud]) -> Data:
    rgba, z = preview(view, clouds)
    valid = view.depth > 0
    seen = np.isfinite(z)
    match = valid & seen & _matches(z, view.depth)
    missing = valid & ~seen
    conflict = valid & seen & ~match
    extra = seen & ~valid
    delta = np.abs(rgb.astype(np.int16) - rgba[:, :, :3]).max(axis=2)
    display = _presentation(rgba, z)
    row: Data = dict(
        frame=view.frame,
        observed=int(valid.sum()),
        consistent=int(match.sum()),
        missing=int(missing.sum()),
        depth_conflict=int(conflict.sum()),
        extra=int(extra.sum()),
        sky_pixels=int(((~seen) & (rgba[:, :, 3] > 0)).sum()),
        extended_pixels=int((display[:, :, 3] != rgba[:, :, 3]).sum()),
        transparent_pixels=int((display[:, :, 3] == 0).sum()),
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
        Image.fromarray(rgba).save(work / "projection" / name)
        Image.fromarray(display).save(work / "preview" / name)
        Image.fromarray(issues).save(work / "difference" / name)
        row["preview_sha256"] = sha256(work / "preview" / name)
        row["projection_sha256"] = sha256(work / "projection" / name)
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
        (work / "projection").mkdir()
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
    coarse = [_read_view(root, frames[i], layout.size, stride) for i in candidates]
    matrix = covisibility(coarse)
    initial = select(matrix, views)
    chosen = initial
    if 1 < len(initial) < len(coarse):
        chosen = _guard_borders(matrix, _border_visibility(coarse, layout.size, stride), initial)
    if not chosen:
        raise ValueError("No sampled surfaces in source views")
    selected = [candidates[i] for i in chosen]
    clouds = []
    for i in selected:
        source = _read_view(root, frames[i], layout.size, step)
        rgb = _color(root, frames[i], layout.size, step)
        clouds.append(Cloud.from_view(source, rgb))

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
            surface_depth_frames=sum(
                1
                for p in layout.frames
                if p.calibration and p.calibration.depth_source == "surface"
            ),
            candidates=candidates,
            covisibility=matrix.tolist(),
            selected=selected,
            initial_selection=[candidates[i] for i in initial],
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
