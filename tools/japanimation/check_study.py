"""Audit timed deliverables and the separation of historical and exploratory results."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from independent_motion import MODES
from inspection_reels import video_times
from study_keys import SHOTS
from v3_compare import audio, decode, ssim

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256


def audit(root, original, base):
    source = decode(original, 24)
    lock = read_json(root / "baseline.json")
    if lock["reference"] != sha256(original):
        raise ValueError("Different historical reference")
    mapping = read_json(root / "review-order.json")
    report = {}
    for mode in MODES:
        path = base if mode == "registered" else root / mode
        code = next(letter for letter, entry in mapping.items() if entry["mode"] == mode)
        scores = read_json(path / "legacy.json")
        for rpm in (60, 120):
            film = path / f"preview-{rpm}.mp4"
            copy = root / "review" / f"{code}-{rpm}.mp4"
            if (
                sha256(copy) != sha256(film)
                or not audio(film)
                or audio(film) != audio(base / f"preview-{rpm}.mp4")
            ):
                raise ValueError("Changed playback copy or audio")
            samples = decode(film, rpm)
            times = video_times(film)
            if (
                len(samples) != rpm * 3 // 2
                or len(times) != len(samples)
                or max(abs(t - i / rpm) for i, t in enumerate(times)) > 1e-6
            ):
                raise ValueError("Dropped samples or wrong cadence")
            for i, shot in enumerate(SHOTS):
                key = f"{shot}-{rpm}"
                values = {
                    str(j): ssim(source[i * 12 + j], samples[i * rpm // 2 + j * rpm // 24])
                    for j in range(12)
                    if j * rpm % 24 == 0
                }
                before = scores[key]
                if values.keys() != before["ssim"].keys() or any(
                    abs(v - before["ssim"][j]) > 1e-6 for j, v in values.items()
                ):
                    raise ValueError("SSIM does not reproduce")
                minimum = min(values.values())
                if abs(minimum - before["minimum"]) > 1e-6 or before["passed"] != (minimum >= 0.95):
                    raise ValueError("Changed gate")
                report[f"{mode}-{key}"] = dict(
                    points=len(values), minimum=minimum, passed=minimum >= 0.95
                )
        slow = root / "review" / f"{code}-slow.mp4"
        times = video_times(slow)
        if len(times) != 180 or max(abs(t - i / 60) for i, t in enumerate(times)) > 1.0e-5:
            raise ValueError("Bad half-speed playback")
        # Check every frame without relying on metadata or file sizes.
        native = cv2.VideoCapture(str(path / "preview-120.mp4"))
        slower = cv2.VideoCapture(str(slow))
        try:
            for _ in times:
                ok, a = native.read()
                valid, b = slower.read()
                if not ok or not valid or not np.array_equal(a, b):
                    raise ValueError("Half-speed picture mismatch")
        finally:
            native.release()
            slower.release()
    return dict(
        legacy=report, threshold=0.95, human_approval="pending", native_120_review="pending"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("study", "original", "baseline", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    save(args.out, audit(args.study, args.original, args.baseline))
