"""Out-of-sample motion diagnostics on saved Blender evaluations."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.backends import save
from astrally.direct.fields import Fields, Mesh


def test_orbit(root, out):
    out.mkdir(parents=True, exist_ok=False)
    actors = ["akari", "nagi", "ritsu"]
    meshes = [Mesh(root / actor) for actor in actors]
    fields = [Fields(m) for m in meshes]
    rows = []
    last = None
    for t in range(61):
        items = []
        metadata = {}
        for i, (actor, mesh, raster) in enumerate(zip(actors, meshes, fields, strict=True)):
            pose = mesh.at(t)
            frames = raster.raster(t)
            depth = frames[0][:, :, 2].copy()
            ids = frames[1]
            # The figures cross at different depths. Never infer depth from RGB.
            offset = round((i - 1) * 257 * np.cos(t * np.pi / 60))
            depth[ids == 0] = np.inf
            depth += 0.27 * i
            image = cv2.imread(str(root / actor / "direct" / f"{t:06d}.png"), -1)
            shift = np.array([[1.0, 0, offset], [0, 1.0, 0]])
            moved = cv2.warpAffine(image, shift, (832, 832))
            z = cv2.warpAffine(
                depth, shift, (832, 832), flags=cv2.INTER_NEAREST, borderValue=float("inf")
            )
            items.append((moved, z))

            def center(name, mesh=mesh, pose=pose):
                return pose[mesh.indices[name]].mean(axis=0)

            fingers = [f"{digit}.L" for digit in ("thumb", "index", "middle", "ring", "little")]
            count = {name: int((ids == mesh.ids[name]).sum()) for name in fingers}
            head_id = mesh.ids["head"]
            hair_ids = [k for name, k in mesh.ids.items() if name.startswith(("hair", "tail"))]
            mask = np.isin(ids, hair_ids)
            head = pose[mesh.indices["head"]]
            x, y = np.rint(head[:, :2]).astype(int).T
            ok = (x >= 0) & (x < 832) & (y >= 0) & (y < 832)
            hidden = mask[y[ok], x[ok]] & (depth[y[ok], x[ok]] - 0.27 * i < head[ok, 2])
            metadata[actor] = dict(
                hand_px=count,
                projected_head_vertices_behind_hair=int(hidden.sum()),
                face_pixels=int((ids == head_id).sum()),
                hair_px=int(mask.sum()),
                finger_to_palm_px=[
                    float(np.linalg.norm((center(n) - center("palm.L"))[:2])) for n in fingers
                ],
                luma=float(cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)[image[:, :, 3] > 127].mean()),
            )
        layers = np.stack([z for _, z in items])
        who = layers.argmin(axis=0)
        cover = np.isfinite(layers)
        canvas = np.full((832, 832, 3), (224, 216, 201), np.uint8)
        owners = np.zeros(who.shape, np.uint8)
        for i, (image, _z) in enumerate(items):
            choose = (who == i) & cover[i]
            owners[choose] = i + 1
            canvas[choose] = image[choose, :3]
        if not cv2.imwrite(str(out / f"{t:06d}.png"), canvas):
            raise OSError("Stress output failed")
        rows.append(
            dict(
                tick=t,
                degrees=t * 6,
                actors=metadata,
                overlap_pixels=int((cover.sum(axis=0) > 1).sum()),
                ownership_changes=0
                if last is None
                else int(((owners != last) & (owners != 0) & (last != 0)).sum()),
            )
        )
        last = owners
    if max(r["overlap_pixels"] for r in rows) < 100 or not any(
        r["ownership_changes"] for r in rows
    ):
        raise ValueError("Overlap or disocclusion was not exercised")
    save(out / "stress.json", dict(samples=rows, review="pending"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("geometry", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    test_orbit(args.geometry, args.out)
