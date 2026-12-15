"""Derive editable review masters from the ten pinned Endroll layer sets."""

import argparse
import os
from pathlib import Path

import numpy as np

from astrally.direct.backends import save
from astrally.direct.rife import _png
from astrally.movie.project import read_json, sha256

SHOTS = {"action": 240, "line": 480, "run": 576}


def outline(folder, layer, axis=None, facial=False):
    # Directional support points on the actual mask. These are provisional
    # stroke correspondences, to be reviewed in the exported JSON.
    values = np.asarray(_png(folder / layer["path"]))
    y, x = np.nonzero(values[:, :, 3] >= 128)
    points = np.column_stack([x, y]) + 0.5 + layer["xy"]
    if axis is not None:
        start, end = axis
        vec = end - start
        along = (points - start) @ vec / (vec @ vec)
        lateral = (points - start) @ np.array([-vec[1], vec[0]]) / np.linalg.norm(vec)
        # Keep the same station along each bone even when the hand rotates.
        pairs = []
        for t in [0.24, 0.42, 0.6, 0.78]:
            valid = np.nonzero(abs(along - t) < 0.04)[0]
            if not len(valid):
                valid = np.argsort(abs(along - t))[:8]
            stripe = valid[np.argsort(lateral[valid])]
            pairs.append(points[stripe[[0, -1]]])
        return np.vstack([np.array(pairs)[:, 0], np.array(pairs)[::-1, 1]]).tolist()
    if facial and layer["name"].startswith(("eye", "iris", "mouth", "lashes", "brow", "lid")):
        # Parametrise upper and lower contours in consistent left-to-right order.
        pairs = []
        for frac in [0.06, 0.2, 0.4, 0.6, 0.8, 0.94]:
            u = x.min() + frac * np.ptp(x)
            at = np.nonzero(abs(x - u) <= max(1.5, 0.03 * np.ptp(x)))[0]
            if not len(at):
                at = np.argsort(abs(x - u))[:4]
            pairs.append(points[at[[y[at].argmin(), y[at].argmax()]]])
        return np.vstack([np.array(pairs)[:, 0], np.array(pairs)[::-1, 1]]).tolist()
    angles = np.arange(8) * np.pi / 4
    axes = np.stack([np.cos(angles), np.sin(angles)])
    support = points @ axes
    return [points[col >= col.max() - 1].mean(axis=0).tolist() for col in support.T]


def build(root, shot, bodies=None):
    mesh = read_json(root / f"{shot}-mesh.json")
    world = root / f"bound120-{shot}" / "report.json"
    poses = {
        r["tick_120"]: next(iter(r["characters"].values()))["drawing_px"]
        for r in read_json(world)["frames"]
    }
    drawings = []
    strokes = {}
    controls = {
        "mouth": 5,
        "eye": 7,
        "eye_l": 7,
        "eye_r": 7,
        "iris_l": 3,
        "iris_r": 3,
        "iris": 3,
        "hand": 4,
        "forearm": 2,
        "sleeve_r": 2,
        "upper_arm": 2,
    }
    if bodies:
        controls.update(
            mouth=35,
            eye=16,
            eye_l=16,
            eye_r=16,
            iris=13,
            iris_l=13,
            iris_r=13,
            hair_left=1,
            hair_right=1,
            fringe=1,
            curl=1,
            curl_l=1,
            lid_l=5,
            lid_r=5,
            lid=5,
            lashes_l=7,
            lashes_r=7,
            lashes=7,
            brow_l=4,
            brow_r=4,
            brow=4,
            hand=7,
        )
    all_parts = set()
    for i, f in enumerate(mesh["keys"]):
        folder = root / "assets" / (shot if not i else f"{shot}-{f}")
        meta = read_json(folder / "report.json")
        contours = {}
        for layer in meta["layers"]:
            name = layer["name"]
            all_parts.add(name)
            if name in controls:
                strokes[name] = dict(part=name, weight=controls[name])
                anchors = {
                    "upper_arm": ("r_sleeve", "elbow"),
                    "forearm": ("elbow", "wrist"),
                    "hand": ("wrist", "fist"),
                    "sleeve_r": ("shoulder", "r_sleeve"),
                }
                axis = None
                if bodies and shot == "run" and name in anchors:
                    axis = np.array([poses[f * 5][j] for j in anchors[name]])
                contours[name] = outline(folder, layer, axis, facial=bool(bodies))
        absent = ["hand_l"] if shot == "run" and f >= 586 else []
        drawings.append(
            dict(
                frame=f,
                parts=str(folder),
                sha256=sha256(folder / "report.json"),
                contours=contours,
                absent=absent,
            )
        )
    run = shot == "run"
    follow = {}
    for particle, control, anchor, weight in [
        ("tip_a", "curl_l" if run else "hair_l", "tie" if run else "crown", 0.45),
        ("tip_b", "curl" if run else "hair_r", "tie" if run else "crown", 0.45),
        ("fold", "waist" if run else "shirt", "neck", 0.4),
    ]:
        follow[control] = dict(particle=particle, root=anchor, weight=weight)
    fixed = [name for name in mesh["joints"] if name.startswith("edge")]
    limbs = []
    if run:
        limbs.append(
            dict(
                chain=["r_sleeve", "elbow", "wrist", "fist"],
                parts=["upper_arm", "forearm", "hand"],
                blend_px=24,
                select_by_angle=bool(bodies),
            )
        )
    body = None
    if bodies:
        sections = bodies / meta["character"] / "sections.json"
        owner = {}
        for name in sorted(all_parts):
            if name.startswith(("hair", "fringe", "curl", "tail", "clip")):
                part = {"curl": "tail0", "curl_l": "tail2", "tail_root": "tail1"}.get(name, "hair")
            elif name.startswith(("sleeve", "hand", "arm", "forearm", "upper_arm")):
                side = ".R" if name.endswith("_l") else ".L"
                part = (
                    "sleeve"
                    if name.startswith("sleeve")
                    else "palm"
                    if name.startswith("hand")
                    else "arm"
                ) + side
            elif name in ("shirt", "button", "undershirt", "denim"):
                part = "torso"
            else:
                part = "neck" if name == "neck" else "head"
            owner[name] = part
        # Calibrated from the apparent head height in the three shot keys.
        body = dict(
            path=str(sections.resolve()),
            sha256=sha256(sections),
            surfaces=owner,
            scale={"action": 5.4, "line": 6.2, "run": 3.1}[shot],
        )
    return dict(
        body=body,
        character=meta["character"],
        world_sha256=sha256(world),
        start=SHOTS[shot],
        endExclusive=SHOTS[shot] + 12,
        material_pitch=12,
        limbs=limbs,
        joints=mesh["joints"],
        faces=mesh["faces"],
        drawings=drawings,
        follow=follow,
        fixed=fixed,
        strokes=strokes,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--bodies", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    for shot in SHOTS:
        master = build(args.review.resolve(), shot, args.bodies)
        if master["body"]:
            master["body"]["path"] = os.path.relpath(master["body"]["path"], args.out)
        save(args.out / f"{shot}.json", master)
