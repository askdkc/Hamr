"""Sparse, bidirectionally verified ink landmarks for a single pair of pinned drawings."""

import numpy as np


def locate(first, second, basis, controls):
    import cv2

    rgba, owners = first
    other, labels = second
    a, b = [cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY) for image in (rgba, other)]
    corners = cv2.goodFeaturesToTrack(
        a, 1200, 0.003, 7, mask=(rgba[:, :, 3] > 128).astype(np.uint8)
    )
    if corners is None:
        return None
    points = corners[:, 0, :]
    x, y = points.astype(int).T
    # Initialise the short ink searches with each material's projected joint.
    joints = controls[owners[y, x]]
    predicted = points + (basis[1] - basis[0])[joints, :2]
    opts = dict(winSize=(17, 17), maxLevel=2, flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
    dest, ok, error = cv2.calcOpticalFlowPyrLK(a, b, points, predicted.astype(np.float32), **opts)
    back, valid, _ = cv2.calcOpticalFlowPyrLK(b, a, dest, points.copy(), **opts)
    u, v = np.rint(dest).astype(int).T
    h, w = a.shape
    keep = (ok.ravel() != 0) & (valid.ravel() != 0) & (error.ravel() < 13)
    keep &= (u >= 0) & (u < w) & (v >= 0) & (v < h)
    keep &= labels[v.clip(0, h - 1), u.clip(0, w - 1)] == owners[y, x]
    keep &= np.linalg.norm(back - points, axis=1) < 0.8
    keep &= np.linalg.norm(dest - predicted, axis=1) < 40
    if not keep.any():
        return None
    return points[keep] + 0.5, dest[keep] + 0.5, joints[keep]


def _edges(rgba):
    import cv2

    alpha = rgba[:, :, 3]
    inside = (alpha > 127).astype(np.uint8)
    edge = inside - cv2.erode(inside, np.ones((3, 3), np.uint8))
    normal = cv2.spatialGradient(alpha)
    gradient = np.stack(normal, axis=2).astype(float)
    norm = np.linalg.norm(gradient, axis=2, keepdims=True)
    return edge, gradient / np.maximum(1, norm)


def silhouette(first, second, basis, controls):
    """Normal-compatible, same-owner boundaries. Reject cropped and occluded runs."""
    import cv2

    rgba, owners = first
    other, labels = second
    a, n0 = _edges(rgba)
    b, n1 = _edges(other)
    y, x = np.nonzero(a)
    v, u = np.nonzero(b)
    if not len(x) or not len(u):
        return None
    points = np.stack([x, y], axis=1)
    joints = controls[owners[y, x]]
    expected = points + (basis[1] - basis[0])[joints, :2]
    h, w = a.shape
    i, j = np.rint(expected).astype(int).T
    dist, nearest = cv2.distanceTransformWithLabels(
        1 - b, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    i = i.clip(0, w - 1)
    j = j.clip(0, h - 1)
    k = nearest[j, i] - 1
    tx, ty = u[k], v[k]
    valid = (dist[j, i] < 25) & (labels[ty, tx] == owners[y, x])
    valid &= (n0[y, x] * n1[ty, tx]).sum(axis=1) > 0.8
    valid &= (tx > 1) & (ty > 1) & (tx < w - 2) & (ty < h - 2)
    selected = np.flatnonzero(valid)[::6]
    if not len(selected):
        return None
    return (points[selected] + 0.5, np.stack([tx, ty], axis=1)[selected] + 0.5, joints[selected])


def bind(domain, first, second, controls):
    args = first.textures["all"], second.textures["all"], (first.bind, second.bind), controls
    matches = [x for x in (locate(*args), silhouette(*args)) if x is not None]
    if not matches:
        return
    start, end, joints = [np.concatenate(v) for v in zip(*matches, strict=True)]
    # Map each point into its own connected triangle. Never bridge an alpha gap.
    pitch = domain.pitch
    cells = {tuple(p): i for i, p in enumerate(domain.rest[domain.faces[::2, 0]] // pitch)}
    grid = start / pitch
    indices = np.array([cells[tuple(p)] for p in np.floor(grid)])
    u, v = (grid % 1).T
    triangles = domain.faces[2 * indices + (v > u)]
    weights = np.stack(
        [1 - np.maximum(u, v), np.where(v > u, u, u - v), np.where(v > u, v - u, v)], axis=1
    )
    domain.landmarks = triangles, weights, end - start, joints
