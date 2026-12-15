"""Build a connected material mesh only where a pinned cel has coverage."""

import numpy as np

from .sakuga_render import _arr, _i, _library


class Domain:
    def __init__(self, source, pitch, bind, controls, strokes):
        h, w = source.shape[:2]
        rows, cols = (h + pitch - 1) // pitch, (w + pitch - 1) // pitch
        alpha = np.zeros((rows * pitch, cols * pitch), np.uint8)
        alpha[:h, :w] = source[:, :, 3]
        occupied = alpha.reshape(rows, pitch, cols, pitch).max(axis=(1, 3)) > 0
        y, x = np.nonzero(occupied)
        cell = (y * (cols + 1) + x)[:, None] + [0, 1, cols + 1, cols + 2]
        cells = cell[:, [0, 1, 3, 0, 3, 2]].reshape(-1, 3)
        idx, remap = np.unique(cells.ravel(), return_inverse=True)
        self.faces = remap.reshape(-1, 3).astype(np.int32)
        uv = np.stack([idx % (cols + 1), idx // (cols + 1)], axis=1) * pitch
        self.pitch = pitch
        self.rest = uv.astype(float)
        edges = self.faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
        self.edges = np.unique(np.sort(edges, axis=1), axis=0)
        self.anchors = []
        for i in controls:
            dist = np.linalg.norm(self.rest - bind[i, :2], axis=1)
            near = np.where(dist <= max(pitch * 1.6, dist.min() + pitch * 0.5))[0]
            self.anchors.append((i, near))
        # Interpolate stage depth by inverse squared distance in the rest chart.
        d = np.sum((self.rest[:, None, :] - bind[None, controls, :2]) ** 2, axis=2)
        self.depth = 1 / (d + pitch**2)
        self.depth /= self.depth.sum(axis=1, keepdims=True)
        self.controls = controls
        self.bind = np.column_stack([self.rest, self.depth @ bind[controls, 2]])
        self.relief = np.zeros(len(self.rest))
        self.sections = {}
        self.landmarks = None
        self.stroke_samples = {}
        for name, curve in strokes.items():
            sample = np.array(curve)
            distance = np.sum((sample[:, None, :] - self.rest[None, :, :]) ** 2, axis=2)
            self.stroke_samples[name] = (distance.argmin(axis=1), sample)
        self.solve = _library(False).arap
        self.solve.argtypes = [_i, _i, _arr(np.int32)] + [_arr(np.float64)] * 4
        self.solve.restype = None
        self.constrain = _library(False).area_constraints
        self.constrain.argtypes = [_i, _arr(np.int32)] + [_arr(np.float64)] * 3
        self.constrain.restype = None

    def bind_body(self, link, body, labels, ids, focal):
        """Attach camera-space thickness to the cel using registered cross sections.

        The drawing supplies the silhouette. The section aspect and depth range
        determine relief; tangential motion remains in the artwork chart.
        """
        try:
            import cv2
        except ImportError as exc:
            raise ValueError("Body registration requires astrally[motion]") from exc

        sections = {p["name"]: np.array(p["sections"], float) for p in body["parts"]}
        if len(sections) != len(body["parts"]) or set(link.surfaces.values()) - sections.keys():
            raise ValueError("Missing or duplicate anatomical surface")
        for rows in sections.values():
            if (
                rows.ndim != 2
                or rows.shape[1] != 5
                or not len(rows)
                or not np.isfinite(rows).all()
                or rows[:, 3:].min() <= 0
            ):
                raise ValueError("Invalid section radii")
        h, w = labels.shape
        x, y = self.rest.T.astype(int)
        x, y = x.clip(0, w - 1), y.clip(0, h - 1)
        # Sample one continuous surface for adjacent layers on the same anatomy.
        for surface in sorted(set(link.surfaces.values())):
            names = [name for name, s in link.surfaces.items() if s == surface and name in ids]
            if not names:
                continue
            rows = sections[surface]
            mask = np.isin(labels, [ids[n] for n in names]).astype(np.uint8)
            if not mask.any():
                continue
            depth = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
            low, high = np.flatnonzero(mask.any(axis=1))[[0, -1]]
            sample = (y - low) / max(1, high - low)
            r = rows[np.clip(np.rint(sample * (len(rows) - 1)).astype(int), 0, len(rows) - 1)]
            radius = r[:, 3] * link.scale
            ratio = np.clip(depth[y, x] / radius, 0, 1)
            z = r[:, 4] * link.scale * np.sqrt(ratio * (2 - ratio))
            self.relief += z / focal
            for name in names:
                self.sections[name] = rows[:, 3:] * link.scale
        if np.max(self.relief) >= 1:
            raise ValueError("Body exceeds the projection depth")
        # Avoid a depth step along internal material boundaries.
        for _ in range(2):
            i, j = self.edges.T
            total = np.bincount(i, self.relief[j], len(x)) + np.bincount(j, self.relief[i], len(x))
            self.relief = 0.5 * (
                self.relief + total / np.bincount(self.edges.ravel(), minlength=len(x))
            )
        self.bind[:, 2] *= 1 - self.relief

    def backing(self, master, textures, ids):
        """Close holes surrounded by the same solid anatomy in the bind chart.

        Never bridge two separate contours, cuffs or exterior negative space.
        Use pigment from inside that part, not the background or a neighbouring
        highlight. Keep the original UVs and retain separate key textures.
        """
        import cv2

        texture, labels = textures["all"]
        foreground = (texture[:, :, 3] >= 128).astype(np.uint8)
        free = np.pad(foreground, 1)
        cv2.floodFill(free, None, (0, 0), 2)
        interior = (free[1:-1, 1:-1] == 0).astype(np.uint8)
        count, components, stats, _ = cv2.connectedComponentsWithStats(interior)
        repaired = texture.copy()
        owners = labels.copy()
        total = 0
        for limb in master.limbs:
            names = [p for p in limb.parts if p in self.sections]
            if not names:
                continue
            skin = np.isin(labels, [ids[n] for n in names]) & (texture[:, :, 3] >= 128)
            core = cv2.erode(skin.astype(np.uint8), np.ones((7, 7), np.uint8))
            if not core.any():
                continue
            dist, nearest = cv2.distanceTransformWithLabels(
                1 - core, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
            )
            rows, cols = np.nonzero(core)
            for index in range(1, count):
                x, y, w, h, area = stats[index]
                if not skin[max(0, y - 1) : y + h + 1, max(0, x - 1) : x + w + 1].any():
                    continue
                hole = components == index
                rim = (
                    cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
                    & ~hole
                )
                if not skin[rim].all():
                    continue
                pick = nearest[hole] - 1
                source = rows[pick], cols[pick]
                owner = labels[source]
                if len(np.unique(owner)) != 1:
                    continue
                name = next(p for p in names if ids[p] == owner[0])
                if dist[hole].max() > np.median(self.sections[name][:, 0]):
                    continue
                repaired[hole] = texture[source]
                repaired[hole, 3] = 255
                owners[hole] = owner
                total += int(area)
        return {"all": (repaired, owners)}, total

    def attach(self, master, labels, ids, bind):
        self.limbs = []
        pitch = self.pitch
        for limb in master.limbs:
            mask = np.isin(labels, [ids[p] for p in limb.parts if p in ids])
            y, x = np.nonzero(mask)
            if not len(x):
                continue
            # Include the entire triangle fan touching the material, including
            # the shared seam on the neighbouring sleeve.
            cols = (labels.shape[1] + pitch - 1) // pitch
            cells = np.unique(y // pitch * cols + x // pitch)
            corners = (self.rest[self.faces[::2, 0]] / pitch).astype(int)
            active = np.isin(corners[:, 1] * cols + corners[:, 0], cells)
            idx = np.unique(self.faces[np.repeat(active, 2)])
            chain = [master.joints.index(n) for n in limb.chain]
            self.anchors = [(i, near) for i, near in self.anchors if i not in chain[1:]]
            rest = bind[chain, :2]
            diff = np.diff(rest, axis=0)
            length = np.linalg.norm(diff, axis=1)
            if length.min() < 1.0e-6:
                raise ValueError("Zero-length limb")
            axes = diff / length[:, None]
            local = self.rest[idx, None, :] - rest[None, :-1]
            along = (local * axes).sum(axis=2)
            across = (local * axes[:, ::-1] * [-1, 1]).sum(axis=2)
            u = np.clip(along / length, 0, 1)
            extra = along - u * length
            dist = extra**2 + across**2
            # A cuff has a wider influence region than an exposed wrist.
            if len(limb.parts) == len(chain) - 1 and all(p in self.sections for p in limb.parts):
                radii = np.array([np.median(self.sections[p][:, 0]) for p in limb.parts])
                blend = limb.blend_px * radii / np.median(radii)
            else:
                blend = limb.blend_px
            influence = np.exp((dist.min(axis=1, keepdims=True) - dist) / (2 * blend**2))
            influence /= influence.sum(axis=1, keepdims=True)
            self.limbs.append((idx, chain, u, extra, across, influence))

    def deform(self, bind, pose, targets, strokes, t=0, end=None, crop=None):
        weights = np.full(len(self.rest), 1.0e-5)
        rhs = np.zeros_like(self.rest)
        for i, near in self.anchors:
            weights[near] += 6
            rhs[near] += 6 * (pose[i, :2] - bind[i, :2])
        for name, target in targets.items():
            indices, points = self.stroke_samples[name]
            strength = strokes[name].weight / len(points)
            np.add.at(weights, indices, strength)
            np.add.at(rhs, indices, strength * (target - points))
        for idx, chain, u, extra, across, influence in self.limbs:
            now = pose[chain, :2]
            diff = np.diff(now, axis=0)
            length = np.linalg.norm(diff, axis=1)
            if length.min() < 1.0e-6:
                raise ValueError("Collapsed limb")
            axes = diff / length[:, None]
            local = now[None, :-1] + (u * length + extra)[:, :, None] * axes
            local += across[:, :, None] * axes[:, ::-1] * [-1, 1]
            target = (influence[:, :, None] * local).sum(axis=1)
            weights[idx] += 2
            rhs[idx] += 2 * (target - self.rest[idx])
        if self.landmarks:
            triangles, bary, delta, joints = self.landmarks
            # The world trajectory (including guide dynamics) is the baseline.
            # Only the endpoint drawing residual is added to it.
            stage = pose[joints, :2] - bind[joints, :2]
            correction = delta - (end[joints, :2] - bind[joints, :2])
            move = stage + t * correction
            indices = triangles.ravel()
            confidence = 3 * bary.ravel()
            np.add.at(weights, indices, confidence)
            np.add.at(rhs, indices, confidence[:, None] * np.repeat(move, 3, axis=0))
        desired = self.rest + rhs / weights[:, None]
        xy = self.rest.copy()
        self.solve(len(xy), len(self.edges), self.edges, self.rest, desired, weights, xy)
        if crop is not None:
            # A chart cropped by the camera has no backing beyond the image.
            # Prevent a cut edge from migrating into the shot. Keep tangential
            # displacement and ease the normal correction over adjacent rings.
            for axis, extent in enumerate(crop):
                edge = self.rest[:, axis]
                move = xy[:, axis] - edge
                distance = np.where(move > 0, edge, extent - edge)
                ramp = np.clip((distance - self.pitch * 1.5) / (self.pitch * 9), 0, 1)
                xy[:, axis] = edge + move * ramp * (2 - ramp)
        self.constrain(len(self.faces), self.faces, self.rest, weights, xy)
        curves = {
            k: points + xy[index] - self.rest[index]
            for k, (index, points) in self.stroke_samples.items()
        }
        errors = {
            k: float(np.linalg.norm(curves[k] - target, axis=1).mean())
            for k, target in targets.items()
        }
        return (
            np.column_stack([xy, (self.depth @ pose[self.controls, 2]) * (1 - self.relief)]),
            curves,
            errors,
        )
