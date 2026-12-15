"""Time only the raw-frame pipe and hardware encoder, after loading the diagnostics."""

import argparse
import subprocess
from pathlib import Path
from time import perf_counter

import cv2
from stream_study import verify

from astrally.direct.backends import save


def measure(root):
    images = [
        cv2.imread(str(root / "mixed" / "shot-60-24" / f"frame-{t:06d}.png"))
        for t in range(1440, 1470)
    ]
    if any(im is None or im.shape != (720, 1280, 3) for im in images):
        raise ValueError("Missing composite")
    payload = b"".join(im.tobytes() for im in images)
    folder = root / "encoder"
    folder.mkdir()
    times = []
    for i in range(6):
        target = folder / f"pass-{i}.mp4"
        start = perf_counter()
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
                "1280x720",
                "-framerate",
                "60",
                "-i",
                "-",
                "-an",
                "-c:v",
                "h264_videotoolbox",
                "-allow_sw",
                "0",
                "-b:v",
                "24M",
                "-bf",
                "0",
                target,
            ],
            input=payload,
            check=True,
            timeout=90,
        )
        wall = perf_counter() - start
        digest = verify(target, 30, 60)
        if i:
            times.append(dict(wall_s=wall, sha256=digest))
    save(
        folder / "results.json",
        dict(
            runs=times,
            warmup=1,
            median_s=sorted(r["wall_s"] for r in times)[2],
            includes="ffmpeg startup, raw pipe, pixel conversion, VideoToolbox and MP4 close",
            audio=False,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    measure(parser.parse_args().study)
