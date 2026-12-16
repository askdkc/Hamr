"""Independently decode both rates, check pinned sample scores and measure elbow curvature."""

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from review_coherent import inspect
from v3_compare import SHOTS, audio, decode, ssim

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256


def validate(root, reference, previous, base):
    target = decode(reference, 24)
    scores = read_json(root / "legacy.json")
    report = dict(original=sha256(reference), threshold=0.95, video={}, shots={})
    shared = {s: {} for s in SHOTS}
    for rate in (120, 60):
        path = root / f"preview-{rate}.mp4"
        clip = decode(path, rate)
        pts = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "frame=pts_time",
                    "-of",
                    "json",
                    str(path),
                ]
            )
        )
        times = np.array([float(x["pts_time"]) for x in pts["frames"]])
        delta = float(np.max(np.abs(times - np.arange(3 * rate // 2) / rate)))
        if (
            delta > 1e-6
            or len(clip) != 3 * rate // 2
            or audio(path) != audio(base / f"sakuga{rate}.mp4")
        ):
            raise ValueError("Video timestamps or audio changed")
        report["video"][rate] = dict(count=len(clip), pts_max_s=delta, sha256=sha256(path))
        for i, shot in enumerate(SHOTS):
            take = root / f"v4{rate}-{shot}"
            old = previous / f"v4{rate}-{shot}"
            checks = inspect(take, old, shared[shot])
            rows = read_json(take / "report.json")["frames"]
            if len({r["sha256"] for r in rows}) != len(rows):
                raise ValueError("Duplicate PNG")
            name = f"{shot}-{rate}"
            samples = {
                str(j): ssim(target[12 * i + j], clip[rate * i // 2 + j * rate // 24])
                for j in range(12)
                if (j * rate) % 24 == 0
            }
            if samples.keys() != scores[name]["ssim"].keys() or any(
                abs(s - scores[name]["ssim"][k]) > 1e-6 for k, s in samples.items()
            ):
                raise ValueError("Comparison does not reproduce")
            checks.update(
                minimum=min(samples.values()),
                passed=min(samples.values()) >= 0.95,
                points=len(samples),
            )
            if shot == "run":
                elbows = []
                for row in rows:
                    if row["approved_tick"]:
                        continue
                    p = np.array(row["dense_registration"]["contour"])
                    if (
                        p.shape != (7, 2)
                        or not np.isfinite(p).all()
                        or not p[2, 0] < p[3, 0] < p[4, 0]
                        or np.ptp(p[2:5, 1]) > 1e-6
                    ):
                        raise ValueError("Elbow cusp or discontinuous tangent")
                    elbows.append(p[3].tolist())
                checks["elbow_samples"] = len(elbows)
            report["shots"][name] = checks
            print(name, checks["minimum"], checks["passed"], checks["common_ticks"], flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("root", "reference", "previous", "base", "out"):
        parser.add_argument(k, type=Path)
    args = parser.parse_args()
    result = validate(args.root, args.reference, args.previous, args.base)
    save(args.out, result)
    if not all(s["passed"] for s in result["shots"].values()):
        raise SystemExit(1)
