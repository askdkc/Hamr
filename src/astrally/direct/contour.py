"""Editable cuff, joint and torso paths in the registered cel camera."""

import numpy as np


def bezier(points):
    u = np.linspace(0, 1, 129)[:, None]
    v = 1 - u
    return np.hstack([v**3, 3 * v * v * u, 3 * v * u * u, u**3]) @ points


def ease(x):
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def validate(spec, drawing):
    if (
        spec["joint"] not in drawing.master.joints
        or len(spec["parts"]) != 2
        or any(name not in drawing.ids for name in spec["parts"])
    ):
        raise ValueError("Unknown contour binding")
    for kind, count in (("keys", 7), ("waist", 4)):
        for tick in drawing.ticks:
            points = np.array(spec[kind].get(str(tick)), float)
            if (
                points.shape != (count, 2)
                or not np.isfinite(points).all()
                or abs(points).max() > 4096
            ):
                raise ValueError("Expected finite registered control points at every drawing")
            if kind == "keys" and np.any(abs(points[[0, 6]] - points[3]) < 1e-6):
                raise ValueError("Degenerate elbow control span")
    for name in ("interior", "ink"):
        values = np.asarray(spec[name], float)
        if values.shape != (3,) or not ((values >= 0) & (values <= 255)).all():
            raise ValueError("Expected RGB pigment")
    for accent in spec.get("accents", []):
        knots = np.asarray(accent["knots"], float)
        pigment = np.asarray(accent["rgb"], float)
        if (
            knots.ndim != 2
            or knots.shape[1] != 10
            or len(knots) < 2
            or not np.isfinite(knots).all()
            or not (np.diff(knots[:, 0]) > 0).all()
            or abs(knots[:, 2:]).max() > 4096
            or not ((knots[:, 1] >= 0) & (knots[:, 1] <= 1)).all()
            or pigment.shape != (3,)
            or not ((pigment >= 0) & (pigment <= 255)).all()
            or not 0 < accent["width"] <= 10
            or any(name not in drawing.ids for name in accent["parts"])
        ):
            raise ValueError("Invalid ink accent")
    cuff = np.array(spec["cuff"], float)
    if (
        cuff.ndim != 2
        or cuff.shape[1] != 3
        or len(cuff) < 2
        or np.abs(cuff[:, 1:]).max() > 4096
        or not np.isfinite(cuff).all()
        or not (np.diff(cuff[:, 0]) > 0).all()
    ):
        raise ValueError("Expected ordered cuff controls")


