"""Stable semantic mattes and variable palette bindings, separate from approved ink."""

from typing import Annotated

import cv2
import numpy as np
from PIL import Image, ImageColor
from pydantic import Field, StringConstraints

from astrally.movie.project import Name, Record, Text

from .storage import Assets, new_take, write

Style = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.-]+$")]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class Region(Record):
    id: int = Field(gt=0, le=65535)
    fill: Style
    ink: Style
    seeds: dict[str, list[int]] = Field(default_factory=dict)
    mask: Text | None = None
    shades: dict[Style, Text] = Field(default_factory=dict)


class Look(Record):
    start: int = Field(ge=0)
    name: Name
    intent: Text
    overrides: dict[Style, Color] = Field(default_factory=dict)


class Paint(Record):
    line: Text
    start: int = Field(default=0, ge=0)
    end: int = Field(gt=0)
    gap: int = Field(default=0, ge=0, le=8)
    regions: dict[Style, Region] = Field(min_length=1)
    palette: dict[Style, Color] = Field(min_length=1)
    script: list[Look] = Field(min_length=1)
    reference: Text | None = None
    resets: list[int] = Field(default_factory=list)
    max_color_delta: int | None = Field(default=None, ge=0, le=255)


def matte(path, shape=None):
    with Image.open(path) as im:
        if im.mode != "L" or (shape and im.size != shape[::-1]):
            raise ValueError(f"Expected a registered grayscale matte at {path}")
        return np.asarray(im)


