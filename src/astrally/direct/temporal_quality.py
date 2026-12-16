"""Measure rig playback with exact backward motion and visible part correspondences."""

from pathlib import Path

import numpy as np

from astrally.movie.project import read_json, sha256

from .backends import Data
from .rife import _png


def measure(folder: Path) -> Data:
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Temporal checks require the astrally[motion] extra") from exc
    path = folder / "report.json"
    digest = sha256(path)
    report = read_json(path)
    ids = report.get("part_ids")
    if not ids or report["cuts"] or report["interpolated_frames"]:
        raise ValueError("Expected one native motion take with temporal passes")
    fps = report["fps"]
    frames = range(report["start"], report["endExclusive"])
    previous = prior = old = None
    last = {}
    pairs = []
    parts = {
        name: dict(visible=0, updates=0, peak_speed_px_s=0.0, peak_acceleration_px_s2=0.0)
        for name in ids
    }
    for frame, row in zip(frames, report["frames"], strict=True):
        png = folder / "frames" / f"frame-{frame:06d}.png"
        buffer = folder / "temporal" / png.with_suffix(".npz").name
        if (
            row["frame"] != frame
            or row["kind"] != "rig"
            or buffer.is_symlink()
            or sha256(png) != row["sha256"]
            or sha256(buffer) != row["temporal"]["sha256"]
        ):
            raise ValueError(f"Missing or changed native frame {frame}")
        rgba = np.asarray(_png(png, tuple(report["size"])))
        gray = cv2.cvtColor(rgba, cv2.COLOR_RGBA2GRAY)
        with np.load(buffer, allow_pickle=False) as data:
            obj = data["object_id"]
            mask = ~data["occlusion"]
            flow = data["backward_px"]
            ink = data["line_art"]
            if (
                data["tick_120"].item() * fps != frame * 120
                or not np.isfinite(flow).all()
                or mask.shape != gray.shape
                or flow.shape != (*gray.shape, 2)
            ):
                raise ValueError(f"Invalid history at {frame}")
        for name, index in ids.items():
            part = parts[name]
            selected = obj == index
            if not selected.any():
                last.pop(name, None)
                continue
            part["visible"] += 1
            y, x = np.nonzero(selected)
            location = complex(float(x.mean()), float(y.mean()))
            if name in row["joints"]:
                location = complex(*row["joints"][name]["tip"])
            elif name in row.get("hair", {}):
                location = complex(*row["hair"][name]["points"][-1])
            speed = None
            if name in last:
                pos, velocity = last[name]
                speed = (location - pos) * fps
                part["peak_speed_px_s"] = max(part["peak_speed_px_s"], abs(speed))
                if velocity is not None:
                    part["peak_acceleration_px_s2"] = max(
                        part["peak_acceleration_px_s2"], abs(speed - velocity) * fps
                    )
            if (
                previous is None
                or not np.array_equal(obj == index, prior == index)
                or not np.array_equal(rgba[selected], old[selected])
            ):
                part["updates"] += 1
            last[name] = location, speed
        if previous is not None:
            grid = np.indices(gray.shape, dtype=np.float32)[::-1].transpose(1, 2, 0)
            uv = grid + flow
            valid = mask & (obj > 0)
            warped = cv2.remap(previous, uv, None, cv2.INTER_LINEAR)
            error = cv2.absdiff(gray, warped)
            detail = np.abs(cv2.Laplacian(gray, cv2.CV_32F))
            pairs.append(
                dict(
                    frame=frame,
                    coverage=float(valid.sum() / max(1, (obj > 0).sum())),
                    warp_mae=float(error[valid].mean()) if valid.any() else None,
                    ink_mae=float(error[valid & ink].mean()) if (valid & ink).any() else None,
                    ink_detail=float(detail[ink].mean()) if ink.any() else None,
                )
            )
        previous, prior, old = gray, obj, rgba
    for part in parts.values():
        part["visible_update_hz"] = fps * part["updates"] / max(1, part["visible"])
    if sha256(path) != digest:
        raise ValueError("Motion report changed during inspection")
    return dict(
        report_sha256=digest,
        frames=len(frames),
        fps=fps,
        parts=parts,
        pairs=pairs,
        repeated_frames=report["quality"]["repeated_frames"],
        review="pending",
    )
