"""Bounded compositing of a pixel-aligned local repair."""
from __future__ import annotations

import math

import cv2
import numpy as np


def _bounds(shape, band, polygons):
    points = np.concatenate(polygons, axis=0)
    lo = points.min(axis=0).astype(np.int64) - math.ceil(band)
    hi = points.max(axis=0).astype(np.int64) + math.ceil(band) + 1
    w, h = shape
    x0, y0 = np.maximum(lo, 0)
    x1, y1 = np.minimum(hi, (w, h))
    return int(x0), int(y0), int(x1), int(y1)


def feathered_patch(base, donor, regions, *, union_contours=False):
    """Copy base and blend the donor only inside the union's feather footprint.

    Each region is (feather_px, integer OpenCV contours). Contours use the
    same fill rule as cv2.fillPoly, or are unioned with union_contours=True.
    Caller owns image alignment and color space.
    """
    if base.shape != donor.shape or base.ndim != 3 or base.dtype != np.uint8 or donor.dtype != np.uint8:
        raise ValueError("base and donor must have equal H×W×C uint8 shape")
    height, width = base.shape[:2]
    patches = []
    for band, polygons in regions:
        if not math.isfinite(band) or band <= 0 or band > max(height, width):
            raise ValueError("invalid feather width")
        polygons = [np.asarray(p) for p in polygons]
        if not polygons or any(p.dtype != np.int32 or p.ndim != 2 or p.shape[1] != 2 or len(p) < 3 for p in polygons):
            raise ValueError("expected integer N×2 contours with at least three points")
        x0, y0, x1, y1 = _bounds((width, height), band, polygons)
        if x1 <= x0 or y1 <= y0:
            continue
        mask = np.zeros((y1-y0, x1-x0), np.uint8)
        if union_contours:
            for poly in polygons:
                cv2.fillPoly(mask, [poly], 1, offset=(-x0,-y0))
        else:
            cv2.fillPoly(mask, polygons, 1, offset=(-x0,-y0))
        d = cv2.distanceTransform(1-mask, cv2.DIST_L2, 5)
        a = np.clip(1-d/band, 0, 1)
        patches.append(((x0,y0,x1,y1), a*a*(3-2*a)))
    out = base.copy()
    if not patches:
        return out
    x0=min(p[0][0] for p in patches); y0=min(p[0][1] for p in patches)
    x1=max(p[0][2] for p in patches); y1=max(p[0][3] for p in patches)
    weight = np.zeros((y1-y0,x1-x0), np.float32)
    for (l,t,r,b), alpha in patches:
        dest = weight[t-y0:b-y0,l-x0:r-x0]
        np.maximum(dest, alpha, out=dest)
    crop = np.s_[y0:y1,x0:x1]
    start = base[crop].astype(np.float32)
    delta = donor[crop].astype(np.float32) - start
    out[crop] = np.clip(np.round(start + delta*weight[...,None]),0,255).astype(np.uint8)
    return out
