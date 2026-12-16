"""Make fresh endpoint-only inputs for full and withheld-key comparisons."""

import argparse
import shutil
from pathlib import Path

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256

SHOTS = {"action": [240, 246, 252], "line": [477, 486, 492], "run": [576, 581, 586, 591]}
EXTRA = {
    "camera": [180, 186, 192],
    "wind": [276, 282, 288],
    "confess": [384, 390, 396],
    "tear": [438, 444, 450],
}


def stage(art, root):
    for shot, numbers in (SHOTS | EXTRA).items():
        origin = art / "cels" / shot
        guide = read_json(origin / "character.json")
        available = {k["frame"]: k for k in guide["ideals"]}
        for n in numbers:
            key = available[n]
            if not key["approved_by"] or key["sha256"] != sha256(origin / key["path"]):
                raise ValueError("Unpinned key")
        for test in ("full", "hold"):
            if test == "full" and shot not in SHOTS:
                continue
            folder = root / "inputs" / test / shot
            folder.mkdir(parents=True)
            subset = numbers if test == "full" else numbers[:3:2]
            for frame in subset:
                src = origin / available[frame]["path"]
                shutil.copyfile(src, folder / src.name)
            save(
                folder / "character.json",
                dict(character=guide["character"], ideals=[available[n] for n in subset]),
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("art", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    stage(args.art, args.out)
