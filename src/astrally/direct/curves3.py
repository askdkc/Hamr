"""Persistent, keyed image curves transported on evaluated 3D triangles."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def resample(points, count):
    path = np.asarray(points, dtype=float)
    path = np.vstack([path, path[:1]])
    length = np.r_[0, np.linalg.norm(np.diff(path, axis=0), axis=1).cumsum()]
    if length[-1] < 1e-6:
        raise ValueError("Degenerate stroke")
    grid = np.arange(count) * length[-1] / count
    return np.column_stack([np.interp(grid, length, x) for x in path.T])


def correspond(source, target):
    """Find the cyclic offset and orientation of a closed material curve."""
    if source.shape != target.shape:
        raise ValueError("Stroke sampling changed without a topology event")

    def centered(points):
        p = points - points.mean(axis=0)
        return p / max(1, np.linalg.norm(p))

    a = centered(source)
    candidates = [np.roll(p, j, axis=0) for p in (target, target[::-1]) for j in range(len(p))]

    def energy(candidate):
        residual = centered(candidate) - a
        tangent = np.roll(residual, 1, axis=0) - residual
        return (residual**2 + 0.5 * tangent**2).sum()

    return min(candidates, key=energy)


def outline(ids, value, count=32):
    import cv2

    mask = (ids == value).astype(np.uint8)
    curves, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not curves:
        raise ValueError("Missing registered component")
    path = max(curves, key=len)[:, 0, :]
    if len(path) < 3:
        raise ValueError("Insufficient contour samples")
    return resample(path + 0.5, count)


@dataclass
class Anchors:
    triangles: np.ndarray
    weights: np.ndarray
    offset: np.ndarray
    ribbon: np.ndarray

    def at(self, mesh, tick):
        points = mesh.at(tick)[mesh.faces[self.triangles]]
        return np.einsum("ij,ijk->ik", self.weights, points[:, :, :2]) + self.offset

    def record(self):
        return dict(
            surface=(self.triangles + 1).tolist(),
            barycentric=self.weights.tolist(),
            offset_px=self.offset.tolist(),
            ribbon=self.ribbon.tolist(),
        )


def attach(mesh, tick, part, points):
    """Project onto the named surface, including surfaces behind other components.

    The offset beyond the projected boundary is an image-plane ribbon. Locate
    the closest point on a projected triangle edge, keeping its longitudinal
    coordinate and transporting the transverse offset independently.
    """
    indices = np.flatnonzero(mesh.owner == mesh.ids[part])
    if not len(indices):
        raise ValueError("Unbound 3D part")
    vertices = mesh.at(tick)[mesh.faces[indices]].astype(float)
    xy = vertices[:, :, :2]
    a, b, c = xy.transpose(1, 0, 2)
    d = b - a
    e = c - a
    det = d[:, 0] * e[:, 1] - d[:, 1] * e[:, 0]
    good = abs(det) > 1e-7
    det[~good] = 1.0
    edge = np.roll(xy, -1, axis=1) - xy
    norm = np.maximum((edge**2).sum(axis=2), 1e-10)
    chosen = []
    bary = []
    extension = []
    for point in points:
        x, y = (point - a).T
        u = (x * e[:, 1] - y * e[:, 0]) / det
        v = (d[:, 0] * y - d[:, 1] * x) / det
        inside = good & (u >= 0) & (v >= 0) & (u + v <= 1)
        if inside.any():
            z = vertices[:, :, 2]
            depth = z[:, 0] * (1 - u - v) + z[:, 1] * u + z[:, 2] * v
            k = int(np.where(inside, depth, np.inf).argmin())
            w = [1 - u[k] - v[k], u[k], v[k]]
        else:
            along = np.clip(((point - xy) * edge).sum(axis=2) / norm, 0, 1)
            delta = xy + along[:, :, None] * edge - point
            k, j = np.unravel_index(np.argmin((delta**2).sum(axis=2)), norm.shape)
            w = np.zeros(3)
            w[j] = 1 - along[k, j]
            w[(j + 1) % 3] = along[k, j]
        chosen.append(indices[k])
        bary.append(w)
        extension.append(not inside.any())
    weights = np.array(bary)
    triangles = np.array(chosen)
    anchored = np.einsum("ij,ijk->ik", weights, mesh.at(tick)[mesh.faces[triangles], :2])
    return Anchors(triangles, weights, points - anchored, np.array(extension))


@dataclass
class Stroke:
    id: str
    owner: str
    part: str
    samples: dict
    anchors: dict

    def between(self, mesh, a, b, t):
        if not a <= t <= b or a == b:
            raise ValueError("Invalid curve interval")
        left = self.anchors.get(a)
        right = self.anchors.get(b)
        if left is None:
            return right.at(mesh, t)
        if right is None:
            return left.at(mesh, t)
        # Exact surface transport is the integral of the per-frame motion
        # vectors along this material trajectory, without resampling drift.
        forward = left.at(mesh, t)
        backward = right.at(mesh, t)
        return forward + (backward - forward) * ((t - a) / (b - a))


def ridge(texture, ids, value):
    """Trace the centre of the darkest connected ink across an eye or brow."""
    y, x = np.nonzero((ids == value) & (texture[:, :, 3] >= 128))
    if len(y) < 16 or np.ptp(x) < 6:
        return None
    rgb = texture[y, x, :3].astype(float)
    light = rgb @ [0.299, 0.587, 0.114]
    path = []
    for col in np.linspace(x.min() + 1, x.max() - 1, 14):
        region = np.abs(x - col) < max(np.ptp(x) / 26, 1.5)
        if not region.any():
            continue
        low = np.percentile(light[region], 15)
        dark = region & (light <= low + 5)
        path.append([col + 0.5, np.median(y[dark]) + 0.5])
    if len(path) < 4:
        return None
    return np.column_stack(
        [
            np.interp(np.linspace(path[0][0], path[-1][0], 14), np.array(path)[:, 0], v)
            for v in np.array(path).T
        ]
    )


def ink_layer(strokes, ids, labels, curves, source, output):
    """Reconstruct editable centre lines on their visible owners only."""
    import cv2

    for sid, points in curves.items():
        if not sid.endswith("/ink"):
            continue
        name = strokes[sid].owner
        pigment = source[name]
        # Supersampled coordinate precision without blurring adjacent paint.
        x0, y0 = np.maximum(np.floor(points.min(axis=0)).astype(int) - 3, 0)
        x1, y1 = np.minimum(np.ceil(points.max(axis=0)).astype(int) + 4, labels.shape[::-1])
        if x1 <= x0 or y1 <= y0:
            continue
        ink = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.polylines(
            ink,
            [np.rint((points - [x0, y0]) * 16).astype(np.int32)],
            False,
            255,
            1,
            lineType=cv2.LINE_AA,
            shift=4,
        )
        selected = (labels[y0:y1, x0:x1] == ids[name]) & (ink > 0)
        tile = output[y0:y1, x0:x1, :3]
        coverage = ink[selected, None].astype(float) / 255
        tile[selected] = np.rint(
            tile[selected] * (1 - coverage) + np.minimum(tile[selected], pigment) * coverage
        )


def graph(mesh, master, keys, ids, project=attach):
    strokes = {}
    for key in keys:
        order = sorted(key.names)
        for name in order:
            chains = {"boundary": outline(key.textures["all"][1], ids[name])}
            if name.startswith(("brow", "lashes", "clip_")):
                traced = ridge(*key.textures["all"], ids[name])
                if traced is not None:
                    chains["ink"] = traced
            for curve, points in key.drawing.contours.items():
                if master.strokes[curve].part == name:
                    chains["guide_" + curve] = np.asarray(points, float)
            part = master.body.surfaces[name]
            if part not in mesh.ids:
                raise ValueError(f"Missing {part} for {name}")
            for kind, points in chains.items():
                sid = f"{master.character}/{name}/{kind}"
                stroke = strokes.setdefault(sid, Stroke(sid, name, part, {}, {}))
                if stroke.samples and kind == "boundary":
                    points = correspond(stroke.samples[max(stroke.samples)], points)
                stroke.samples[key.tick] = points
                stroke.anchors[key.tick] = project(mesh, key.tick, part, points)
    # A partial centre line needs an explicit topology event. Keep its
    # boundary and decline to guess the missing line on this take.
    return {
        sid: s
        for sid, s in strokes.items()
        if len(s.samples) == sum(s.owner in key.names for key in keys)
    }


def schedules(strokes, keys):
    # An explicitly editable material exposure per semantic component. A
    # visibility event has priority, even when its pose is between exposures.
    result = []
    for left, right in zip(keys[:-1], keys[1:], strict=True):
        parts = {}
        for name in sorted(left.names | right.names):
            event = "persist"
            if name not in left.names:
                event = "appear"
            elif name not in right.names:
                event = "hide"
            if event == "persist":
                stroke = next(
                    s for s in strokes.values() if s.owner == name and s.id.endswith("/boundary")
                )
                x, y = stroke.samples[left.tick], stroke.samples[right.tick]
                da = np.linalg.norm(x - np.roll(x, 1, axis=0), axis=1).sum()
                db = np.linalg.norm(y - np.roll(y, 1, axis=0), axis=1).sum()
                fraction = float(np.clip(da / (da + db), 0.32, 0.68))
                if name.startswith(("lash", "lid", "brow", "iris", "eye")):
                    fraction = 0.45
                elif name.startswith(("hair", "curl", "tail", "fringe")):
                    fraction = 0.61
                elif name.startswith(("arm", "upper_arm", "hand", "forearm", "sleeve")):
                    fraction = 0.38
                change = left.tick + max(1, round(fraction * (right.tick - left.tick)))
            else:
                change = right.tick
            # A partition boundary is not a layer of underpainting. A fringe
            # crossing an eyebrow and the skin beneath it share one patch of
            # pigment. Their curves, widths and trajectories remain independent.
            island = name
            if event == "persist":
                if name.startswith(
                    ("face", "brow", "eye", "lash", "lid", "iris", "fringe", "ear", "clip")
                ):
                    island = "face-contact"
                    change = left.tick + max(1, round(0.48 * (right.tick - left.tick)))
                elif name.startswith(("shirt", "undershirt", "button", "denim", "neck")):
                    island = "collar-contact"
                    change = left.tick + max(1, round(0.55 * (right.tick - left.tick)))
            parts[name] = dict(event=event, tick=change, pigment_island=island)
        result.append(dict(start=left.tick, end=right.tick, parts=parts))
    return result


def native_attach(mesh, tick, part, points):
    from .sakuga_render import _arr, _i, _library

    indices = np.flatnonzero(mesh.owner == mesh.ids[part])
    points = np.ascontiguousarray(points, dtype=np.float64)
    if (
        not len(indices)
        or points.ndim != 2
        or points.shape[1] != 2
        or not np.isfinite(points).all()
    ):
        raise ValueError("Require finite XY samples and a bound surface")
    vertices = np.ascontiguousarray(mesh.at(tick)[mesh.faces[indices]], dtype=np.float64)
    chosen = np.zeros(len(points), np.int32)
    weights = np.zeros((len(points), 3))
    ribbon = np.empty(len(points), np.uint8)
    project = _library(False).project_stroke
    double = _arr(np.float64)
    project.argtypes = [_i, _i, double, double, _arr(np.int32), double, _arr(np.uint8)]
    project.restype = None
    project(len(points), len(indices), vertices, points, chosen, weights, ribbon)
    anchored = np.einsum("ij,ijk->ik", weights, vertices[chosen, :, :2])
    return Anchors(indices[chosen], weights, points - anchored, ribbon.astype(bool))
