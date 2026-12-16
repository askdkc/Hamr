"""Local randomized playback and all-sample half-speed review, outside scoring."""

import argparse
import json
import secrets
import shutil
import subprocess
from pathlib import Path

import cv2
from independent_motion import MODES

from astrally.direct.backends import save
from astrally.movie.project import sha256


def video_times(path):
    times = json.loads(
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
                path,
            ]
        )
    )
    return [float(x["pts_time"]) for x in times["frames"]]


def create(root, baseline):
    dest = root / "review"
    dest.mkdir()
    order = list(MODES)
    secrets.SystemRandom().shuffle(order)
    mapping = {}
    for label, mode in zip("ABCD", order, strict=True):
        source = root / mode if mode != "registered" else baseline
        mapping[label] = dict(mode=mode)
        for rate in (60, 120):
            target = dest / f"{label}-{rate}.mp4"
            original = source / f"preview-{rate}.mp4"
            shutil.copyfile(original, target)
            if sha256(original) != sha256(target):
                raise ValueError("Preview changed")
            mapping[label][str(rate)] = sha256(target)
        half = dest / f"{label}-slow.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-n",
                "-i",
                target,
                "-map",
                "0:v",
                "-c:v",
                "copy",
                "-bsf:v",
                "setts=pts=2*PTS:dts=2*DTS:duration=2*DURATION",
                "-an",
                "-movflags",
                "faststart",
                half,
            ],
            check=True,
        )
        times = video_times(half)
        if len(times) != 180 or max(abs(t - i / 60) for i, t in enumerate(times)) > 1e-5:
            raise ValueError("Expected 180 half-speed samples")
    save(root / "review-order.json", mapping)
    shutil.copyfile(Path(__file__).with_name("playback.html"), dest / "index.html")
    # Fixed quadrants and no audio in this slower inspection export.
    cmd = ["ffmpeg", "-loglevel", "error", "-n"]
    for k in "ABCD":
        cmd += ["-i", dest / f"{k}-slow.mp4"]
    cmd += [
        "-filter_complex",
        "[0:v][1:v]hstack[top];[2:v][3:v]hstack[bottom];[top][bottom]vstack[out]",
        "-map",
        "[out]",
        "-an",
        "-r",
        "60",
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-crf",
        "15",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "faststart",
        dest / "four-up.mp4",
    ]
    subprocess.run(cmd, check=True)
    if len(video_times(dest / "four-up.mp4")) != 180:
        raise ValueError("Dropped review samples")
    cap = cv2.VideoCapture(str(dest / "four-up.mp4"))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 135)
    ok, img = cap.read()
    cap.release()
    if not ok or not cv2.imwrite(str(dest / "frame.jpg"), cv2.resize(img, (1280, 720))):
        raise ValueError("Decode failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("study", type=Path)
    p.add_argument("baseline", type=Path)
    args = p.parse_args()
    create(args.study, args.baseline)
