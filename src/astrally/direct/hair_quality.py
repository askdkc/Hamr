"""Single-shot decoded ROI diagnostics. Never promote a take from an image metric."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from astrally.movie.project import sha256

from .backends import Data


def measure(path: Path, roi: list[int], fps: int, frames: int) -> Data:
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Hair quality requires the astrally[motion] OpenCV extra") from exc

    x, y, w, h = roi
    if min(x, y) < 0 or min(w, h) < 32 or frames < 2 or fps < 1:
        raise ValueError("Provide a nonnegative ROI of at least 32x32 and a valid shot clock")
    digest = sha256(path)
    capture = cv2.VideoCapture(str(path))
    pairs: list[Data] = []
    detail = []
    previous = None
    repeats = []
    try:
        if not capture.isOpened() or abs(capture.get(cv2.CAP_PROP_FPS) - fps) > 1e-3:
            raise ValueError(f"Cannot decode at requested {fps} fps: {path}")
        flow = cv2.DISOpticalFlow.create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        for frame in range(frames):
            ok, pixels = capture.read()
            if not ok:
                raise ValueError(f"Missing frame {frame}: {path}")
            size = [pixels.shape[1], pixels.shape[0]]
            if x + w > size[0] or y + h > size[1]:
                raise ValueError(f"ROI outside frame {frame}: {path}")
            if not frame:
                grid = np.indices((h, w), dtype=np.float32)[::-1].transpose(1, 2, 0).copy()
                initial = size
            elif size != initial:
                raise ValueError("Shot dimensions changed")
            gray = cv2.cvtColor(pixels[y : y + h, x : x + w], cv2.COLOR_BGR2GRAY)
            detail.append(float(np.abs(cv2.Laplacian(gray, cv2.CV_32F)).mean()))
            if previous is not None:
                if np.array_equal(previous, gray):
                    repeats.append(frame)
                forward = flow.calc(previous, gray, np.zeros_like(grid))
                backward = flow.calc(gray, previous, np.zeros_like(grid))
                uv = grid + forward
                residual = forward + cv2.remap(backward, uv, None, cv2.INTER_LINEAR)
                valid = (
                    (np.square(residual).sum(axis=2) <= 1)
                    & (uv[:, :, 0] >= 0)
                    & (uv[:, :, 0] < w - 1)
                    & (uv[:, :, 1] >= 0)
                    & (uv[:, :, 1] < h - 1)
                )
                if not valid.any():
                    raise ValueError(f"No consistent correspondences at frame {frame}")
                warped = cv2.remap(gray, uv, None, cv2.INTER_LINEAR)
                error = cv2.absdiff(previous, warped)[valid]
                speed = cv2.magnitude(forward[:, :, 0], forward[:, :, 1])[valid]
                pairs.append(
                    dict(
                        frame=frame,
                        coverage=float(valid.mean()),
                        warp_mae=float(error.mean()),
                        motion_px=float(speed.mean()),
                    )
                )
            previous = gray
        if capture.read()[0]:
            raise ValueError(f"Unexpected frames beyond {frames}: {path}")
    finally:
        capture.release()
    if sha256(path) != digest:
        raise ValueError(f"Clip changed during analysis: {path}")
    return dict(
        sha256=digest,
        size=size,
        frames=frames,
        fps=fps,
        roi=roi,
        warp_mae=float(np.mean([p["warp_mae"] for p in pairs])),
        mean_motion_px=float(np.mean([p["motion_px"] for p in pairs])),
        min_coverage=min(p["coverage"] for p in pairs),
        mean_abs_laplacian=float(np.mean(detail)),
        repeated_frames=repeats,
        worst_frame=max(pairs, key=lambda p: p["warp_mae"])["frame"],
        pairs=pairs,
    )


def command(args: argparse.Namespace) -> Data:
    sample = args.roi, args.fps, args.frames
    current = measure(args.clip, *sample)
    actions: list[str] = []
    result: Data = dict(clip=current, review="pending", repairs=actions, comparison="unmeasured")
    if current["min_coverage"] < 0.7:
        actions.append("Inspect occlusion and the crop at low-coverage pairs")
    if current["repeated_frames"]:
        actions.append("Check repeated exposures against the shot clock")
    if args.baseline:
        base = measure(args.baseline, *sample)
        if base["size"] != current["size"]:
            raise ValueError("Expected matching shot dimensions")
        result["baseline"] = base
        if base["min_coverage"] < 0.7 or current["min_coverage"] < base["min_coverage"] - 0.05:
            actions.append("Recheck correspondence coverage before comparing residuals")
        if base["warp_mae"] == 0:
            actions.append("No measurable baseline error, verify the reference and ROI")
        else:
            gain = 1 - current["warp_mae"] / base["warp_mae"]
            result["warp_reduction"] = gain
            if gain < 0.3:
                actions.append(
                    "Below 30% target, inspect keys, in-betweens, render and encode at worst pair"
                )
        if (
            current["mean_motion_px"] < 0.95 * base["mean_motion_px"]
            or current["mean_motion_px"] == 0
        ):
            actions.append("Check for lost follow-through against head-relative guide tips")
        if current["mean_abs_laplacian"] < 0.95 * base["mean_abs_laplacian"]:
            actions.append("Inspect fine ink and highlights before filtering and encoding")
        result["comparison"] = "inspect" if actions else "targets_met"
    return result
