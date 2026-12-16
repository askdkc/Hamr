"""Two-bone strip skinning for a continuous piece of ink across a joint."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np
from PIL import Image

from .pose import Cel, Segment, unit


def _columns(image: Image.Image, cel: Cel, upper: Segment, lower: Segment) -> list[list[complex]]:
    """Bind along +x. Interpolate the two transforms across the painted joint."""
    assert cel.skin
    px, py = cel.pivot
    joint = px + round(abs(upper.tip - upper.base), 9)
    radius = cel.skin.radius
    if joint - radius < 0 or joint + radius > image.width:
        raise ValueError("Skin blend region must lie inside the cel")
    edges = [joint + radius * i / 8 for i in range(-8, 9)]
    columns = []
    for x in sorted({0.0, *edges, float(image.width)}):
        weight = min(1.0, max(0.0, 0.5 + 0.5 * (x - joint) / radius))
        weight = weight * weight * (3 - 2 * weight)
        rotation = (1 - weight) * unit(upper.angle) + weight * unit(lower.angle)
        columns.append(
            [complex(x, y) for y in (0, image.height)]
            + [upper.tip + complex(x - joint, y - py) * rotation for y in (0, image.height)]
        )
    return columns


def _cross(a: complex, b: complex) -> float:
    return a.real * b.imag - a.imag * b.real


def paint_skin(
    canvas: Image.Image, image: Image.Image, cel: Cel, upper: Segment, lower: Segment
) -> None:
    """Rasterize inverse UVs at pixel centres, sharing one sample across triangle edges."""
    paint_strip(canvas, image, _columns(image, cel, upper, lower), cel.path)


def paint_strip(
    canvas: Image.Image, image: Image.Image, columns: list[list[complex]], path: str
) -> None:
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Skinned cels require the astrally[motion] OpenCV extra") from exc
    points = [p for column in columns for p in column[2:]]
    x0 = max(0, math.floor(min(p.real for p in points)))
    y0 = max(0, math.floor(min(p.imag for p in points)))
    x1 = min(canvas.width, math.ceil(max(p.real for p in points)))
    y1 = min(canvas.height, math.ceil(max(p.imag for p in points)))
    uv = np.full((max(0, y1 - y0), max(0, x1 - x0), 2), -10, dtype=np.float32)
    for left, right in pairwise(columns):
        for a, b, c, p, q, r in (
            (left[0], right[0], left[1], left[2], right[2], left[3]),
            (right[1], left[1], right[0], right[3], left[3], right[2]),
        ):
            d, e = q - p, r - p
            area = _cross(d, e)
            if area <= 1e-8:
                raise ValueError(f"Folded skin in {path}, adjust radius or split the cel")
            x = max(x0, math.floor(min(p.real, q.real, r.real)))
            y = max(y0, math.floor(min(p.imag, q.imag, r.imag)))
            end_x = min(x1, math.ceil(max(p.real, q.real, r.real)))
            end_y = min(y1, math.ceil(max(p.imag, q.imag, r.imag)))
            if end_x <= x or end_y <= y:
                continue
            dx = np.arange(x, end_x)[None, :] + 0.5 - p.real
            dy = np.arange(y, end_y)[:, None] + 0.5 - p.imag
            u = (dx * e.imag - dy * e.real) / area
            v = (dy * d.real - dx * d.imag) / area
            inside = (u >= -1e-8) & (v >= -1e-8) & (u + v <= 1 + 1e-8)
            coords = a + u[inside] * (b - a) + v[inside] * (c - a)
            tile = uv[y - y0 : end_y - y0, x - x0 : end_x - x0]
            tile[inside, 0] = coords.real - 0.5
            tile[inside, 1] = coords.imag - 0.5
    if uv.size:
        pixels = cv2.remap(
            np.asarray(image.convert("RGBa")),
            uv,
            None,
            cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
        )
        result = Image.frombytes("RGBa", (x1 - x0, y1 - y0), pixels.tobytes())
        canvas.alpha_composite(result.convert("RGBA"), (x0, y0))
