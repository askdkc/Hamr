"""Orthographic silhouette fusion and an independent mesh rasterizer."""

from __future__ import annotations

import math
import struct

import numpy as np
from PIL import Image
from pydantic import Field

from astrally.harness.contracts import Vec
from astrally.movie.project import Record
from astrally.scripts.compute import available, dispatch


class EmptyVolumeError(ValueError):
    """No occupied cell at this sampling density."""


class View(Record):
    azimuth: float = Field(allow_inf_nan=False)
    elevation: float = Field(default=0, ge=-90, le=90)
    width: float = Field(default=1, gt=0, le=10000)
    target: Vec = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    crop: bool = False
    background: list[int] | None = Field(default=None, min_length=3, max_length=3)

    def axes(self):
        a, e = map(math.radians, (self.azimuth, self.elevation))
        return np.array(
            [
                [math.cos(a), math.sin(a), 0],
                [math.sin(a) * math.sin(e), -math.cos(a) * math.sin(e), -math.cos(e)],
            ]
        )

    def project(self, points, size, *, device="cpu"):
        """Select float32 MLX for previews. Fit and visibility use float64 by default."""
        if device == "mlx":
            from astrally.core.mlx_backend import project

            return project(points, self.target, self.axes(), size, self.width)
        if device != "cpu":
            raise ValueError("Expected cpu or mlx")
        return (points - self.target) @ self.axes().T * (size[0] / self.width) + np.array(size) / 2


def foreground(view, art):
    pixels = np.asarray(art)
    if view.background is None:
        alpha = pixels[:, :, 3].astype(float) / 255
        if alpha.min() == 1:
            raise ValueError("Opaque artwork requires its registered background RGB")
    else:
        if not all(0 <= x <= 255 for x in view.background) or pixels[:, :, 3].min() != 255:
            raise ValueError("Expected opaque artwork and an 8-bit RGB background")
        delta = np.max(abs(pixels[:, :, :3].astype(float) - view.background), axis=2)
        alpha = (delta > 8).astype(float)
    if not (alpha > 0.5).any():
        raise ValueError("No visible foreground in artwork")
    return alpha


def _sample(field, xy, outside=0.0):
    """Bilinear sampling. Pixels outside a crop give no constraint."""
    h, w = field.shape
    x, y = xy.T
    inside = (x >= 0) & (x < w) & (y >= 0) & (y < h)
    x, y = (x[inside] - 0.5).clip(0, w - 1), (y[inside] - 0.5).clip(0, h - 1)
    i, j = x.astype(int), y.astype(int)
    u, v = (i + 1).clip(max=w - 1), (j + 1).clip(max=h - 1)
    fx, fy = x - i, y - j
    val = (1 - fy) * ((1 - fx) * field[j, i] + fx * field[j, u]) + fy * (
        (1 - fx) * field[v, i] + fx * field[v, u]
    )
    result = np.full(len(xy), outside, dtype=float)
    result[inside] = val
    return result


def _surface(field, origin, step):
    """Surface nets with one shared vertex per boundary cell and outward quads."""
    signs = field >= 0.5
    crossings = []
    totals = np.zeros((*field.shape, 3), dtype=np.float32)
    counts = np.zeros(field.shape, dtype=np.uint8)
    axes = np.eye(3, dtype=int)
    for axis, d in enumerate(axes):
        near = [slice(None)] * 3
        near[axis] = slice(0, -1)
        far = near.copy()
        far[axis] = slice(1, None)
        p = np.argwhere(signs[tuple(near)] != signs[tuple(far)])
        a, b = field[tuple(p.T)], field[tuple((p + d).T)]
        q = p + ((0.5 - a) / (b - a)).clip(0.01, 0.99)[:, None] * d
        r, s = axes[(axis + 1) % 3], axes[(axis + 2) % 3]
        cells = np.stack([p - r - s, p - s, p, p - r], axis=1)
        for cell in cells.transpose(1, 0, 2):
            totals[tuple(cell.T)] += q
            counts[tuple(cell.T)] += 1
        reverse = ~signs[tuple(p.T)]
        cells[reverse] = cells[reverse, ::-1]
        crossings.append(cells)
    active = counts > 0
    if not active.any():
        raise EmptyVolumeError("Empty volume: check camera registration, bounds and silhouettes")
    ids = np.zeros(counts.shape, dtype=np.int32)
    ids[active] = np.arange(active.sum())
    vertices = origin + step * totals[active] / counts[active, None]
    faces = ids[tuple(np.concatenate(crossings).transpose(2, 0, 1))]
    return dict(version="astrally.world-mesh/1", vertices=vertices.tolist(), faces=faces.tolist())


