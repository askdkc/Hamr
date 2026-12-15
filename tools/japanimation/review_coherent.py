"""Recheck all character PNGs, common ticks and adjacent-frame differences."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from astrally.movie.project import read_json, sha256


def inspect(take, reference, shared):
    report = read_json(take / "report.json")
    old = read_json(reference / "report.json")
    if report["geometry"] != old["geometry"] or report["clock"] != old["clock"]:
        raise ValueError("Unmatched takes")
    if len(report["frames"]) != report["clock"]["output_fps"] // 2:
        raise ValueError("Incomplete regression")
    prev = None
    measures = []
    key_count = 0
    common = 0
    for row, source in zip(report["frames"], old["frames"], strict=True):
        t = row["tick_120"]
        if row["missing"] or row["minimum_area2"] <= 0 or t != source["tick_120"]:
            raise ValueError(f"Invalid drawing at {t}")
        if source["approved_tick"]:
            key_count += 1
            if source["sha256"] != row["sha256"]:
                raise ValueError(f"Changed key at {t}")
        if t in shared:
            common += 1
            if shared[t] != row["sha256"]:
                raise ValueError(f"Cadence mismatch at {t}")
        shared[t] = row["sha256"]
        pair = []
        for item, base in ((source, reference), (row, take)):
            path = base / "frames" / f"frame-{item['frame']:06d}.png"
            if sha256(path) != item["sha256"]:
                raise ValueError("Changed frame")
            image = cv2.imread(str(path), -1)
            pair.append(cv2.cvtColor(image, cv2.COLOR_RGBA2mRGBA))
        if prev is not None:
            measures.append(
                [t, *[float(cv2.absdiff(a, b).mean()) for a, b in zip(prev, pair, strict=True)]]
            )
        prev = pair
    values = np.array(measures)[:, 1:]
    return dict(
        keys=key_count,
        common_ticks=common,
        peak=values.max(axis=0).tolist(),
        mean=values.mean(axis=0).tolist(),
        median=np.median(values, axis=0).tolist(),
        adjacent=measures,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("v3", "candidate", "out"):
        parser.add_argument(k, type=Path)
    args = parser.parse_args()
    results = {}
    for shot in ["action", "line", "run"]:
        shared = {}
        for rate in (120, 60):
            name = f"{rate}-{shot}"
            data = inspect(args.candidate / ("v4" + name), args.v3 / ("v3" + name), shared)
            results[name] = data
            print(name, data["peak"], data["mean"], data["common_ticks"], flush=True)
    with args.out.open("x") as f:
        json.dump(results, f, indent=2)
