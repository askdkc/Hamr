"""Compare unretimed Endroll review composites and their native character takes."""

import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.temporal_quality import measure
from astrally.movie.project import read_json, sha256

SHOTS = {"action": 10, "line": 20, "run": 24}


def decode(path, fps):
    capture = cv2.VideoCapture(str(path))
    images = []
    try:
        if capture.get(cv2.CAP_PROP_FPS) != fps:
            raise ValueError(f"Unexpected rate for {path}")
        while True:
            ok, image = capture.read()
            if not ok:
                break
            if image.shape != (720, 1280, 3):
                raise ValueError("Expected 1280x720 photography")
            images.append(image)
    finally:
        capture.release()
    if len(images) != fps * 3 // 2:
        raise ValueError(f"Missing frames in {path}")
    return images


def audio(path):
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-f", "s16le", "-"]
    )


def ssim(left, right):
    # Retain the review's 11x11 luminance window and constants.
    def blur(value):
        return cv2.GaussianBlur(value, (11, 11), 1.5)

    a, b = (cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32) for x in (left, right))
    u, v = blur(a), blur(b)
    cov = blur(a * b) - u * v
    return float(
        np.mean(
            (2 * u * v + 6.5025)
            * (2 * cov + 58.5225)
            / ((u * u + v * v + 6.5025) * (blur(a * a) - u * u + blur(b * b) - v * v + 58.5225))
        )
    )


def inspect_take(folder, world, shot, fps):
    report = read_json(folder / "report.json")
    stage = read_json(world / "report.json")
    if (
        sha256(world / "report.json") != report["world_sha256"]
        or report["fps"] != fps
        or report["start"] != SHOTS[shot] * fps
        or report["native_frames"] != fps // 2
    ):
        raise ValueError("Changed stage or incorrect review interval")
    temporal = measure(folder)
    surface = stage["characters"][report["character"]]["surface"]
    touching = {}
    errors = {}
    for row in report["frames"]:
        for name, value in row["stroke_error_px"].items():
            errors.setdefault(name, []).append(value)
        if shot != "run":
            continue
        path = folder / "temporal" / f"frame-{row['frame']:06d}.npz"
        with np.load(path, allow_pickle=False) as data:
            labels = data["object_id"]
        for first, second in [
            ("hand", "forearm"),
            ("forearm", "upper_arm"),
            ("upper_arm", "sleeve_r"),
        ]:
            a = labels == report["part_ids"][first]
            b = labels == report["part_ids"][second]
            edge = cv2.dilate(a.astype(np.uint8), np.ones((3, 3), np.uint8)) & b
            touching.setdefault(first + "_" + second, []).append(int(edge.sum()))
    pairs = [p for p in temporal["pairs"] if p["warp_mae"] is not None]
    return dict(
        report_sha256=temporal["report_sha256"],
        unseen=report["unseen_parts"],
        min_area2=min(row["min_double_area"] for row in report["frames"]),
        max_stroke_distance_px={k: max(v) for k, v in errors.items()},
        minimum_touching_pixels={k: min(v) for k, v in touching.items()},
        world_max_hair_arc_error=surface["max_arc_error"],
        world_max_cloth_edge_error=surface["max_edge_error"],
        world_contacts=sum(v["contacts"] for v in surface["contacts"]),
        valid_pairs=len(pairs),
        motion_compensated_mae=float(np.mean([p["warp_mae"] for p in pairs])) if pairs else None,
        repeated_frames=temporal["repeated_frames"],
        parts=temporal["parts"],
    )


def compare(review, candidate):
    clips = review / "review-clips"
    baseline = read_json(clips / "metrics.json")
    original = decode(clips / "original24.mp4", 24)
    result = {}
    shared = {}
    for fps in [60, 120]:
        movie = candidate / f"sakuga{fps}.mp4"
        images = decode(movie, fps)
        sound = audio(movie)
        if not sound or sound != audio(clips / f"parts{fps}.mp4"):
            raise ValueError("Audio mismatch")
        for index, shot in enumerate(SHOTS):
            folder = candidate / f"final{fps}-{shot}"
            world = review / f"bound120-{shot}"
            data = inspect_take(folder, world, shot, fps)
            rows = read_json(folder / "report.json")["frames"]
            sequence = [r["sha256"] for r in rows[:: fps // 60]]
            if shared.setdefault(shot, sequence) != sequence:
                raise ValueError(f"Native frame mismatch on {shot}")
            matches = []
            for i in range(12):
                if i * fps % 24:
                    continue
                local = i * fps // 24
                score = ssim(original[index * 12 + i], images[index * fps // 2 + local])
                source = 24 * SHOTS[shot] + i
                matches.append(
                    dict(
                        source_frame=source,
                        ssim=score,
                        approved_timestamp=rows[local]["drawing"] == source,
                    )
                )
            worst = min(m["ssim"] for m in matches)
            data.update(
                matches=matches,
                gate=0.95,
                passed=worst >= 0.95,
                minimum=worst,
                previous=baseline[shot][f"parts{fps}"]["minimum"],
                rife60=baseline[shot]["rife60"]["minimum"],
                movie_sha256=sha256(movie),
            )
            result[f"{shot}{fps}"] = data
        del images
    return dict(review="pending", shots=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.review, args.candidate), indent=2, allow_nan=False))
