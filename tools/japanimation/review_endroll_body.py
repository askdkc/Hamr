"""Inspect the saved Blender study against all registered views without retiming or masking."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256


def inspect(folder, sources):
    rows = []
    report = {}
    for name in ("akari", "nagi", "ritsu"):
        row = []
        scores = {}
        views = read_json(sources / name / "views.json")
        model = read_json(folder / (name + ".json"))
        if sha256(folder / (name + ".blend")) != model["sha256"]:
            raise ValueError("Saved model changed")
        for view in [
            "front",
            "front_right",
            "right",
            "back_right",
            "back",
            "back_left",
            "left",
            "front_left",
        ]:
            png = folder / (name + "-" + view + ".png")
            original = sources / name / (view + ".png")
            if sha256(original) != views["registration"][view]["sha256"]:
                raise ValueError("Registration changed")
            rgb = cv2.imread(str(png), -1)
            ref = cv2.imread(str(original), -1)
            if rgb is None or ref is None or rgb.shape != ref.shape or rgb.shape != (740, 360, 4):
                raise ValueError("Incomplete view")
            first = rgb[:, :, 3] > 127
            second = ref[:, :, 3] > 127
            score = float((first & second).sum() / (first | second).sum())
            scores[view] = dict(iou=score, sha256=sha256(png), passed=score >= 0.95)
            rgb[~first] = [245, 245, 245, 255]
            row.append(
                cv2.resize(rgb[35:715, 32:328, :3], (185, 425), interpolation=cv2.INTER_AREA)
            )
        rows.append(np.hstack(row))
        unseen = sum(len(v["inferred"]) for v in model["parts"].values())
        total = sum(v["faces"] for v in model["parts"].values())
        report[name] = dict(views=scores, unseen=unseen, total=total, review="pending")
        print(name, [round(v["iou"], 4) for v in scores.values()], unseen, total)
    if not cv2.imwrite(str(folder / "inspection.png"), np.vstack(rows)):
        raise OSError("Cannot write inspection sheet")
    save(folder / "fit.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("sources", type=Path)
    args = parser.parse_args()
    inspect(args.folder, args.sources)