def _classify(constraints, origin, step, n, device):
    """Certify flat silhouette regions, leaving a conservative border for the CPU."""
    if not constraints or n > 256 or sum(mask.size for _, mask in constraints) > 128_000_000:
        return None
    cameras = bytearray()
    labels = []
    offset = 0
    nonnegative = True
    for view, mask in constraints:
        h, w = mask.shape
        scale = w / view.width
        axes = view.axes()
        projection = np.column_stack(
            (
                axes * (step * scale),
                (origin - view.target) @ axes.T * scale + np.array([w, h]) / 2,
            )
        )
        # Keep the float32 dot-product error well below the half-pixel margin.
        # Extremely narrow crops or large coordinates use the reference path.
        bound = np.abs(projection) @ [n, n, n, 1]
        if not np.all(bound < 100000) or scale > 1e8:
            return None
        cameras.extend(struct.pack("8f4I", *projection.ravel(), w, h, offset, view.crop))
        label = np.full(mask.shape, 2, dtype=np.uint8)
        label[mask == 0] = 0
        label[mask == 1] = 1
        labels.append(label.ravel())
        nonnegative = nonnegative and bool(np.all(mask >= 0))
        offset += mask.size
    return dispatch(
        "silhouette",
        np.concatenate(labels),
        np.frombuffer(cameras, np.uint8),
        struct.pack("4I", n, len(constraints), nonnegative, 0),
        (n, n, n),
        np.uint8,
        n**3,
        device=device,
    )


def fuse(views, masks, center, span, resolution, corrections, *, device="auto"):
    """Intersect all observed cones, applying signed silhouette residuals in each camera."""
    step = span / resolution
    origin = np.array(center) - span / 2 - step / 2
    n = resolution + 2
    field = np.zeros((n, n, n), dtype=np.float32)
    constraints = []
    for name, view in views.items():
        mask = masks[name]
        # Interior stays solid, excess shrinks and missed coverage expands at the boundary.
        constraints.append((view, mask + corrections.get(name, 0)))
    if device not in ("cpu", "metal", "mlx", "auto"):
        raise ValueError("Expected auto, cpu, metal or mlx")
    labels = None
    if device in ("metal", "mlx") or (device == "auto" and resolution >= 40 and available()):
        labels = _classify(constraints, origin, step, resolution, device)
        if labels is None and device in ("metal", "mlx"):
            raise ValueError("Silhouette projection exceeds Metal precision or size limits")
    for start in range(1, n - 1, 8):
        end = min(start + 8, n - 1)
        block = field[start:end, 1:-1, 1:-1]
        if labels is None:
            grid = np.mgrid[start:end, 1 : n - 1, 1 : n - 1].reshape(3, -1).T
        else:
            block[:] = labels[start - 1 : end - 1]
            pending = np.nonzero(block == 2)
            if not len(pending[0]):
                continue
            grid = np.column_stack(pending) + [start, 1, 1]
        points = origin + grid * step
        value = np.ones(len(grid))
        for view, mask in constraints:
            xy = view.project(points, mask.shape[::-1])
            value = np.minimum(value, _sample(mask, xy, float(view.crop)))
        if labels is None:
            block[:] = value.reshape(block.shape)
        else:
            block[pending] = value
    return _surface(field, origin, step)