def index(line, gap, regions, seeds, masks, previous):
    ink = line >= 128
    barrier = ink.astype("uint8")
    if gap:
        barrier = close_gaps(ink, gap)
    count, areas = cv2.connectedComponents(1 - barrier, connectivity=4)
    border = set(np.concatenate([areas[0], areas[-1], areas[:, 0], areas[:, -1]]))
    ids = np.zeros(count, np.uint16)
    claimed = set()
    for name, reg in regions.items():
        if name in seeds:
            x, y = seeds[name]
            if not (0 <= y < len(line) and 0 <= x < line.shape[1]):
                raise ValueError(f"Seed out of bounds for {name}")
            labels = [areas[y, x]]
        elif name in masks:
            labels = np.unique(areas[masks[name] & (areas != 0)])
        else:
            continue
        if not len(labels) or any(i == 0 or i in border or ids[i] for i in labels):
            raise ValueError(f"Leaking, empty or conflicting region {name}")
        ids[labels] = reg.id
        claimed.add(reg.id)
    for i in range(1, count):
        if i in border or ids[i]:
            continue
        if previous is None:
            raise ValueError(f"Unpainted closed area {i}")
        candidates, pixels = np.unique(previous[areas == i], return_counts=True)
        j = pixels.argmax()
        if not candidates[j] or candidates[j] in claimed or pixels[j] * 2 <= pixels.sum():
            raise ValueError(f"Ambiguous temporal match for area {i}, add a seed")
        ids[i] = candidates[j]
        claimed.add(ids[i])
    if claimed != {r.id for r in regions.values()}:
        raise ValueError("Missing or merged region, check ink gaps and seeds")
    labels = ids[areas]
    if previous is not None:
        for name, reg in regions.items():
            prior = previous[labels == reg.id]
            values, weights = np.unique(prior, return_counts=True)
            if weights.max() * 2 > prior.size and values[weights.argmax()] not in (0, reg.id):
                raise ValueError(f"Temporal color ID conflict for {name}")
    for name, mask in masks.items():
        if not np.array_equal(mask & (areas != 0), labels == regions[name].id):
            raise ValueError(f"Region boundary mismatch for {name}")
    # Ink separates regions, but interior ink and repaired holes need opaque underpaint.
    outside = np.isin(areas, list(border - {0})).astype("uint8")
    exterior = cv2.dilate(outside, np.ones((3, 3), "uint8")) != 0
    underpaint = (barrier != 0) & (~exterior | ~ink)
    _, near = cv2.distanceTransformWithLabels(
        (labels == 0).astype("uint8"), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    labels[underpaint] = np.r_[np.uint16(0), labels[labels != 0]][near[underpaint]]
    return labels, int(np.count_nonzero(barrier & ~ink))


def close_gaps(ink, gap):
    # Close short horizontal/vertical interruptions without eroding the canvas edge.
    barrier = ink.copy()
    for axis in (0, 1):
        line = ink if axis else ink.T
        out = barrier if axis else barrier.T
        for n in range(1, gap + 1):
            endpoints = line[:, : -n - 1] & line[:, n + 1 :]
            for j in range(1, n + 1):
                out[:, j : j + endpoints.shape[1]] |= endpoints
    return barrier.astype("uint8")


def colorize(labels, line, regions, palette, shades):
    # Extend base paint under the antialiased ink, without thickening the ink matte.
    _, nearest = cv2.distanceTransformWithLabels(
        (labels == 0).astype("uint8"), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    owners = np.r_[np.uint16(0), labels[labels != 0]][nearest]
    rgb = np.zeros((*labels.shape, 4), np.uint8)
    for name, r in regions.items():
        inside = labels == r.id
        outline = (owners == r.id) & (line > 0)
        rgb[inside] = (*ImageColor.getrgb(palette[r.fill]), 255)
        occupied = np.zeros_like(inside)
        for style in r.shades:
            mask = shades[name, style]
            if (mask & (~inside | occupied)).any():
                raise ValueError(f"Overlapping or escaped shadow {name}.{style}")
            rgb[mask, :3] = ImageColor.getrgb(palette[style])
            occupied |= mask
        a = line[outline, None].astype(float) / 255
        color = ImageColor.getrgb(palette[r.ink])
        rgb[outline, :3] = np.rint(rgb[outline, :3] * (1 - a) + a * color)
        edge = outline & ~inside
        rgb[edge, :3] = color
        rgb[edge, 3] = line[edge]
    return rgb


def run(recipe, out, reuse=None):
    with new_take(out) as work:
        assets = Assets(recipe, work, reuse)
        spec = Paint.model_validate(assets.sources)
        regs = spec.regions
        starts = [s.start for s in spec.script]
        if (
            any(not spec.start <= f < spec.end for f in spec.resets)
            or starts != sorted(set(starts))
            or starts[0] != spec.start
            or starts[-1] >= spec.end
            or len({r.id for r in regs.values()}) != len(regs)
        ):
            raise ValueError("Invalid color script or duplicate region ID")
        styles = set(spec.palette)
        for r in regs.values():
            if {r.fill, r.ink, *r.shades} - styles:
                raise ValueError("Unknown palette ID")
            for key in r.seeds:
                if not spec.start <= int(key) < spec.end or str(int(key)) != key:
                    raise ValueError("Seed outside paint range")
        if any(set(s.overrides) - styles for s in spec.script):
            raise ValueError("Unknown override ID")
        previous = prev_hash = None
        prior_rgb = prior_ink = None
        checks = []
        for f in range(spec.start, spec.end):
            if f in spec.resets:
                previous = prev_hash = None
            look = next(s for s in reversed(spec.script) if f >= s.start)
            colors = spec.palette | look.overrides
            path = assets.path(spec.line, f)
            ink = matte(path, previous.shape if previous is not None else None)
            masks = {k: assets.path(r.mask, f) for k, r in regs.items() if r.mask}
            seeds = {k: r.seeds[str(f)] for k, r in regs.items() if str(f) in r.seeds}
            deps = [
                "regions/2",
                assets.digest(path),
                spec.gap,
                {k: r.id for k, r in regs.items()},
                seeds,
                {k: assets.digest(p) for k, p in masks.items()},
                prev_hash,
            ]

            def extract(dest, ink=ink, masks=masks, seeds=seeds, previous=previous):
                labels, gaps = index(
                    ink,
                    spec.gap,
                    regs,
                    seeds,
                    {k: matte(p, ink.shape) > 127 for k, p in masks.items()},
                    previous,
                )
                np.savez_compressed(dest, labels=labels, gaps=gaps)

            name = f"indices/frame-{f:06}.npz"
            prior_ids = previous
            with np.load(assets.build(name, deps, extract), allow_pickle=False) as data:
                previous = data["labels"]
                gaps = int(data["gaps"])
            prev_hash = assets.outputs[name]["sha256"]
            shades = {
                (k, s): matte(assets.path(p, f), ink.shape) > 127
                for k, r in regs.items()
                for s, p in r.shades.items()
            }
            result = colorize(previous, ink, regs, colors, shades)
            # Compare only like-for-like interiors. Look boundaries, changed
            # silhouettes, antialiased strokes and explicit resets are separate.
            deltas = {}
            if prior_ids is not None and f not in starts:
                same = (previous == prior_ids) & (ink == 0) & (prior_ink == 0)
                difference = np.abs(result[..., :3].astype("i2") - prior_rgb).max(axis=2)
                for key, reg in regs.items():
                    pixels = difference[same & (previous == reg.id)]
                    peak = int(pixels.max(initial=0))
                    deltas[key] = dict(
                        compared=pixels.size,
                        changed=int(np.count_nonzero(pixels)),
                        peak=peak if pixels.size else None,
                    )
                    if spec.max_color_delta is not None and (
                        not pixels.size or peak > spec.max_color_delta
                    ):
                        raise ValueError(f"Temporal color check failed at frame {f} for {key}")
            prior_rgb, prior_ink = result[..., :3], ink
            if spec.reference:
                with Image.open(assets.path(spec.reference, f)) as ref:
                    if not np.array_equal(result, np.asarray(ref.convert("RGBA"))):
                        raise ValueError(f"Color/alpha discrepancy at frame {f}")
            dest = work / f"frame-{f:06}.png"
            Image.fromarray(result).save(dest)
            with Image.open(dest) as saved:
                if not np.array_equal(result, np.asarray(saved)):
                    raise ValueError("Paint round-trip changed")
            checks.append(
                dict(
                    frame=f,
                    look=look.name,
                    temporal=deltas,
                    bridged_pixels=gaps,
                    pixels={k: int((previous == r.id).sum()) for k, r in regs.items()},
                )
            )
        write(work / "colors.json", checks)
        summary = assets.report(
            version="astrally.paint/1",
            frames=len(checks),
            bridged_pixels=sum(c["bridged_pixels"] for c in checks),
        )
    return summary
