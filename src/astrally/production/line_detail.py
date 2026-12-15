"""Registered dark stroke and silhouette measurements, in source pixels."""

import numpy as np
from PIL import ImageChops, ImageFilter

from .contours import _contour, _mean_distance


def _lines(image):
    # A closing estimates the local paper tone around narrow dark strokes.
    gray = image.convert("L")
    paper = gray.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    alpha = image.getchannel("A")
    # Silhouette antialiasing is measured separately. A transparent line-only
    # plate has no solid interior and carries its ink in the alpha channel.
    interior = alpha.filter(ImageFilter.MinFilter(5))
    if interior.getbbox():
        ink = np.asarray(ImageChops.multiply(ImageChops.subtract(paper, gray), interior))
    else:
        ink = np.asarray(alpha)
    mask = ink >= 16
    area = int(mask.sum())
    # Area per run along the narrower axis, including runs on the border.
    runs = max(
        area - np.count_nonzero(mask[:, :-1] & mask[:, 1:]),
        area - np.count_nonzero(mask[:-1] & mask[1:]),
    )
    return mask, area / max(1, int(runs)), float(ink[mask].sum()) / 255


def _ratio(a, b):
    return min(a, b) / max(a, b) if a or b else 1.0


def _chamfer(a, b, device):
    if np.array_equal(a, b):
        return 0.0
    if not a.any() or not b.any():
        return None
    x, y = _contour(a), _contour(b)
    return float((_mean_distance(x, y, device=device) + _mean_distance(y, x, device=device)) / 2)


def measure_lines(art, cg, device="auto"):
    a, wa, ma = _lines(art)
    b, wb, mb = _lines(cg)
    ink = _chamfer(a, b, device)
    outline = _chamfer(*(np.asarray(i.getchannel("A")) >= 128 for i in (art, cg)), device)
    # Allow half a pixel of ink drift and one pixel of silhouette drift at 90%.
    distance = 0.0 if None in (ink, outline) else max(0.0, 1 - max(ink / 5, outline / 10))
    return dict(
        score=min(_ratio(wa, wb), _ratio(ma, mb), distance),
        width_px=[wa, wb],
        ink_mass=[ma, mb],
        ink_chamfer_px=ink,
        silhouette_chamfer_px=outline,
    )
