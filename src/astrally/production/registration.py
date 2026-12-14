"""Estimate a common upright orthographic frame from a locked image board."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .board import TURNAROUND, Board
from .overlay import _still
from .volume import View, _sample, foreground, fuse


@dataclass
class Evidence:
    image: Image.Image
    mask: np.ndarray
    background: list[int] | None
    center: np.ndarray
    extent: np.ndarray
    ellipse: np.ndarray | None
    clipped: bool
    role: str


def _ellipse(mask):
    """Fit a conic to subpixel silhouette crossings, excluding crop edges."""
    points = []
    for axis in (0, 1):
        a, b = (mask[:-1], mask[1:]) if axis == 0 else (mask[:, :-1], mask[:, 1:])
        y, x = np.where((a > 0.5) != (b > 0.5))
        p = np.column_stack((x, y)) + 0.5
        p[:, 1 - axis] += (0.5 - a[y, x]) / (b[y, x] - a[y, x])
        points.append(p[:: max(1, len(p) // 12000)])
    xy = np.concatenate(points)
    if len(xy) < 16:
        return None
    mean = xy.mean(axis=0)
    unit = max(mask.shape)
    x, y = ((xy - mean) / unit).T
    design = np.stack([x * x, 2 * x * y, y * y, 2 * x, 2 * y], axis=1)
    coeff, _, rank, _ = np.linalg.lstsq(design, np.ones(len(x)), rcond=None)
    a, b, c, d, e = coeff
    q = np.array([[a, b], [b, c]])
    if rank != 5 or np.linalg.eigvalsh(q).min() <= 0:
        return None
    inv = np.linalg.inv(q)
    center = -inv @ [d, e]
    cov = (1 + center @ q @ center) * inv * unit**2
    center = mean + center * unit
    if np.max(np.diag(cov)) > (3 * unit) ** 2:
        return None
    # Reject non-elliptic silhouettes, including holes and articulated outlines.
    radii = np.sqrt(np.sum(((xy - center) @ np.linalg.inv(cov)) * (xy - center), axis=1))
    if np.quantile(abs(radii - 1), 0.9) > max(0.022, 0.62 / np.sqrt(np.diag(cov).min())):
        return None
    return center, cov


def _inspect(image, role):
    pixels = np.asarray(image)
    bg = None
    if pixels[:, :, 3].min() == 255:
        border = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
        bg = np.median(border[:, :3], axis=0).round().astype(int).tolist()
    mask = foreground(View(azimuth=0, background=bg), image)
    y, x = np.where(mask > 0.5)
    low = np.array([x.min(), y.min()])
    high = np.array([x.max() + 1, y.max() + 1])
    clipped = bool((low == 0).any() or (high == image.size).any())
    center = (low + high) / 2
    extent = high - low
    fitted = _ellipse(mask)
    cov = None
    if fitted is not None:
        center, cov = fitted
        extent = 2 * np.sqrt(np.diag(cov))
    return Evidence(image, mask, bg, center, extent, cov, clipped, role)


def _orientation(label):
    token = label.lower().replace("-", "_")
    for role, angle in TURNAROUND.items():
        if token == role or (
            role in ("front_left", "front_right", "back_left", "back_right")
            and token.endswith("_" + role)
        ):
            return (angle, 0)
    for pattern, angle in (
        ("back_three_quarter|rear_three_quarter|後斜め", (135, 0)),
        ("three_quarter|斜め", (45, 0)),
        ("bottom|下面", (0, -90)),
        ("top|overhead|上面|俯瞰", (0, 90)),
        ("left|左側面", (-90, 0)),
        ("side|profile|right|側面", (90, 0)),
        ("back|rear|背面", (180, 0)),
        ("front|正面", (0, 0)),
    ):
        if re.search(r"(?:^|_|\s)(?:" + pattern + r")(?:$|_|\s)", token):
            return angle
    return None


def _view(item, angles, scale, center=None, crop=False):
    """Place the observed object center at the origin. Fix the unobservable depth."""
    center = item.center if center is None else center
    v = View(
        azimuth=float(angles[0]),
        elevation=float(angles[1]),
        width=item.image.width / scale,
        crop=crop,
        background=item.background,
    )
    v.target = (((np.array(item.image.size) / 2 - center) / scale) @ v.axes()).tolist()
    return v


def _angles(item, dimensions, hint):
    """Search yaw and elevation against scale-independent projected second moments."""
    prior = hint or (45, 0)
    yaw, tilt = np.meshgrid(np.arange(181.0), np.arange(-90.0, 91.0))
    a, e = np.deg2rad(yaw), np.deg2rad(tilt)
    x, y, z = dimensions**2
    xx = x * np.cos(a) ** 2 + y * np.sin(a) ** 2
    yy = (x * np.sin(a) ** 2 + y * np.cos(a) ** 2) * np.sin(e) ** 2 + z * np.cos(e) ** 2
    xy = (x - y) * np.cos(a) * np.sin(a) * np.sin(e)
    ratio = item.extent[0] / item.extent[1]
    score = (np.log(xx / yy) / 2 - np.log(ratio)) ** 2
    if item.ellipse is not None:
        corr = item.ellipse[0, 1] / np.sqrt(np.prod(np.diag(item.ellipse)))
        score += (xy / np.sqrt(xx * yy) - corr) ** 2
    else:
        score += 0.001 * tilt**2
    score += (1e-7 if hint else 1e-9) * ((yaw - prior[0]) ** 2 + (tilt - prior[1]) ** 2)
    idx = np.unravel_index(score.argmin(), score.shape)
    scale = np.mean(item.extent / np.sqrt([xx[idx], yy[idx]]))
    return (yaw[idx], tilt[idx]), scale


def _support_angles(item, proxy, hint):
    """Register irregular outlines using support distances of a coarse shared hull."""
    theta = np.linspace(0, 2 * np.pi, 32, endpoint=False)
    rays = np.column_stack((np.cos(theta), np.sin(theta)))
    mask = item.mask > 0.5
    # One leftmost and rightmost foreground point per occupied row suffice.
    y = np.flatnonzero(mask.any(axis=1))
    x = np.column_stack([mask[y].argmax(axis=1), mask.shape[1] - 1 - mask[y, ::-1].argmax(axis=1)])
    points = np.column_stack([x.ravel(), np.repeat(y, 2)]) + 0.5
    observed = (points @ rays.T).max(axis=0) + 0.5 * abs(rays).sum(axis=1)
    actual = observed - (observed @ rays / 16) @ rays.T
    # Reduce the hull to extreme points. Interior vertices cannot affect support.
    k = np.arange(512)
    z = 1 - (k + 0.5) / 256
    radial = np.sqrt(1 - z * z)
    sphere = np.stack([radial * np.cos(k * 2.4), radial * np.sin(k * 2.4), z])
    hull = proxy[np.unique((proxy @ sphere).argmax(axis=0))]

    def evaluate(yaw, tilt):
        a, e = np.deg2rad(yaw), np.deg2rad(tilt)
        right = np.stack((np.cos(a), np.sin(a), np.zeros_like(a)), axis=1)
        down = np.stack((np.sin(a) * np.sin(e), -np.cos(a) * np.sin(e), -np.cos(e)), axis=1)
        axes = np.stack([right, down], axis=1)
        projected = rays @ axes
        predicted = np.concatenate(
            [
                (chunk @ hull.T).max(axis=2)
                for chunk in np.array_split(projected, 1 + len(projected) // 64)
            ]
        )
        centered = predicted - (predicted @ rays / 16) @ rays.T
        scales = (centered @ actual) / (centered**2).sum(axis=1)
        loss = ((actual - scales[:, None] * centered) ** 2).mean(axis=1) / actual.mean() ** 2
        if hint:
            loss += 0.000001 * ((yaw - hint[0]) ** 2 + (tilt - hint[1]) ** 2)
        else:
            loss += 0.00000001 * tilt**2
        i = loss.argmin()
        shift = (observed - scales[i] * predicted[i]) @ rays / 16
        return (yaw[i], tilt[i]), scales[i], shift

    yaw, tilt = np.mgrid[-180:181:10, -90:91:10]
    (a, e), _, _ = evaluate(yaw.ravel(), tilt.ravel())
    da, de = np.mgrid[-9:10, -9:10]
    return evaluate(a + da.ravel(), np.clip(e + de.ravel(), -90, 90))


def _features(item, width):
    # Keep alpha and premultiplied color so transparent RGB cannot drive matching.
    size = (width, max(1, round(item.image.height * width / item.image.width)))
    alpha = Image.fromarray(item.mask.astype("float32")).resize(size, Image.Resampling.BILINEAR)
    rgb = np.asarray(item.image.convert("RGB").resize(size, Image.Resampling.BILINEAR)) / 255
    return np.dstack([rgb, np.ones(rgb.shape[:2])]) * np.asarray(alpha)[:, :, None]


def _refine_detail(item, source, anchor, initial):
    """Refine the coarse patch to subpixel scale and translation on the source."""
    size = min(384, source.image.width)
    image = _features(source, size)
    probe = _features(item, 32)
    h, w = probe.shape[:2]
    grid = np.mgrid[:h, :w][::-1].reshape(2, -1).T
    grid = (grid + 0.5 - [w / 2, h / 2]) / w
    center = (np.array(initial.target) - anchor.target) @ anchor.axes().T * size / anchor.width
    length = initial.width * size / anchor.width
    directions = np.mgrid[-1:2, -1:2, -1:2].reshape(3, -1).T
    for step in (4, 2, 1, 0.5, 0.25, 0.125):
        candidates = np.r_[center, length] + directions * step * size / 384
        candidates = candidates[candidates[:, 2] > 0]
        xy = candidates[:, None, :2] + grid * candidates[:, None, 2:]
        xy += np.array(image.shape[1::-1]) / 2
        projected = np.stack(
            [_sample(channel, xy.reshape(-1, 2)) for channel in image.transpose(2, 0, 1)], axis=1
        )
        loss = ((projected.reshape(-1, h, w, 4) - probe) ** 2).mean(axis=(1, 2, 3))
        center = candidates[loss.argmin(), :2]
        length = candidates[loss.argmin(), 2]
    target = np.array(anchor.target) + center @ anchor.axes() * anchor.width / size
    return initial.model_copy(
        update={"width": length * anchor.width / size, "target": target.tolist()}
    )


def _locate(item, full, items):
    """Find a detail's image-plane center and scale by multiscale patch matching."""
    target = _features(item, 16)
    h, w = target.shape[:2]
    ys = np.linspace(0, h - 1, min(h, 10)).astype(int)
    xs = np.linspace(0, w - 1, 10).astype(int)
    probe = target[ys[:, None], xs]
    best = None
    for key, view in full.items():
        image = _features(items[key], 96)
        height, width = image.shape[:2]
        for length in np.geomspace(6, 96, 26):
            tall = length * h / w
            if tall > height:
                continue
            yy, xx = np.mgrid[0 : height - tall + 1 : 2, 0 : width - length + 1 : 2].reshape(2, -1)
            rows = (yy[:, None] + (ys + 0.5) * tall / h).astype(int).clip(max=height - 1)
            cols = (xx[:, None] + (xs + 0.5) * length / w).astype(int).clip(max=width - 1)
            patches = image[rows[:, :, None], cols[:, None, :]]
            loss = np.mean((patches - probe) ** 2, axis=(1, 2, 3))
            i = loss.argmin()
            if best is None or loss[i] < best[0]:
                offset = np.array([xx[i] + length / 2 - width / 2, yy[i] + tall / 2 - height / 2])
                target3d = np.array(view.target) + offset @ view.axes() * view.width / width
                best = (
                    float(loss[i]),
                    key,
                    View(
                        azimuth=view.azimuth,
                        elevation=view.elevation,
                        width=view.width * length / width,
                        target=target3d.tolist(),
                        crop=True,
                        background=item.background,
                    ),
                )
    if best is None:
        raise ValueError("No common field of view for detail registration")
    loss, key, initial = best
    result = _refine_detail(item, items[key], full[key], initial)
    return result, f"detail match to {key} (coarse loss {loss:.6g})"


