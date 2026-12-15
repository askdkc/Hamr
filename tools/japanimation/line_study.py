"""MIT-licensed geometric line study. No production receipt or approval."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from astrally.direct.sakuga_render import Renderer
from astrally.movie.project import sha256


def frames(image, scale):
    w, h = image.size
    bind = np.array([[0.0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]])
    triangles = np.array([[0, 1, 2], [0, 2, 3]], np.int32)
    render = Renderer(
        image.size, SimpleNamespace(charts={}, face_charts=[]), triangles, None, "cpu"
    )
    pixels = np.asarray(image)
    layer = {"all": (pixels, (pixels[:, :, 3] > 0).astype(np.uint32))}
    for i in range(17):
        pose = bind * [scale, scale, 1] + [i / 16, 0, 0]
        yield render.draw(pose, bind, layer)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cel", type=Path)
    parser.add_argument("--scale", type=float, default=0.5)
    args = parser.parse_args()
    if not 0 < args.scale <= 1:
        parser.error("Use a scale in (0,1]")
    if args.cel:
        with Image.open(args.cel, formats=["PNG"]) as raw:
            image = raw.convert("RGBA")
    else:
        image = Image.new("RGBA", (64, 64))
        image.paste((235, 33, 65, 255), (17, 0, 18, 64))
    args.out.mkdir(parents=True, exist_ok=False)
    folder = args.out / "frames"
    folder.mkdir()
    rows = []
    for i, cel in enumerate(frames(image, args.scale)):
        path = folder / f"frame-{i:06d}.png"
        cel.save(path)
        rows.append(
            dict(
                frame=i,
                sha256=sha256(path),
                kind="study",
                alpha_mass=int(np.asarray(cel.getchannel("A")).sum()),
            )
        )
    report = dict(
        version="astrally.line-study/1",
        review="diagnostic",
        fps=24,
        start=0,
        endExclusive=len(rows),
        cuts=[],
        scale=args.scale,
        frames=rows,
        input_sha256=sha256(args.cel) if args.cel else None,
    )
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print([row["alpha_mass"] for row in rows])


if __name__ == "__main__":
    main()
