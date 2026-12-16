"""Compare fixed screen layouts before inspecting scale-normalized silhouettes."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageStat
from pydantic import Field, FiniteFloat

from astrally.movie.project import Name, Record, Text, sha256

from .backends import Data
from .pan_quality import Region
from .rife import _png

Role = Literal["artwork", "previous", "current"]


class Part(Record):
    roi: Region
    masks: dict[Role, Text] = Field(default_factory=dict)
    threshold: int = Field(default=127, ge=0, lt=255)
    width_range: list[FiniteFloat] | None = Field(default=None, min_length=2, max_length=2)
    layer: Text | None = None


class Artwork(Record):
    frame: int
    artwork: Text
    previous: Text | None = None
    current: Text | None = None
    parts: dict[Name, Part] = Field(default_factory=dict)


def _source(root, spec, role, take):
    name = getattr(spec, role)
    if take is not None:
        if name:
            raise ValueError(f"Cannot override {role} take frame")
        folder, report = take
        row = report["frames"][spec.frame - report["start"]]
        path = folder / "frames" / f"frame-{spec.frame:06d}.png"
        digest = row["sha256"]
    elif name:
        path = root / name
        digest = sha256(path)
    else:
        raise ValueError(f"Supply a {role} image or matching take")
    image = _png(path).convert("RGBA")
    if sha256(path) != digest:
        raise ValueError(f"Changed comparison frame: {path}")
    info = dict(file=str(path.resolve()), sha256=digest, size=list(image.size))
    if take:
        info.update(frame=spec.frame, sources=row.get("sources"), layers=row.get("layers"))
    return image, info


def _mask(root, image, part, role):
    path = part.masks.get(role)
    if path:
        source = root / path
        digest = sha256(source)
        with Image.open(source, formats=["PNG"]) as mask:
            if mask.mode != "L" or mask.size != image.size or mask.n_frames != 1:
                raise ValueError(f"Expected a matching grayscale mask: {source}")
            alpha = mask.copy()
        if sha256(source) != digest:
            raise ValueError(f"Changed mask: {source}")
        info = dict(file=str(source.resolve()), sha256=digest)
    else:
        alpha = image.getchannel("A")
        if alpha.getextrema()[0] > part.threshold:
            return None, None
        info = dict(channel="alpha")
    return alpha.point(lambda v: 255 if v > part.threshold else 0), info


def _bounds(mask, box, size):
    if mask is None:
        return None, False
    w, h = size
    sx, sy = mask.width / w, mask.height / h
    crop = tuple(round(v * s) for v, s in zip(box, (sx, sy, sx, sy), strict=True))
    bounds = mask.crop(crop).getbbox()
    if not bounds:
        return None, False
    x, y, right, bottom = bounds
    touches_edge = x == 0 or right == crop[2] - crop[0]
    return [
        (crop[0] + x) / sx,
        (crop[1] + y) / sy,
        (right - x) / sx,
        (bottom - y) / sy,
    ], touches_edge


def _sheet(out, name, frame, panels, zoom=1):
    w, h = next(iter(panels.values())).size
    w, h = w * zoom, h * zoom
    canvas = Image.new("RGB", ((w + 8) * len(panels) + 8, h + 38), "#111925")
    draw = ImageDraw.Draw(canvas)
    for i, (label, image) in enumerate(panels.items()):
        x = 8 + i * (w + 8)
        draw.text((x, 8), f"{label.upper()}   F{frame}", fill="#f4dba7")
        canvas.paste(image.resize((w, h), Image.Resampling.NEAREST), (x, 30))
    canvas.save(out / name)
    return name


def _overlay(a, b):
    # White is shared area. Red is artwork alone, cyan is the render alone.
    return Image.merge("RGB", (a, b, b))


def _center(mask):
    tile = mask.crop(mask.getbbox())
    size = max(tile.size)
    scaled = tile.resize(
        (max(1, round(tile.width * 256 / size)), max(1, round(tile.height * 256 / size))),
        Image.Resampling.NEAREST,
    )
    result = Image.new("L", (256, 256))
    result.paste(scaled, ((256 - scaled.width) // 2, (256 - scaled.height) // 2))
    return result


def _part(root, out, frame, name, part, images, panels, differences):
    x, y, w, h = part.roi
    size = images["artwork"].size
    if min(x, y) < 0 or min(w, h) <= 0 or x + w > size[0] or y + h > size[1]:
        raise ValueError(f"Part outside artwork: {name}")
    box = (x, y, x + w, y + h)
    crops = {key: image.crop(box) for key, image in panels.items()}
    zoom = max(1, min(8, 640 // w, 480 // h))
    prefix = f"frame-{frame:06d}-{name}"
    result = dict(
        **part.model_dump(exclude={"masks"}),
        crop=_sheet(out, f"{prefix}-crop.png", frame, crops, zoom),
        zoom=zoom,
        mask_sources={},
        bounds={},
        width_at_edge=[],
        comparisons={},
    )
    masks = {}
    for role, image in images.items():
        mask, info = _mask(root, image, part, role)
        result["mask_sources"][role] = info
        bounds, touches_edge = _bounds(mask, box, size)
        result["bounds"][role] = bounds
        if touches_edge:
            result["width_at_edge"].append(role)
        if bounds:
            masks[role] = mask.resize(size, Image.Resampling.NEAREST).crop(box)
    for role, difference in differences.items():
        a, b = result["bounds"]["artwork"], result["bounds"][role]
        metrics = result["comparisons"][role] = dict(
            rgb_mae=sum(ImageStat.Stat(difference.crop(box)).mean[:3]) / 3,
            width_ratio=b[2] / a[2] if a and b else None,
            height_ratio=b[3] / a[3] if a and b else None,
            center_delta_px=[b[i] - a[i] + (b[i + 2] - a[i + 2]) / 2 for i in range(2)]
            if a and b
            else None,
        )
        if part.width_range:
            low, high = part.width_range
            if not 0 < low <= high:
                raise ValueError("Invalid width range")
            if not b or role in result["width_at_edge"]:
                metrics["width_status"] = "unknown"
            else:
                metrics["width_status"] = "pass" if low <= b[2] <= high else "fail"
        if a and b:
            ref, target = masks["artwork"], masks[role]
            if ref.getbbox() and target.getbbox():
                union = ImageStat.Stat(ImageChops.lighter(ref, target)).sum[0]
                metrics["silhouette_iou"] = (
                    ImageStat.Stat(ImageChops.darker(ref, target)).sum[0] / union
                )
                for view, overlay in (
                    ("fixed", _overlay(ref, target)),
                    ("aligned", _overlay(_center(ref), _center(target))),
                ):
                    metrics[view] = f"{prefix}-{role}-{view}.png"
                    overlay.save(out / metrics[view])
    return result


def _focus(delta):
    # The tile with the highest average premultiplied RGBA difference.
    w, h = delta.size
    scores = np.asarray(delta).sum(axis=2, dtype=np.uint16)
    rows = np.linspace(0, h, min(8, h) + 1, dtype=int)
    cols = np.linspace(0, w, min(8, w) + 1, dtype=int)
    best, focus = 0.0, None
    for y, bottom in zip(rows[:-1], rows[1:], strict=True):
        for x, right in zip(cols[:-1], cols[1:], strict=True):
            mean = scores[y:bottom, x:right].mean()
            if mean > best:
                best = mean
                focus = Part(roi=[int(x), int(y), int(right - x), int(bottom - y)])
    return focus


def compare(root: Path, out: Path, spec: Artwork, fps: int, current, previous) -> Data:
    images, inputs = {}, {}
    for role, take in (("artwork", None), ("previous", previous), ("current", current)):
        images[role], inputs[role] = _source(root, spec, role, take)
    w, h = size = images["artwork"].size
    for image in images.values():
        if abs(image.width * h - image.height * w) > max(image.width, w):
            raise ValueError("Comparison frames must share the artwork aspect ratio")
    normalized = {
        role: image.resize(size, Image.Resampling.LANCZOS) for role, image in images.items()
    }
    background = Image.new("RGBA", size, "#242b35")
    panels = {
        role: Image.alpha_composite(background, image).convert("RGB")
        for role, image in normalized.items()
    }
    frame = spec.frame
    layout = _sheet(out, f"frame-{frame:06d}.png", frame, panels)
    ref = images["artwork"].convert("RGBa")
    differences = {
        role: ImageChops.difference(ref, normalized[role].convert("RGBa"))
        for role in ("previous", "current")
    }
    parts = dict(spec.parts)
    focus = _focus(differences["current"])
    if focus:
        parts["_focus"] = focus
    return dict(
        frame=frame,
        seconds=frame / fps,
        inputs=inputs,
        layout=layout,
        rgb_mae={k: sum(ImageStat.Stat(d).mean[:3]) / 3 for k, d in differences.items()},
        parts={
            name: _part(root, out, frame, name, part, images, panels, differences)
            for name, part in parts.items()
        },
    )


def playback(out: Path, frames: list[Data], fps: int) -> Data:
    from astrally.movie.media import inspect_clip

    sizes = {tuple(f["inputs"]["artwork"]["size"]) for f in frames}
    if len(sizes) != 1:
        raise ValueError("Playback requires a fixed artwork resolution")
    movie = out / "comparison.mov"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-framerate",
            str(fps),
            "-start_number",
            str(frames[0]["frame"]),
            "-i",
            "frame-%06d.png",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv444p",
            "-crf",
            "16",
            movie.name,
        ],
        cwd=out,
        check=True,
        timeout=600,
    )
    with Image.open(out / frames[0]["layout"]) as first:
        decoded = inspect_clip(
            movie, frames=len(frames), fps=fps, width=first.width, height=first.height
        )
    return dict(file=movie.name, sha256=sha256(movie), **decoded)
