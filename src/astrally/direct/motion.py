"""Render approved joint-local artwork to a separate character-only review take."""

from __future__ import annotations

import argparse
import math
import os
import shutil
from bisect import bisect_right
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from astrally.movie.project import read_json, sha256

from .backends import Data, save
from .cel_mesh import paint_skin, paint_strip
from .hair import Dynamics
from .pose import Cel, Clump, Rig, Segment, breakdowns, poses, unit, validate
from .rife import _png
from .smooth import read_edit


def _paint(canvas: Image.Image, image: Image.Image, cel: Cel, bone: Segment) -> None:
    """Inverse-map from pixel centres, always from the original, never the previous frame."""
    rot = unit(bone.angle)
    origin = bone.base - complex(*cel.pivot) * rot
    if (
        abs(rot - 1) < 1e-12
        and abs(origin - complex(round(origin.real), round(origin.imag))) < 1e-8
    ):
        canvas.alpha_composite(image, (round(origin.real), round(origin.imag)))
        return
    corners = [origin + rot * complex(x, y) for x in (0, image.width) for y in (0, image.height)]
    x = max(0, math.floor(min(p.real for p in corners)) - 2)
    y = max(0, math.floor(min(p.imag for p in corners)) - 2)
    right = min(canvas.width, math.ceil(max(p.real for p in corners)) + 2)
    bottom = min(canvas.height, math.ceil(max(p.imag for p in corners)) + 2)
    if x >= right or y >= bottom:
        return
    # Extend transparent support beyond the source bounds for the bicubic kernel.
    start = (complex(x, y) - origin) * rot.conjugate() + complex(2, 2)
    tile = ImageOps.expand(image.convert("RGBa"), border=2).transform(
        (right - x, bottom - y),
        Image.Transform.AFFINE,
        (rot.real, rot.imag, start.real, -rot.imag, rot.real, start.imag),
        Image.Resampling.BICUBIC,
    )
    canvas.alpha_composite(tile.convert("RGBA"), (x, y))


def _xy(point: complex) -> list[float]:
    return [point.real, point.imag]


def _write(canvas: Image.Image, target: Path) -> str:
    canvas.save(target, compress_level=1)
    return sha256(target)