def _subject(items):
    hints = {key: _orientation(item.role) for key, item in items.items()}
    details = {"eye_shape", "hair_texture", "mouth_shape", "nose_shape"}
    complete = [key for key, item in items.items() if not item.clipped and item.role not in details]
    if len(complete) < 2:
        raise ValueError("Need at least two uncropped views for automatic registration")
    fallback = next((k for k in complete if hints[k] is None), complete[0])
    front = next((k for k in complete if hints[k] == (0, 0)), fallback)
    side = next((k for k in complete if hints[k] in ((90, 0), (-90, 0))), None)
    top = next((k for k in complete if hints[k] in ((0, 90), (0, -90))), None)
    if front in (side, top):
        raise ValueError("No frontal reference among the available full views")
    if len(complete) >= 3 and side is None and top is None:
        # Per-image zoom cancels from the width/height ratios of an orthogonal triad.
        ratios = {k: items[k].extent[0] / items[k].extent[1] for k in complete}
        options = [
            (abs(np.log(ratios[front] / ratios[s] / ratios[t])), s, t)
            for s in complete
            for t in complete
            if len({front, s, t}) == 3 and not hints[s] and not hints[t]
        ]
        if options:
            error, s, t = min(options, key=lambda row: row[0])
            if error < 0.035:
                side, top = s, t
                hints[top] = (0, 90)
    if side is None and top is None:
        candidates = [k for k in complete if k != front and hints[k] not in ((0, 0), (180, 0))]
        if not candidates:
            raise ValueError("Need a view that observes depth")
        side = max(
            candidates,
            key=lambda k: abs(
                np.log(
                    np.prod(items[k].extent ** [1.0, -1.0])
                    / np.prod(items[front].extent ** [1.0, -1.0])
                )
            ),
        )
    x, z = items[front].extent
    if side:
        y = z * items[side].extent[0] / items[side].extent[1]
    else:
        y = x * items[top].extent[1] / items[top].extent[0]
    dims = 0.80 * np.array([x, y, z]) / max(x, y, z)
    views, methods = {}, {}
    pending = []
    for key in complete:
        item = items[key]
        hint = hints[key]
        if key == front:
            hint = (0, 0)
        elif key == side and hint != (-90, 0):
            hint = (90, 0)
        if item.role in TURNAROUND and abs(TURNAROUND[item.role]) in (45, 135):
            # Full, upright turnarounds preserve vertical extent under yaw.
            scale = item.extent[1] / dims[2]
            methods[key] = "registered diagonal by full height"
        elif hint in ((0, 0), (180, 0), (90, 0), (-90, 0), (0, 90), (0, -90)):
            axes = View(azimuth=hint[0], elevation=hint[1]).axes()
            scale = np.median(item.extent / (abs(axes) @ dims))
            methods[key] = "orthogonal extent registration"
        elif item.ellipse is None or items[front].ellipse is None:
            pending.append(key)
            continue
        else:
            hint, scale = _angles(item, dims, hint)
            methods[key] = "projected shape search"
        views[key] = _view(item, hint, scale)
    if pending:
        anchors = {k: v for k, v in views.items() if k in (front, side, top)}
        coarse = fuse(anchors, {k: items[k].mask for k in anchors}, [0.0, 0.0, 0.0], 1.0, 40, {})
        for key in pending:
            angles, scale, center = _support_angles(
                items[key], np.asarray(coarse["vertices"]), hints[key]
            )
            views[key] = _view(items[key], angles, scale, center)
            methods[key] = "shared silhouette hull search"
    full = views.copy()
    for key, item in items.items():
        if key in views:
            continue
        if item.clipped and item.ellipse is not None and items[front].ellipse is not None:
            angle, scale = _angles(item, dims, hints[key])
            views[key] = _view(item, angle, scale, crop=True)
            methods[key] = "partial conic search"
        else:
            views[key], methods[key] = _locate(item, full, items)
    return views, methods


