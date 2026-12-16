"""Summarize matched Cycles outputs and preserve the largest discrepancies for inspection."""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def report(folder, log, out):
    records = []
    frames = (1, 19, 58, 94, 142, 205)
    text = log.read_text()
    traces = [line for line in text.splitlines() if "Path tracing on:" in line]
    if (
        sum("[METAL_" in line for line in traces) != 60
        or sum("[CPU]" in line for line in traces) != 60
    ):
        raise ValueError("Expected 60 CPU and 60 Metal traces")
    for k in range(1, 11):
        key = f"J{k:02d}"
        device = json.loads((folder / (key + ".json")).read_text())
        for f in frames:
            pair = [
                np.array(Image.open(folder / f"{key}-{f}-{engine}.png").convert("RGB"), dtype=int)
                for engine in ["CPU", "GPU"]
            ]
            delta = abs(pair[0] - pair[1])
            y, x, _ = np.unravel_index(np.argmax(delta), delta.shape)
            records.append(
                dict(
                    id=key,
                    frame=f,
                    mean_absolute_error=float(delta.mean()),
                    max_delta=int(delta.max()),
                    pixels_over_10=int((delta.max(2) > 10).sum()),
                    peak=[int(x), int(y)],
                )
            )
    worst = max(records, key=lambda r: r["mean_absolute_error"])
    result = dict(
        **device,
        traces={"CPU": 60, "Metal": 60},
        channel_range=[0, 255],
        worst=worst,
        pairs=records,
    )
    (out / "metal.json").write_text(json.dumps(result, indent=2) + "\n")
    sheet = Image.new("RGB", (384 * 3, 384 * 3))
    for i, item in enumerate(sorted(records, key=lambda r: -r["mean_absolute_error"])[:3]):
        a, b = [
            Image.open(folder / f"{item['id']}-{item['frame']}-{engine}.png").convert("RGB")
            for engine in ["CPU", "GPU"]
        ]
        diff = np.minimum(255, abs(np.array(a, dtype=int) - np.array(b, dtype=int)) * 12)
        for j, picture in enumerate([a, b, Image.fromarray(diff.astype("uint8"))]):
            sheet.paste(picture, (384 * j, 384 * i))
    sheet.save(out / "metal.png")
    print(worst)


if __name__ == "__main__":
    report(*map(Path, sys.argv[1:]))