def _render(
    root: Path, rig: Rig, folder: Path, pool: ThreadPoolExecutor
) -> tuple[list[Data], Data]:
    @lru_cache(maxsize=12)
    def artwork(path: Path, digest: str) -> Image.Image:
        if path.is_symlink() or sha256(path) != digest:
            raise ValueError(f"Changed or linked artwork: {path}")
        image = _png(path)
        if (
            image.mode != "RGBA"
            or not image.getbbox()
            or image.getchannel("A").getextrema()[0] != 0
        ):
            raise ValueError(f"Expected visible artwork on transparent RGBA: {path}")
        return image

    rows: list[Data] = []
    positions: list[list[complex]] = []
    anchors = {0, rig.end - rig.start - 1}
    peak_step = peak_length_error = peak_contact_error = 0.0
    peak_frame = rig.start
    same: list[int] = []
    dynamics = Dynamics(rig) if rig.hair else None
    if dynamics:
        for name, guide in dynamics.guides.items():
            lock = guide.lock
            original = artwork(root / lock.path, lock.sha256)
            bound = Image.new("RGBA", original.size)
            paint_strip(bound, original, [edge + edge for edge in guide.source], lock.path)
            if bound.getchannel("A").tobytes() != original.getchannel("A").tobytes():
                raise ValueError(
                    f"{name}: guide does not cover the full artwork, check half_widths"
                )
    sequence = dynamics.frames() if dynamics else ((f, p, e, {}) for f, p, e in poses(rig))
    # Bound outstanding full-size images. Collect digests strictly in edit order.
    pending: deque[tuple[Data, Future[str]]] = deque()
    limit = max(1, min(4, (128 << 20) // (4 * rig.size[0] * rig.size[1])))

    def collect() -> None:
        row, task = pending.popleft()
        row["sha256"] = task.result()
        if rows and row["sha256"] == rows[-1]["sha256"]:
            same.append(row["frame"])
        rows.append(row)

    for frame, pose, errors, hair in sequence:
        canvas = Image.new("RGBA", (rig.size[0], rig.size[1]))
        layers: list[tuple[str, Cel | Clump]] = []
        joints: Data = {}
        points: list[complex] = []
        for bone in rig.bones:
            segment = pose[bone.name]
            points.extend((segment.base, segment.tip))
            length_error = abs(abs(segment.tip - segment.base) - bone.length)
            peak_length_error = max(peak_length_error, length_error)
            joints[bone.name] = dict(
                base=_xy(segment.base), tip=_xy(segment.tip), degrees=math.degrees(segment.angle)
            )
            if bone.cels:
                index = bisect_right(bone.cels, frame, key=lambda cel: cel.frame) - 1
                key = bone.cels[index]
                layers.append((bone.name, key))
                if frame == key.frame and frame > rig.start:
                    anchors.update((frame - rig.start - 1, frame - rig.start))
        if dynamics:
            for name, guide in dynamics.guides.items():
                points.extend(guide.pos)
                layers.append((name, guide.lock))
        layers.sort(key=lambda layer: layer[1].z)
        for name, cel in layers:
            image = artwork(root / cel.path, cel.sha256)
            if isinstance(cel, Clump):
                assert dynamics
                guide = dynamics.guides[name]
                paint_strip(canvas, image, guide.columns, cel.path)
            elif cel.skin:
                try:
                    paint_skin(canvas, image, cel, pose[name], pose[cel.skin.child])
                except ValueError as exc:
                    raise ValueError(f"{name} at frame {frame}: {exc}") from exc
            else:
                _paint(canvas, image, cel, pose[name])
        bounds = canvas.getbbox()
        if not bounds or canvas.getchannel("A").getextrema()[0] == 255:
            raise ValueError(f"Missing or fully opaque character at frame {frame}")
        target = folder / f"frame-{frame:06d}.png"
        if positions:
            step = max(abs(a - b) for a, b in zip(points, positions[-1], strict=True))
            if step > peak_step:
                peak_step, peak_frame = step, frame
        positions.append(points)
        peak_contact_error = max(peak_contact_error, max(errors.values(), default=0.0))
        row = dict(
            frame=frame,
            kind="rig",
            joints=joints,
            contact_error_px=errors,
            bounds=bounds,
            layers=[
                dict(bone=name, cel=cel.frame) if isinstance(cel, Cel) else dict(clump=name)
                for name, cel in layers
            ],
        )
        if dynamics:
            row["hair"] = hair
        pending.append((row, pool.submit(_write, canvas, target)))
        if len(pending) >= limit:
            collect()
    while pending:
        collect()
    selected = breakdowns(positions, anchors, rig.breakdown_px)
    return rows, dict(
        max_contact_error_px=peak_contact_error if any(b.ik for b in rig.bones) else None,
        max_length_error_px=peak_length_error,
        max_step_px=peak_step,
        max_step_frame=peak_frame,
        repeated_frames=same,
        updates_per_second=rig.fps * (len(rows) - len(same)) / len(rows),
        breakdown_px=rig.breakdown_px,
        review_frames=[rig.start + i for i in selected],
        **({"hair": dynamics.quality()} if dynamics else {}),
    )


def command(args: argparse.Namespace) -> Data:
    if args.out.exists() or args.out.is_symlink():
        raise FileExistsError("Use a new take directory")
    digest = sha256(args.recipe)
    rig = Rig.model_validate(read_json(args.recipe))
    validate(rig)
    clock = args.edit, args.project, rig.start, rig.end
    edit = read_edit(*clock, include_cast=True) if args.edit else {}
    if edit and (
        edit["fps"] != rig.fps
        or edit["cuts"]
        or any(
            not isinstance(cast, list) or rig.character not in cast
            for cast in edit.get("castByShot", {}).values()
        )
    ):
        raise ValueError("Expected one shot with matching character and fps")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp)
        frames = work / "frames"
        shutil.copyfile(args.recipe, work / "motion.json")
        if args.guides_only:
            if not rig.hair:
                raise ValueError("--guides-only requires hair guides")
            dynamics = Dynamics(rig)
            rows = [dict(frame=f, hair=h) for f, _, _, h in dynamics.frames()]
            qc = dict(hair=dynamics.quality())
        else:
            frames.mkdir()
            with ThreadPoolExecutor(max_workers=3) as pool:
                rows, qc = _render(args.recipe.parent, rig, frames, pool)
        if digest != sha256(args.recipe) or digest != sha256(work / "motion.json"):
            raise ValueError("Motion guide changed during rendering")
        sources = [c for bone in rig.bones for c in bone.cels]
        for cel in [*sources, *rig.hair]:
            path = args.recipe.parent / cel.path
            if path.is_symlink() or sha256(path) != cel.sha256:
                raise ValueError(f"Artwork changed during rendering: {path}")
        if edit and read_edit(*clock, include_cast=True) != edit:
            raise ValueError("Edit changed during rendering")
        summary = dict(
            character=rig.character,
            guide_sha256=digest,
            fps=rig.fps,
            start=rig.start,
            endExclusive=rig.end,
            size=rig.size,
            cuts=[],
            review="pending",
            quality=qc,
            **({"guides_only": True} if args.guides_only else {}),
        )
        save(
            work / "report.json",
            dict(**summary, edit=edit, input=str(args.recipe.resolve()), frames=rows),
        )
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("Use a new take directory")
        os.rename(work, args.out)
    return dict(
        **summary,
        frames=len(rows),
        report=str(args.out / "report.json"),
        directory=None if args.guides_only else str(args.out / "frames"),
    )
