"""Inspect every saved test render and report section and contact measurements."""

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.backends import save


def review(root):
    rows = []
    results = {}
    for name in ["akari", "nagi", "ritsu"]:
        p = root / name
        motion = json.loads((p / "motion.json").read_text())
        with np.load(p / "sections.npz") as arrays:
            metric = {
                k: dict(
                    median_wrist_mm2=float(np.median(v[:, :, -1]) * 1e6),
                    min_area_mm2=float(v.min() * 1e6),
                    mean_cv=float(np.mean(v.std(axis=0) / v.mean(axis=0))),
                )
                for k, v in arrays.items()
            }
        poses = np.array([s["pose"] for s in motion["samples"]])
        results[name] = dict(
            min_pose=poses.min(axis=0).tolist(),
            max_pose=poses.max(axis=0).tolist(),
            sections=metric,
            max_contact_m=max(r["max_after_m"] for side in motion["contacts"] for r in side),
        )
        images = []
        for i in range(1, 13):
            im = cv2.imread(str(p / f"{i:03d}.png"), -1)
            if im.shape != (416, 416, 4) or im[:, :, 3].max() == 0:
                raise ValueError("Invalid challenge frame")
            a = im[:, :, 3:] / 255
            images.append(np.rint(im[:, :, :3] * a + (1 - a) * [147, 136, 117]).astype(np.uint8))
        rows.append(images)
    frames = [cv2.hconcat(x) for x in zip(*rows, strict=True)]
    if not cv2.imwrite(str(root / "sheet.jpg"), cv2.vconcat([frames[i] for i in (0, 5, 11)])):
        raise OSError("Contact sheet")
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-n",
            "-f",
            "rawvideo",
            "-pixel_format",
            "bgr24",
            "-video_size",
            "1248x416",
            "-framerate",
            "24",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "15",
            str(root / "challenge.mp4"),
        ],
        input=b"".join(f.tobytes() for f in frames),
        check=True,
    )
    save(root / "results.json", results)


if __name__ == "__main__":
    review(Path(sys.argv[1]))