def _visible(mesh, view, size, *, ownership=False):
    """Return the visible triangle vertices and weights at 2x2 subpixel samples."""
    w, h = size
    xy = view.project(np.asarray(mesh["vertices"]), size) * 2
    triangles = np.array(
        [(f[0], f[i], f[i + 1]) for f in mesh["faces"] for i in range(1, len(f) - 1)]
    )
    z = np.asarray(mesh["vertices"]) @ np.cross(*view.axes())
    depth = np.full(4 * h * w, np.inf)
    owner = np.full(4 * h * w, -1, dtype=np.int32)
    weights = np.zeros((4 * h * w, 3), dtype=np.float32)
    tri = xy[triangles]
    lo = np.floor(tri.min(axis=1)).clip(0, [2 * w, 2 * h]).astype(int)
    hi = np.ceil(tri.max(axis=1)).clip(0, [2 * w, 2 * h]).astype(int)
    area = np.prod(hi - lo, axis=1)
    ends = area.cumsum()
    for first in range(0, int(ends[-1]), 250000):
        samples = np.arange(first, min(first + 250000, ends[-1]))
        idx = np.searchsorted(ends, samples, side="right")
        offset = samples - (ends[idx] - area[idx])
        width = hi[idx, 0] - lo[idx, 0]
        x = lo[idx, 0] + offset % width
        y = lo[idx, 1] + offset // width
        a, b, c = tri[idx].transpose(1, 0, 2)

        def side(p, q, x=x, y=y):
            return (q[:, 0] - p[:, 0]) * (y + 0.5 - p[:, 1]) - (q[:, 1] - p[:, 1]) * (
                x + 0.5 - p[:, 0]
            )

        u, v, t = side(a, b), side(b, c), side(c, a)
        inside = (((u >= 0) & (v >= 0) & (t >= 0)) | ((u <= 0) & (v <= 0) & (t <= 0))) & (
            abs(u + v + t) > 1e-10
        )
        ids = idx[inside]
        bary = np.stack((v[inside], t[inside], u[inside]), axis=1)
        bary /= bary.sum(axis=1, keepdims=True)
        distance = (z[triangles[ids]] * bary).sum(axis=1)
        pixels = y[inside] * (2 * w) + x[inside]
        np.minimum.at(depth, pixels, distance)
        visible = distance == depth[pixels]
        owner[pixels[visible]] = ids[visible]
        weights[pixels[visible]] = bary[visible]
    if ownership:
        return owner.reshape(2*h,2*w)
    indices = np.flatnonzero(owner >= 0)
    pixels = (indices // (4 * w)) * w + (indices % (2 * w)) // 2
    return pixels, triangles[owner[indices]], weights[indices]


def calibrate(mesh, views, masks, artwork, color):
    """Fit a single diffuse RGB attribute per vertex by pooling visible residuals."""
    n = len(mesh["vertices"])
    total = np.zeros((n, 3))
    weight = np.zeros(n)
    for key, view in views.items():
        alpha = masks[key].ravel()
        pixels, vertices, weights = _visible(mesh, view, artwork[key].size)
        rgb = np.asarray(artwork[key].convert("RGB")).reshape(-1, 3)
        for i in range(3):
            coeff = weights[:, i] * alpha[pixels]
            ids = vertices[:, i]
            weight += np.bincount(ids, weights=coeff, minlength=n)
            for c in range(3):
                total[:, c] += np.bincount(ids, weights=coeff * rgb[pixels, c], minlength=n)
    estimate = (total + np.array(color) * 0.01) / (weight[:, None] + 0.01)
    return dict(mesh, colors_srgb=np.rint(estimate).astype(int).tolist())


def render(mesh, view, size, color):
    """Render only the saved 3D surface, with no access to the reference images."""
    w, h = size
    pixels, vertices, weights = _visible(mesh, view, size)
    counts = np.bincount(pixels, minlength=w * h)
    alpha = counts.reshape(h, w) / 4
    if "colors_srgb" in mesh:
        colors = np.asarray(mesh["colors_srgb"])
        rgb = np.zeros((h * w, 3))
        for c in range(3):
            values = (colors[vertices, c] * weights).sum(axis=1)
            rgb[:, c] = np.bincount(pixels, weights=values, minlength=h * w) / np.maximum(counts, 1)
        image = Image.fromarray(np.rint(rgb).astype("uint8").reshape(h, w, 3))
    else:
        image = Image.new("RGBA", size, tuple(color))
    image.putalpha(Image.fromarray(np.rint(alpha * 255).astype("uint8")))
    if view.background is not None:
        image = Image.alpha_composite(Image.new("RGBA", size, tuple(view.background)), image)
    return image, alpha


def deform(mesh, views, masks, rendered, gain, radius):
    """Back-project signed contour errors, retaining vertex indices and UVs."""
    from PIL import ImageFilter

    vertices = np.asarray(mesh["vertices"], dtype=float)
    offsets = np.zeros_like(vertices)
    weights = np.zeros(len(vertices))
    for key, view in views.items():
        h, w = masks[key].shape
        xy = view.project(vertices, (w, h))

        def blur(alpha, r=radius):
            im = Image.fromarray(np.rint(alpha * 255).astype("uint8"))
            return np.asarray(im.filter(ImageFilter.GaussianBlur(r)), dtype=float) / 255

        actual = blur(rendered[key])
        residual = blur(masks[key]) - actual
        gy, gx = np.gradient(actual)
        grad = np.stack([_sample(gx, xy), _sample(gy, xy)], axis=1)
        strength = np.linalg.norm(grad, axis=1)
        weight = np.clip(strength * radius * 4, 0, 1)
        displacement = -_sample(residual, xy) / (strength**2 + 0.005 / radius**2)
        offsets += weight[:, None] * displacement[:, None] * (grad @ view.axes()) * (view.width / w)
        weights += weight
    offsets /= np.maximum(weights[:, None], 1)
    # Share part of each update with adjacent vertices across camera boundaries.
    edges = np.array([(f[i - 1], j) for f in mesh["faces"] for i, j in enumerate(f)])
    src, dst = edges.T
    neighbors = np.zeros_like(vertices)
    np.add.at(neighbors, src, offsets[dst])
    neighbors /= np.bincount(src, minlength=len(vertices)).clip(min=1)[:, None]
    return dict(mesh, vertices=(vertices + gain * (0.75 * offsets + 0.25 * neighbors)).tolist())