def outline(spec, a, b, t, joints, xyz, ids, image, labels):
    import cv2

    if not a < t < b:
        raise ValueError("Only interior samples may be corrected")
    u = (t - a) / (b - a)

    def mix(kind):
        return (1 - u) * np.array(spec[kind][str(a)], float) + u * np.array(
            spec[kind][str(b)], float
        )

    pose = mix("keys")
    delta = xyz - ((1 - u) * joints[0] + u * joints[1])
    times, cx, cy = np.asarray(spec["cuff"]).T
    pose[0] = [np.interp(t, times, cx), np.interp(t, times, cy)]
    pose[3] += 0.62 * delta
    # Fit both halves in their local endpoint frames. Preserve the
    # horizontal tangent through the tip and the sleeve attachment.
    for anchor, handles in ((0, [1, 2]), (6, [5, 4])):

        def ratios(tick, anchor=anchor, handles=handles):
            k = np.asarray(spec["keys"][str(tick)], float)
            return (k[handles] - k[anchor]) / (k[3] - k[anchor])

        ratio = (1 - u) * ratios(a) + u * ratios(b)
        pose[handles] = pose[anchor] + ratio * (pose[3] - pose[anchor])
    if not np.isfinite(pose).all() or np.abs(pose).max() > 4096:
        raise ValueError("Invalid projected contour")
    curve = np.vstack([bezier(pose[:4]), bezier(pose[3:])[1:]])
    body = bezier(mix("waist"))
    if (np.diff(body[:, 1]) <= 0).any():
        raise ValueError("Folded waist")
    x0, y0 = np.maximum(np.floor(curve.min(axis=0)).astype(int) - [80, 12], 0)
    x1, y1 = np.minimum(np.ceil(curve.max(axis=0)).astype(int) + [5, 54], image.shape[1::-1])
    if x1 <= x0 or y1 <= y0:
        raise ValueError("Arm outside the canvas")
    width, height = x1 - x0, y1 - y0
    # Fill the arm from the actual cuff. A separate holdout protects the
    # projecting sleeve. Both ends of the return path lie inside the limb.
    scale = 3

    def local(points):
        return np.rint((points - [x0, y0]) * scale).astype(np.int32)

    path = local(curve)
    mask = np.zeros((height * scale, width * scale), np.uint8)
    closed = np.vstack([path, [path[-1, 0], -1], [path[0, 0], -1]]).astype(np.int32)
    cv2.fillPoly(mask, [closed], 255)
    line = np.zeros_like(mask)
    cv2.polylines(line, [path], False, 255, 6, cv2.LINE_AA)

    def down(p):
        return cv2.resize(p, (width, height), interpolation=cv2.INTER_AREA).astype(np.float32) / 255

    arm = down(cv2.GaussianBlur(mask, (7, 7), 1.7))
    stroke = down(cv2.GaussianBlur(line, (9, 9), 2.5))
    xx = np.arange(x0, x1, dtype=np.float32)[None, :] + 0.5
    yy = np.arange(y0, y1, dtype=np.float32)[:, None] + 0.5
    waist = np.interp(yy, body[:, 1], body[:, 0])
    distance = cv2.distanceTransform((arm > 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    gap = ease((xx - waist + 1) / 3)
    sleeve = ease((yy - pose[0, 1] - np.clip((pose[0, 0] - xx) * 1.18, 0, 29)) / 12)
    # Fade only the open ends of the correction. Keep a single silhouette.
    band = ease((pose[-1, 0] - xx) / 34) * sleeve * ease((xx - x0) / 24)
    band *= ease(min(u, 1 - u) * 12)
    tile = image[y0:y1, x0:x1]
    owners = labels[y0:y1, x0:x1]
    original = tile[:, :, 3] / 255.0
    # Only extrapolate across short gaps at the outside of the hinge.
    # The negative space on the inside is an independent silhouette.
    exterior = ease((50 - distance) / 15)
    alpha = original + band * gap * exterior * (arm - original)
    # Shade from the same arm, returning to the painted interior before the
    # inner elbow crease. Protect the cuff, the torso and the wrist.
    skin = tile[:, :, :3].astype(np.float32)
    fill = np.asarray(spec["interior"])
    ink = np.asarray(spec["ink"])
    patch = fill + (ink - fill) * stroke[:, :, None]
    strength = (
        band
        * ease((xx - pose[0, 0] + 4) / 15)
        * np.maximum(1 - original, ease((44 - distance) / 19))
    )
    strength *= np.maximum(arm, stroke) * exterior
    tile[:, :, :3] = np.rint(skin + (patch - skin) * strength[:, :, None]).astype(np.uint8)
    tile[:, :, 3] = np.rint(255 * alpha).astype(np.uint8)
    upper, lower = spec["parts"]
    new = ((owners == 0) & (tile[:, :, 3] > 0)) | ((strength > 0.5) & (arm > 0.5))
    owners[new] = np.broadcast_to(np.where(xx < pose[3, 0], ids[upper], ids[lower]), owners.shape)[
        new
    ]
    clear = tile[:, :, 3] == 0
    tile[clear] = 0
    owners[clear] = 0
    accents(spec, t, labels, ids, image)
    return pose.tolist()


def accents(spec, tick, owners, ids, image):
    """Draw tapered, owner-clipped paths for interior creases and reflected light."""
    import cv2

    for stroke in spec.get("accents", []):
        keys = np.asarray(stroke["knots"], float)
        if not keys[0, 0] < tick < keys[-1, 0]:
            continue
        sample = np.array([np.interp(tick, keys[:, 0], c) for c in keys[:, 1:].T])
        points = bezier(sample[1:].reshape(4, 2))
        x0, y0 = np.maximum(0, np.floor(points.min(axis=0)).astype(int) - 6)
        x1, y1 = np.minimum(image.shape[1::-1], np.ceil(points.max(axis=0)).astype(int) + 7)
        if x0 >= x1 or y0 >= y1:
            continue
        # Rasterize a ribbon with smoothly tapered ends.
        normal = np.gradient(points, axis=0)[:, ::-1] * [1, -1]
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-6)
        radius = stroke["width"] * 0.5 * np.sin(np.linspace(0, np.pi, len(points))) ** 0.55
        delta = normal * radius[:, None]
        poly = np.vstack([points + delta, (points - delta)[::-1]])
        mask = np.zeros(((y1 - y0) * 3, (x1 - x0) * 3), np.uint8)
        cv2.fillPoly(mask, [np.rint((poly - [x0, y0]) * 3).astype(np.int32)], 255)
        alpha = cv2.resize(
            cv2.GaussianBlur(mask, (9, 9), 1.9), (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA
        )
        tile = image[y0:y1, x0:x1]
        clip = np.isin(owners[y0:y1, x0:x1], [ids[name] for name in stroke["parts"]])
        blend = alpha.astype(float) * sample[0] * clip * (tile[:, :, 3] > 191) / 255
        rgb = tile[:, :, :3]
        rgb[:] = np.rint(rgb + (np.asarray(stroke["rgb"], float) - rgb) * blend[:, :, None]).astype(
            np.uint8
        )
