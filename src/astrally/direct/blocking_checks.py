"""Measure camera-relative art coverage and screen intent on a saved world."""

from __future__ import annotations

from math import atan2, degrees, hypot, radians
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from astrally.movie.project import Name, Record, Sha, Text, fingerprint, read_json, sha256

from .world import project

Positive = Annotated[FiniteFloat, Field(gt=0)]


class View(Record):
    yaw: FiniteFloat
    pitch: FiniteFloat = Field(ge=-90, le=90)
    radius: Positive = Field(le=180)


class Track(Record):
    views: dict[Text, View] | None = Field(default=None, min_length=1)
    direction: Literal["left", "right", "still"] | None = None
    tolerance_px: FiniteFloat = Field(default=0, ge=0)
    min_scale: Positive | None = None
    max_scale: Positive | None = None

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.min_scale and self.max_scale and self.min_scale > self.max_scale:
            raise ValueError("Inverted scale range")
        return self


class Pair(Record):
    root: Name
    tip: Name
    reference_m: Positive | None = None
    tolerance_m: FiniteFloat = Field(default=0, ge=0)
    min_motion_m: Positive | None = None


class Blocking(Record):
    report: Text
    sha256: Sha
    tracks: dict[Name, Track] = Field(min_length=1)
    near_to_far: list[Name] = Field(default_factory=list)
    most_to_least_travel: list[Name] = Field(default_factory=list)
    pairs: dict[Text, Pair] = Field(default_factory=dict)


def _view_vectors(views):
    result = []
    for view in views.values():
        yaw, pitch = radians(view.yaw), radians(view.pitch)
        result.append([np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch)])
    return np.array(result)


def _angles(view, local, rays):
    x, y, z = local
    angles = np.degrees(np.arccos(np.clip(rays @ local / np.linalg.norm(local), -1, 1)))
    names = [
        name
        for (name, v), angle in zip(view.items(), angles, strict=True)
        if angle <= v.radius + 1e-7
    ]
    return dict(yaw=degrees(atan2(x, z)), pitch=degrees(atan2(y, hypot(x, z))), available=names)


def measure(root, plan, start, end, fps):
    path = root / plan.report
    if sha256(path) != plan.sha256:
        raise ValueError("Changed blocking report")
    world = read_json(path)
    rows = world["frames"]
    if (
        world["version"] != "astrally.world/1"
        or world["fps"] != fps
        or (world["start"], world["endExclusive"]) != (start, end)
        or [r["frame"] for r in rows] != list(range(start, end))
        or world["frames_sha256"] != fingerprint(rows)
    ):
        raise ValueError("Incomplete or mistimed world frames")
    for order in (plan.near_to_far, plan.most_to_least_travel):
        if len(set(order)) != len(order) or not set(order) <= plan.tracks.keys():
            raise ValueError("Expected distinct tracked nodes in each order")
    nodes = set(plan.tracks)
    for pair in plan.pairs.values():
        nodes.update((pair.root, pair.tip))
    tracks = {k: dict(samples=[], missing_views=[], offscreen=[]) for k in plan.tracks}
    pairs = {k: dict(samples=[], outside_reference=[]) for k in plan.pairs}
    directions = {k: _view_vectors(t.views) for k, t in plan.tracks.items() if t.views}
    depth_errors = []
    width, height = world["size"]
    previous = {}
    for row in rows:
        frame = row["frame"]
        if not nodes <= row["nodes"].keys():
            raise ValueError(f"Missing blocking node at {frame}")
        poses = {k: np.asarray(row["nodes"][k]) for k in nodes}
        if any(p.shape != (3, 4) or not np.isfinite(p).all() for p in poses.values()):
            raise ValueError("Invalid world pose")
        eye = np.array(row["camera"]["position"])
        screen = project(
            np.array([p[:, 3] for p in poses.values()]), np.array(row["projection"]), frame
        )
        points = dict(zip(poses, screen, strict=True))
        for k, spec in plan.tracks.items():
            pose = poses[k]
            x, y, z = points[k].tolist()
            data = tracks[k]
            sample = dict(
                frame=frame, x_px=x, y_px=y, depth_m=z, px_per_m=row["camera"]["focal_px"] / z
            )
            if not (0 <= x < width and 0 <= y < height):
                data["offscreen"].append(frame)
            if spec.views:
                local = pose[:, :3].T @ (eye - pose[:, 3])
                sample.update(_angles(spec.views, local, directions[k]))
                if not sample["available"]:
                    data["missing_views"].append(frame)
            data["samples"].append(sample)
        order = plan.near_to_far
        if any(points[a][2] >= points[b][2] for a, b in zip(order, order[1:], strict=False)):
            depth_errors.append(frame)
        for k, pair in plan.pairs.items():
            a, b = pair.root, pair.tip
            offset = poses[b][:, 3] - poses[a][:, 3]
            local = poses[a][:, :3].T @ offset
            length = float(np.linalg.norm(offset))
            delta = points[b][:2] - points[a][:2]
            movement = float(np.linalg.norm(local - previous[k])) if k in previous else None
            pairs[k]["samples"].append(
                dict(
                    frame=frame,
                    length_m=length,
                    projected_px=float(np.linalg.norm(delta)),
                    vector_px=delta.tolist(),
                    root_relative_step_m=movement,
                )
            )
            if (
                pair.reference_m is not None
                and abs(length - pair.reference_m) > pair.tolerance_m + 1e-12
            ):
                pairs[k]["outside_reference"].append(frame)
            previous[k] = local

    for k, spec in plan.tracks.items():
        data = tracks[k]
        a, b = data["samples"][0], data["samples"][-1]
        dx = b["x_px"] - a["x_px"]
        scale = b["px_per_m"] / a["px_per_m"]
        direction = "still" if abs(dx) <= spec.tolerance_px else "right" if dx > 0 else "left"
        data.update(
            dx_px=dx,
            dy_px=b["y_px"] - a["y_px"],
            magnification=scale,
            direction=direction,
            direction_matches=direction == spec.direction if spec.direction else None,
            scale_matches=(spec.min_scale or 0) <= scale <= (spec.max_scale or float("inf"))
            if spec.min_scale or spec.max_scale
            else None,
        )
    for k, pair in plan.pairs.items():
        total = sum(s["root_relative_step_m"] or 0 for s in pairs[k]["samples"])
        pairs[k]["motion_m"] = total
        pairs[k]["below_motion_target"] = total < pair.min_motion_m if pair.min_motion_m else None
    order = plan.most_to_least_travel
    if sha256(path) != plan.sha256:
        raise ValueError("Changed blocking report")
    return dict(
        world_sha256=plan.sha256,
        tracks=tracks,
        pairs=pairs,
        depth_order_errors=depth_errors,
        travel_order_matches=all(
            abs(tracks[a]["dx_px"]) > abs(tracks[b]["dx_px"])
            for a, b in zip(order, order[1:], strict=False)
        )
        if order
        else None,
    )
