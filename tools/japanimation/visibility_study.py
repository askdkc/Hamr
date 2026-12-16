"""Test semantic visibility events on a fresh take without changing the scored trials."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from motion_study import keys_for, pose_space, save_image
from study_material import Paint, combined, geometry

from astrally.direct.backends import save
from astrally.direct.field_motion import FieldSession, fields
from astrally.direct.fields import Fields, Mesh
from astrally.movie.project import read_json, sha256


def keep_visible(current, proposed, idx, visible):
    """Use a reprojected source only when the complete tracked material is lost."""
    rgb, labels = current
    other, owners = proposed
    if visible and not np.any(labels == idx):
        use = owners == idx
        rgb[use] = other[use]
        labels[use] = owners[use]
    if not visible and np.any(labels == idx):
        raise ValueError("Hidden chart still visible")
    return int(np.count_nonzero(labels == idx))


def connected_transport(current, proposed, idx, neighbour, remaining):
    """Transport coverage with its adjacent chart for the entire visibility span."""
    image, labels = current
    other, owners = proposed
    # Match the nearest visible forearm on each scanline, preserving
    # the source width rather than exposing a floating strip of pigment.
    target = labels == neighbour
    base = (owners == neighbour) | (owners == idx)
    valid = target.any(axis=1) & base.any(axis=1)
    if not valid.any():
        return int(np.count_nonzero(labels == idx))
    left0 = base.argmax(axis=1)
    left1 = target.argmax(axis=1)
    right0 = base.shape[1] - 1 - base[:, ::-1].argmax(axis=1)
    right1 = base.shape[1] - 1 - target[:, ::-1].argmax(axis=1)
    row, col = np.nonzero((owners == idx) & valid[:, None])
    if not len(row):
        return int(np.count_nonzero(labels == idx))
    right = col * 2 > left0[row] + right0[row]
    delta = np.where(right, right1[row] - right0[row], left1[row] - left0[row])
    x = np.clip(col + delta, 0, base.shape[1] - 1)
    use = target[row, x] & (other[row, col, 3] > 0)
    row, col, x = row[use], col[use], x[use]
    # Preserve only visible contributions within the actual silhouette.
    # The departing chart recedes toward the edge; do not force a pixel count.
    if len(row):
        lo, hi = row.min(), row.max()
        phase = np.clip((row - lo + 1) / max(1, hi - lo + 1) - (1 - remaining), 0, 1)
        alpha = np.minimum(1, phase * 8) * other[row, col, 3] / 255
        image[row, x, :3] = np.rint(
            (1 - alpha[:, None]) * image[row, x, :3] + alpha[:, None] * other[row, col, :3]
        )
        keep = alpha > 0.5
        labels[row[keep], x[keep]] = idx
    return int((labels == idx).sum())


def run(args, session):
    graph = read_json(args.baseline / "v4120-run/strokes.json")
    keys, pins, ids, hair, rows, master = keys_for(args, "run", False)
    if ids != graph["components"]:
        raise ValueError("Changed part binding")
    root = args.study
    mesh = Mesh(root / "rigs/run")
    raster = Fields(mesh)
    drivers = json.loads((mesh.folder / "drivers.json").read_text())
    paint = Paint(root / "study.dylib", hair)
    output = root / ("connected" if args.connected else "visibility")
    output.mkdir()
    samples = []
    for a, b, span in zip(keys[:-1], keys[1:], graph["events"], strict=True):
        events = {name: e for name, e in span["parts"].items() if e["event"] != "persist"}
        if not events:
            continue
        ticks = range(a.tick + 1, b.tick)
        for t, batch in fields(session, [a, b], ticks):
            g = geometry(raster, a.tick, b.tick, t)
            u = (t - a.tick) / (b.tick - a.tick)

            def draw(maps, a=a, b=b, t=t, u=u):
                maps, _ = pose_space(
                    maps,
                    rows[t]["characters"][master.character]["drawing_px"],
                    drivers[t - mesh.start][".L"]["channels"],
                    4 * u * (1 - u),
                )
                return paint.render(a, b, *maps)[:2]

            dense = draw(combined(g, batch[2]))
            projected = draw(g[:3])
            for name, e in events.items():
                active = (t < e["tick"]) == (e["event"] == "hide")
                idx = ids[name]
                before = int((dense[1] == idx).sum())
                if args.connected:
                    if name != "hand_l" or e["event"] != "hide":
                        raise ValueError("This probe requires an exiting hand paired to a forearm")
                    after = connected_transport(
                        dense, projected, idx, ids["forearm_l"], 1 - u if active else 0
                    )
                else:
                    after = keep_visible(dense, projected, idx, active)
                original = cv2.imread(
                    str(root / "mixed/v4120-run/frames" / f"frame-{t:06d}.png"), -1
                )
                changed = int(np.count_nonzero(dense[0][:, :, 3] != original[:, :, 3]))
                samples.append(
                    dict(
                        tick=t,
                        material=name,
                        before=before,
                        after=after,
                        expected=active,
                        changed_coverage=changed,
                    )
                )
            save_image(output / "frames", t, dense[0])
    pins.verify()
    mesh.verify()
    save(
        output / "audit.json",
        dict(
            records=samples,
            source=sha256(args.baseline / "v4120-run/strokes.json"),
            before_failures=sum(bool(x["before"]) != x["expected"] for x in samples),
            after_failures=sum(bool(x["after"]) != x["expected"] for x in samples),
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("study", "stage", "rigs", "baseline", "model", "library"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--connected", action="store_true")
    args = parser.parse_args()
    session = FieldSession(args.library, args.model)
    try:
        run(args, session)
    finally:
        session.close()
