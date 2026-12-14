"""Compare aligned, unscaled PNG object-ID passes using pixel centers."""

import math
import struct
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from astrally.scripts.compute import dispatch

from . import opencv_accel

_Ids = NDArray[np.uint8]
_Mask = NDArray[np.bool_]


def _read(path: Path) -> _Ids:
    with Image.open(path) as image:
        if image.format != "PNG" or image.mode != "L" or getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"Expected a single 8-bit grayscale PNG mask: {path}")
        return np.asarray(image, dtype=np.uint8)


def _pair(reference: Path, measured: Path) -> tuple[_Ids, _Ids]:
    ref, got = _read(reference), _read(measured)
    if ref.shape != got.shape:
        raise ValueError(f"Mask dimensions differ: {ref.shape} and {got.shape}")
    if not ref.any():
        raise ValueError("Empty reference mask")
    return ref, got


def _contour(region: _Mask) -> _Mask:
    """Inner eight-neighbor boundary including holes and the edge of the canvas."""
    interior = np.zeros_like(region)
    columns = region[:, :-2] & region[:, 1:-1] & region[:, 2:]
    interior[1:-1, 1:-1] = columns[:-2] & columns[1:-1] & columns[2:]
    return region & ~interior


def _mean_distance(source: _Mask, target: _Mask, *, device: str = "auto") -> float:
    """Exact mean distance from source pixels to their nearest target pixel."""
    indices = np.flatnonzero(source & ~target)
    if not len(indices):
        return 0.0
    h, w = target.shape
    hits = None
    if target.size < 2**31 and (device == "metal" or (device == "auto" and target.size >= 65536)):
        hits = dispatch(
            "nearest_edge",
            target,
            indices.astype(np.uint32),
            struct.pack("2I", w, h),
            (len(indices),),
            np.uint16,
            len(indices),
            device=device,
        )
    if hits is None:
        distances = _distances(target, indices)
    else:
        distances = hits.astype(np.int64)
        missing = hits == 65535
        if missing.any():
            pending = indices[missing]
            exact = opencv_accel.distances(target, pending)
            distances[missing] = _distances(target, pending) if exact is None else exact

    # Keep the original reduction order for pinned comparison receipts.
    total = 0.0
    for start in range(0, len(indices), 1024):
        total += float(np.sqrt(distances[start : start + 1024]).sum())
    return total / np.count_nonzero(source)


def _distances(target, indices):
    y, x = np.divmod(indices, target.shape[1])

    # Find the nearest target on each row from the left and right. An empty
    # row gets a distance larger than the diagonal and cannot win the minimum.
    height, width = target.shape
    cols = np.arange(width)
    far = width + height
    left = np.maximum.accumulate(np.where(target, cols, -far), axis=1)
    right = np.minimum.accumulate(np.where(target, cols, width + far)[:, ::-1], axis=1)[:, ::-1]
    horizontal_sq = np.minimum(cols - left, right - cols) ** 2

    # Minimize over rows in bounded batches, avoiding a matrix of all contour
    # pairs. Shared pixels contribute zero but still count in the denominator.
    rows = np.arange(height)[:, None]
    result = np.empty(len(x), dtype=np.int64)
    for start in range(0, len(x), 1024):
        batch = slice(start, start + 1024)
        squared = horizontal_sq[:, x[batch]] + (rows - y[batch]) ** 2
        result[batch] = squared.min(axis=0)
    return result


def compare(reference: Path, measured: Path, *, label: int | None = None) -> dict[str, float]:
    """Score nonzero silhouettes or a specific ID in two registered images.

    Chamfer averages both directional means equally. Centroids use the full
    region. An absent candidate scores zero IoU and one image diagonal of
    error for both distances. An absent reference is an input error.
    """
    if label is not None and (type(label) is not int or not 0 <= label <= 255):
        raise ValueError("Expected an integer label from 0 to 255")
    ref, got = _pair(reference, measured)
    a = ref != 0 if label is None else ref == label
    b = got != 0 if label is None else got == label
    if not a.any():
        raise ValueError(f"Empty reference region for label {label}")
    if not b.any():
        diagonal = math.hypot(*a.shape)
        return {"iou": 0.0, "chamfer_px": diagonal, "centroid_px": diagonal}

    edge_a, edge_b = _contour(a), _contour(b)
    drift = np.argwhere(a).mean(axis=0) - np.argwhere(b).mean(axis=0)
    return {
        "iou": float((a & b).sum() / (a | b).sum()),
        "chamfer_px": (_mean_distance(edge_a, edge_b) + _mean_distance(edge_b, edge_a)) / 2,
        "centroid_px": float(np.linalg.norm(drift)),
    }


def overlay(reference: Path, measured: Path, destination: Path) -> None:
    """Write a new diagnostic PNG in the original coordinates.

    Coral marks missing material, cyan marks excess, violet marks conflicting
    IDs, and gold marks a matched boss. Bright coral and cyan trace the two
    contours, with white where they coincide.
    """
    ref, got = _pair(reference, measured)
    a, b = ref != 0, got != 0
    edge_a, edge_b = _contour(a), _contour(b)
    rgb = np.empty((*a.shape, 3), dtype=np.uint8)
    rgb[:] = (14, 20, 31)
    rgb[a & b] = (64, 79, 96)
    rgb[(ref == 2) & (got == 2)] = (104, 119, 140)
    rgb[a & ~b] = (182, 52, 55)
    rgb[b & ~a] = (0, 127, 161)
    rgb[edge_a] = (255, 121, 95)
    rgb[edge_b] = (75, 232, 255)
    rgb[edge_a & edge_b] = (239, 245, 250)
    # Preserve ID errors even on one-pixel details and shared edges.
    rgb[a & b & (ref != got)] = (197, 106, 255)
    rgb[(ref == 3) & (got == 3)] = (255, 198, 64)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as handle:
        Image.fromarray(rgb).save(handle, format="PNG")