def estimate(board, root: Path):
    if not isinstance(board, Board):
        raise ValueError("Automatic registration requires a version 2 or 3 board")
    panels = {p.id: p for p in board.panels}
    groups = {
        actor: {panel: role for role, panel in sheets.model_dump().items()}
        for actor, sheets in board.cast.items()
    }
    if groups:
        used = {k for slots in groups.values() for k in slots}
        for panel in board.panels:
            if panel.id in used or panel.role not in ("character", "detail", "costume"):
                continue
            matches = [name for name in groups if panel.id.startswith((name + "-", name + "_"))]
            if len(matches) == 1:
                groups[matches[0]][panel.id] = panel.id
            elif len(groups) == 1 and (panel.role == "character" or _orientation(panel.id)):
                next(iter(groups.values()))[panel.id] = panel.id
            elif panel.role == "character" or _orientation(panel.id):
                raise ValueError(f"Cannot associate {panel.id} with a unique subject")
    else:
        groups = {
            "object": {p.id: p.id for p in board.panels if p.role in ("detail", "environment")}
        }
    subjects, methods, widths = {}, {}, {}
    for name, keys in groups.items():
        items = {
            key: _inspect(_still(panels[key].image.resolve(root)), role)
            for key, role in keys.items()
        }
        widths.update({k: item.image.width for k, item in items.items()})
        views, methods[name] = _subject(items)
        subjects[name] = dict(views={k: v.model_dump() for k, v in views.items()})
    return dict(version="astrally.reconstruct/1", subjects=subjects), methods, widths


