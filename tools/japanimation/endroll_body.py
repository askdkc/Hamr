"""Recover the eight full poses per study and measure registered, opposing rays."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.backends import save
from astrally.movie.project import sha256
from astrally.production.board import checked
from astrally.production.preflight import _compare_pair
from astrally.production.volume import View

VIEWS = ["front", "front_right", "right", "back_right", "back", "back_left", "left", "front_left"]
CAST = {"akari": (0, 630), "nagi": (1, 655), "ritsu": (2, 693)}


def silhouettes(path, height):
    art = cv2.imread(str(path))[:height]
    n, labels, stats, _ = cv2.connectedComponentsWithStats((art.min(2) < 234).astype(np.uint8))
    ids = sorted((k for k in range(1, n) if stats[k, 4] > 15000), key=lambda k: stats[k, 0])
    if len(ids) != 8:
        raise ValueError("Expected eight separate full silhouettes")
    return [(art, labels == k, stats[k, :4]) for k in ids]


def register(art, mask, box):
    x, y, w, h = map(int, box)
    # Register torso, not the centre of the bounding box (a ponytail or
    # extended wrist can move that centre by several centimetres).
    mid = np.median(
        [np.median(np.flatnonzero(row)) for row in mask[y + int(0.38 * h) : y + int(0.5 * h)]]
    )
    scale = 620 / h
    mat = np.array([[scale, 0, 180 - scale * mid], [0, scale, 60 - scale * y]])
    image = cv2.warpAffine(art, mat, (360, 740), borderValue=(255, 255, 255))
    alpha = cv2.warpAffine(mask.astype(np.uint8), mat, (360, 740), flags=cv2.INTER_NEAREST)
    # Fill enclosed white paper in shoes and specular details only.
    outer = alpha.copy()
    cv2.floodFill(outer, None, (0, 0), 2)
    n, holes, stats, _ = cv2.connectedComponentsWithStats((outer == 0).astype(np.uint8))
    for i in range(1, n):
        if stats[i, 4] <= 64:
            alpha[holes == i] = 1
    return image, alpha, mat


def prepare(root, output):
    lock = root / "board.lock.json"
    state = checked(lock)
    if set(state.board.cast) != set(CAST):
        raise ValueError("Endroll cast mismatch")
    output.mkdir(parents=True, exist_ok=False)
    for name, (index, height) in CAST.items():
        folder = output / name
        folder.mkdir()
        source = root / "art" / f"study{index}.png"
        pin = sha256(source)
        cells = silhouettes(source, height)
        order = [0, 1, 6, 5, 4, 3, 2, 7] if name == "nagi" else list(range(8))
        masks = []
        registration = {}
        for label, cell in zip(VIEWS, order, strict=True):
            image, alpha, mat = register(*cells[cell])
            masks.append(alpha.astype(float))
            path = folder / f"{label}.png"
            if not cv2.imwrite(str(path), np.dstack((image, 255 * alpha))):
                raise OSError(path)
            registration[label] = dict(
                affine=mat.tolist(), box=cells[cell][2].tolist(), sha256=sha256(path)
            )
        rows = []
        for k in range(4):
            info = _compare_pair(
                View(azimuth=k * 45.0),
                View(azimuth=k * 45.0 + 180.0),
                masks[k],
                masks[k + 4],
                0.95,
                folder / f"pair-{k}.png",
            )
            rows.append(dict(pair=[VIEWS[k], VIEWS[k + 4]], **info))
        if sha256(source) != pin:
            raise ValueError("Changed study during registration")
        save(
            folder / "views.json",
            dict(
                character=name,
                source=str(source),
                source_sha256=pin,
                board_sha256=sha256(lock),
                registration=registration,
                pairs=rows,
                review="pending",
                art_approved=False,
            ),
        )
        print(name, [round(r["weaker_iou_upper_bound"], 3) for r in rows])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.original, args.output)
