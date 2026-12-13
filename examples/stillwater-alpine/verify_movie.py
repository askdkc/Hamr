"""Decode the master and compare every frame to its Cycles PNG."""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

clip = "Crossing.mp4"


def read(cmd):
    return subprocess.check_output(cmd)


meta = json.loads(
    read(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_frames",
            "-show_entries",
            "frame=best_effort_timestamp_time:stream=width,height,nb_frames,duration,avg_frame_rate,color_space",
            "-of",
            "json",
            clip,
        ]
    )
)
st = meta["streams"][0]
assert len(meta["streams"]) == 1
assert (
    st["avg_frame_rate"] == "24/1"
    and st["width"] == 1440
    and st["height"] == 720
    and st["nb_frames"] == "48"
)
assert float(st["duration"]) == 2 and st["color_space"] == "bt709"
times = [float(f["best_effort_timestamp_time"]) for f in meta["frames"]]
assert len(times) == 48 and all(abs(t - i / 24) < 1e-6 for i, t in enumerate(times))
proc = subprocess.Popen(
    ["ffmpeg", "-v", "error", "-xerror", "-i", clip, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
    stdout=subprocess.PIPE,
)
prev = None
rows = []
digests = set()
for i in range(48):
    raw = proc.stdout.read(1440 * 720 * 3)
    digests.add(hashlib.sha256(raw).digest())
    a = np.frombuffer(raw, dtype=np.uint8).reshape(720, 1440, 3)
    src = np.asarray(Image.open(f"master/{i:03}.png").convert("RGB"))
    err = float(abs(a.astype(np.float32) - src).mean())
    assert err < 10 and a.std() > 10
    row = dict(frame=i + 1, time=times[i], mean_absolute_difference=err)
    if prev is not None:
        row["change"] = float(abs(a.astype(np.float32) - prev).mean())
        assert 0 < row["change"] < 30
    prev = a
    rows.append(row)
assert not proc.stdout.read() and not proc.wait() and len(digests) == 48
changes = [r["change"] for r in rows[1:]]
report = dict(
    stream=st,
    movie_sha256=hashlib.sha256(Path(clip).read_bytes()).hexdigest(),
    unique_frames=len(digests),
    frames=rows,
)
Path("movie_check.json").write_text(json.dumps(report, indent=2))
print(
    "Frame differences",
    min(changes),
    max(changes),
    "max mean compression error",
    max(r["mean_absolute_difference"] for r in rows),
)
