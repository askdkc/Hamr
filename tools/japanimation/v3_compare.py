"""Encode the registered Endroll 3D/2D results and measure the legacy comparison."""

import argparse
import hashlib
import subprocess
from pathlib import Path

import cv2
from review_sakuga import SHOTS, audio, decode, ssim

from astrally.direct.backends import save
from astrally.movie.project import sha256


def encode(path, rate, sound, images):
    args = [
        "ffmpeg",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pixel_format",
        "bgr24",
        "-video_size",
        "1280x720",
        "-framerate",
        str(rate),
        "-i",
        "-",
        "-i",
        str(sound),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-vf",
        "scale=out_color_matrix=bt709,format=yuv420p",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-c:v",
        "libx264",
        "-threads",
        "6",
        "-preset",
        "fast",
        "-crf",
        "15",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as process:
        for frame in images:
            if frame is None or frame.shape != (720, 1280, 3):
                raise ValueError("Incomplete shot")
            process.stdin.write(frame.tobytes())
        process.stdin.close()
        if process.wait():
            raise RuntimeError("Video encode failed")
    if not audio(path) or audio(path) != audio(sound):
        raise ValueError("Audio changed")


def frames(root, rate, mode):
    for start in SHOTS.values():
        folder = root / (f"direct-{start}" if mode == "3D" else f"shot-{rate}-{start}")
        for i in range(start * rate, start * rate + rate // 2):
            yield cv2.imread(str(folder / f"frame-{i:06d}.png"))


def main(clips, baseline, root):
    original = decode(clips / "original24.mp4", 24)
    report = {}
    for mode, rate in (("v3", 60), ("v3", 120), ("3D", 120)):
        sound = baseline / f"sakuga{rate}.mp4"
        path = root / ("3D.mp4" if mode == "3D" else f"v3-{rate}.mp4")
        encode(path, rate, sound, frames(root, rate, mode))
        images = decode(path, rate)
        for i, shot in enumerate(SHOTS):
            values = [
                ssim(original[i * 12 + j], images[i * rate // 2 + j * rate // 24])
                for j in range(12)
                if j * rate % 24 == 0
            ]
            report[f"{mode}-{shot}-{rate}"] = dict(
                ssim=values,
                minimum=min(values),
                passed=min(values) >= 0.95,
                movie=sha256(path),
                audio=hashlib.sha256(audio(path)).hexdigest(),
            )
    save(root / "scores.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["clips", "baseline", "root"]:
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    main(args.clips, args.baseline, args.root)