def automatic(state, root, out):
    """Keep the inferred cameras immutable across geometric optimization and resume."""
    from tempfile import TemporaryDirectory

    from astrally.movie.project import read_json, sha256

    from .board import write_once

    folder = out / "registration"
    recipe = folder / "cameras.json"
    report = folder / "evidence.json"
    if not folder.exists():
        setup, methods, widths = estimate(state.board, root)
        poses = {}
        for name, subject in setup["subjects"].items():
            poses[name] = {}
            for key, data in subject["views"].items():
                v = View.model_validate(data)
                direction = np.cross(*v.axes())
                poses[name][key] = dict(
                    method=methods[name][key],
                    position=(np.array(v.target) - 2 * direction).tolist(),
                    target=v.target,
                    width=v.width,
                    pixels_per_unit=widths[key] / v.width,
                    azimuth=v.azimuth,
                    elevation=v.elevation,
                )
        with TemporaryDirectory(dir=out) as tmp:
            stage = Path(tmp) / "registration"
            stage.mkdir()
            write_once(stage / "cameras.json", setup)
            write_once(
                stage / "evidence.json",
                dict(
                    version="astrally.registration/1",
                    board_sha256=state.digest,
                    cameras_sha256=sha256(stage / "cameras.json"),
                    poses=poses,
                    convention=(
                        "Upright orthographic. Longest estimated extent 0.8. "
                        "Camera distance 2 is arbitrary."
                    ),
                ),
            )
            stage.rename(folder)
    if folder.is_symlink() or recipe.is_symlink() or report.is_symlink():
        raise ValueError("Linked camera registration")
    data = read_json(report)
    if data["board_sha256"] != state.digest or data["cameras_sha256"] != sha256(recipe):
        raise ValueError("Board or inferred cameras changed. Use a fresh output directory.")
    return recipe, report
