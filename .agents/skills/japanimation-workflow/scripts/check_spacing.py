"""Measure one uninterrupted drawing track. Limits flag frames for review only."""

import argparse
import csv
import math
import sys
from itertools import pairwise
from pathlib import Path

FORMATS = (["frame", "x", "y"], ["frame", "angle"], ["frame", "value"])


def read_track(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        header = next(rows, None)
        if header not in FORMATS:
            raise ValueError(f"{path}: expected frame,x,y or frame,angle or frame,value")
        frames = []
        points = []
        for row in rows:
            if len(row) != len(header):
                raise ValueError(f"{path}:{rows.line_num}: wrong column count")
            frame = int(row[0])
            if frames and frame != frames[-1] + 1:
                raise ValueError(f"{path}:{rows.line_num}: expected frame {frames[-1] + 1}")
            point = tuple(map(float, row[1:]))
            if not all(map(math.isfinite, point)):
                raise ValueError(f"{path}:{rows.line_num}: non-finite measurement")
            frames.append(frame)
            points.append(point)
    if len(frames) < 2:
        raise ValueError(f"{path}: need at least two consecutive frames")
    return header, frames, points


def difference(end, start, angle=False):
    delta = tuple(b - a for b, a in zip(end, start, strict=True))
    if angle:
        return (math.remainder(delta[0], 360),)
    return delta


def measure(args):
    header, frames, points = read_track(args.track)
    angle = header == ["frame", "angle"]
    target = None
    if args.reference:
        columns, times, target = read_track(args.reference)
        if header != columns or times != frames:
            raise ValueError("reference must have the same columns and frame numbers")
    elif args.max_error is not None:
        raise ValueError("--max-error requires --reference")

    limits = {
        "step": args.max_step,
        "accel": args.max_accel,
        "jerk": args.max_jerk,
        "error": args.max_error,
    }
    for name, limit in limits.items():
        if limit is not None and (not math.isfinite(limit) or limit < 0):
            raise ValueError(f"{name} limit must be finite and nonnegative")
    if args.max_accel is not None and len(frames) < 3:
        raise ValueError("acceleration needs at least three frames")
    if args.max_jerk is not None and len(frames) < 4:
        raise ValueError("jerk needs at least four frames")

    # Subtract vectors before taking magnitudes so a reversal at constant speed is visible.
    orders = [points]
    for order in range(1, 4):
        previous = orders[-1]
        orders.append([difference(b, a, angle and order == 1) for a, b in pairwise(previous)])
    for i, frame in enumerate(frames):
        step, accel, jerk = (math.hypot(*orders[k][i - k]) if i >= k else None for k in (1, 2, 3))
        error = None if target is None else math.hypot(*difference(points[i], target[i], angle))
        metrics = dict(
            step=step,
            speed=None if step is None else step * args.fps,
            accel=None if accel is None else accel * args.fps**2,
            jerk=None if jerk is None else jerk * args.fps**3,
            error=error,
        )
        if any(v is not None and not math.isfinite(v) for v in metrics.values()):
            raise ValueError(f"frame {frame}: non-finite result")
        flags = [
            k
            for k, v in limits.items()
            if v is not None and metrics[k] is not None and metrics[k] > v
        ]
        delta = orders[1][i - 1] if i else ()
        dx = delta[0] if delta else None
        dy = delta[1] if len(delta) == 2 else None
        yield {"frame": frame, "dx": dx, "dy": dy, **metrics, "review": "|".join(flags)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("track", type=Path, help="CSV: frame,x,y or frame,angle (°) or frame,value")
    parser.add_argument("--fps", required=True, type=float)
    parser.add_argument("--reference", type=Path, help="approved track at the same frames")
    parser.add_argument("--max-step", type=float, help="units per frame")
    parser.add_argument("--max-accel", type=float, help="units per second squared")
    parser.add_argument("--max-jerk", type=float, help="units per second cubed")
    parser.add_argument("--max-error", type=float, help="distance from reference in track units")
    args = parser.parse_args()
    if not math.isfinite(args.fps) or args.fps < 24:
        parser.error("use the drawing rate (finite, at least 24 fps)")
    try:
        rows = list(measure(args))
    except (OSError, ValueError, OverflowError, csv.Error) as exc:
        parser.error(str(exc))
    output = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    output.writeheader()
    output.writerows(rows)
    return int(any(row["review"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
