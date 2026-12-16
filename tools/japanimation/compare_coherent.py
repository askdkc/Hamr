"""Measure the legacy Endroll comparison on decoded 60 and 120 Hz preview composites."""

import argparse
from pathlib import Path

import cv2
from v3_compare import SHOTS, decode, encode, frames, ssim

from astrally.direct.backends import save


def compare(original, baseline, root):
    ref = decode(original, 24)
    scores = {}
    for rate in (60, 120):
        path = root / f"preview-{rate}.mp4"
        encode(path, rate, baseline / f"sakuga{rate}.mp4", frames(root, rate, "v4"))
        images = decode(path, rate)
        if len(images) != 3 * rate // 2:
            raise ValueError("Incomplete composite")
        for i, shot in enumerate(SHOTS):
            values = {
                j: ssim(ref[i * 12 + j], images[i * rate // 2 + j * rate // 24])
                for j in range(12)
                if j * rate % 24 == 0
            }
            worst = min(values, key=values.get)
            scores[f"{shot}-{rate}"] = dict(
                minimum=values[worst], passed=values[worst] >= 0.95, ssim=values
            )
            a, b = ref[i * 12 + worst], images[i * rate // 2 + worst * rate // 24]
            montage = cv2.resize(
                cv2.hconcat([a, b, cv2.absdiff(a, b)]), (1440, 270), interpolation=cv2.INTER_AREA
            )
            if not cv2.imwrite(str(root / f"{shot}-{rate}-worst.jpg"), montage):
                raise OSError("Could not save comparison")
    save(root / "legacy.json", scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("original", "baseline", "root"):
        parser.add_argument(key, type=Path)
    options = parser.parse_args()
    compare(options.original, options.baseline, options.root)
