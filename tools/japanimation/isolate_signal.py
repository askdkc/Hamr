"""Withhold an interior pinned cel. Never feed the reference RGB into either material."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from astrally.direct import continuous as v3
from astrally.direct.curves3 import correspond
from astrally.movie.project import read_json, sha256


def regions(ids):
    # Exact polygonization at pixel centres, including islands and holes.
    result = np.zeros_like(ids, dtype=np.int32)
    for i in np.unique(ids[ids != 0]):
        paths, _ = cv2.findContours(
            (ids == i).astype("uint8"), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
        )
        cv2.fillPoly(result, paths, int(i))
    np.testing.assert_array_equal(result, ids)
    return result


def score(image, labels, ref, truth):
    def premult(a):
        return a[:, :, :3].astype(np.float32) * (a[:, :, 3:4] / 255.0)

    roi = (truth != 0) | (labels != 0)
    return dict(
        rgb_mae=float(np.abs(premult(image) - premult(ref))[roi].mean()),
        owner_error_px=int((labels != truth).sum()),
        silhouette_xor_px=int(((labels == 0) != (truth == 0)).sum()),
    )


def run(args):
    mesh = v3.Mesh(args.geometry)
    plan = read_json(args.recipe)
    if len(plan["drawings"]) != 3:
        raise ValueError("Expected three keys")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        full = v3.Drawing(args, mesh, folder)
        middle = full.keys[1]
        ref, truth = middle.textures["all"]
        vector = regions(truth)
        tick = middle.tick
        plan["drawings"].pop(1)
        plan["body"]["path"] = str((args.recipe.parent / plan["body"]["path"]).resolve())
        for k in plan["drawings"]:
            if not Path(k["parts"]).is_absolute():
                k["parts"] = str((args.recipe.parent / k["parts"]).resolve())
        path = folder / "two.json"
        v3.save(path, plan)
        # Keep the original resource root for relative artwork pins.
        original = v3._prepare

        def prepare(master, faces, rows, clock, size, root, pins, renderer):
            return original(master, faces, rows, clock, size, args.recipe.parent, pins, renderer)

        out = folder / "two"
        out.mkdir()
        with patch.object(v3, "_prepare", prepare):
            draw = v3.Drawing(argparse.Namespace(**(vars(args) | dict(recipe=path))), mesh, out)
        assert draw.ids == full.ids and tick not in draw.ticks
        results = {}
        select = v3.composite
        for case in ("A", "B", "C", "D", "E", "F"):

            def inject(curves, tracks, t, case=case):
                for sid, p in curves.items():
                    if case in "BF" and "/guide_" in sid:
                        p[:] = full.strokes[sid].samples[t]
                    if case in "CF" and sid.endswith("/boundary"):
                        # Orient the midpoint loop through the withheld contour.
                        # Reindex only the end correspondence. Do not replace the target.
                        a, b = draw.ticks
                        s = draw.strokes[sid]
                        via = correspond(full.strokes[sid].samples[t], s.samples[b])
                        idx = np.linalg.norm(via[:, None] - s.samples[b], axis=2).argmin(axis=1)
                        if len(set(idx)) == len(idx):
                            p[:] = 0.5 * (s.anchors[a].at(mesh, t) + s.anchors[b].at(mesh, t)[idx])

            def compose(first, second, choice, hidden, case=case):
                color, labels = select(first, second, choice, hidden)
                for source, ids in (first[:2], second[:2]):
                    if case in "DF":
                        keep = (vector != 0) & (vector != labels) & (vector == ids)
                        color[keep], labels[keep] = source[keep], ids[keep]
                    if case in "EF":
                        reveal = (truth != 0) & (labels == 0) & (ids != 0)
                        color[reveal], labels[reveal] = source[reveal], ids[reveal]
                        color[truth == 0], labels[truth == 0] = 0, 0
                return color, labels

            with patch.object(v3, "apply_edits", inject), patch.object(v3, "composite", compose):
                image, labels, row = draw.paint(tick)
            results[case] = score(image, labels, ref, truth) | dict(missing=row["missing"])
        full.pins.verify()
        draw.pins.verify()
        mesh.verify()
        return dict(
            tick=tick,
            source=sha256(args.recipe),
            keys=draw.ticks,
            scope=(
                "Single cel diagnostic. B pinned guides, C inferred cyclic phase via middle, "
                "D exact visible region polygons, E binary foreground support. F combined. "
                "No verified interval or manual correspondences."
            ),
            results=results,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recipe", "geometry", "world"):
        parser.add_argument(name, type=Path)
    parser.set_defaults(native=120, events=None)
    print(json.dumps(run(parser.parse_args()), indent=2))
