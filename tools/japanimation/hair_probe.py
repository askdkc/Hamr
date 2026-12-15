"""Counterfactuals on the same correspondence maps, isolated from SSIM selection."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from motion_study import keys_for
from study_material import unpack

from astrally.direct.backends import save
from astrally.direct.field_motion import FieldSession, colorize, fields
from astrally.movie.project import read_json


def inspect(args, session, shot, tick):
    keys, pins, ids, hair, _, _ = keys_for(args, shot, False)
    _, data = next(fields(session, keys, [tick]))
    a, b, c, m = data
    pigment = np.array(read_json(args.profiles / f"{shot}-paint.json")["hair_shadow"], np.uint8)
    old, owners = colorize(data, hair, pigment)
    restore, _ = colorize(data, hair, pigment, True)
    shared, _ = colorize((a, b, c, c), hair, pigment)
    support = (hair[owners] != 0) & (old[:, :, 3] > 10)
    grid = np.indices(owners.shape, np.float32)[::-1].transpose(1, 2, 0)

    def estimate(array):
        left, right, w = unpack(array)

        def sample(key, offset):
            return cv2.remap(
                key[0][:, :, 3],
                grid + offset,
                None,
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )

        return sample(a, left) * w + sample(b, right) * (1 - w)

    pa, ma = estimate(c), estimate(m)
    newly_exposed = support & (ma - pa > 48)
    edge = support & (old[:, :, 3] < 245)
    masked = cv2.cvtColor(old, cv2.COLOR_RGBA2mRGBA)
    roundtrip = cv2.cvtColor(masked, cv2.COLOR_mRGBA2RGBA)
    actual = cv2.cvtColor(roundtrip, cv2.COLOR_RGBA2mRGBA)
    y = cv2.cvtColor(old, cv2.COLOR_RGBA2GRAY)
    after = cv2.cvtColor(restore, cv2.COLOR_RGBA2GRAY)
    with np.load(args.root / "mixed" / f"v4120-{shot}" / f"layers-{tick}.npz") as layers:
        visible = layers["clump"] > 0
        original = cv2.imread(
            str(args.root / "mixed" / f"v4120-{shot}" / "frames" / f"frame-{tick:06d}.png"), -1
        )
        base = layers["base"].astype(np.int16)
        rgb = base + layers["shadow"] + layers["highlight"] + layers["ink"]
        np.testing.assert_array_equal(rgb[visible], original[:, :, 2::-1][visible])
        np.testing.assert_array_equal(layers["coverage"][visible], original[:, :, 3][visible])
    pins.verify()
    return dict(
        tick=tick,
        visible_hair=int(support.sum()),
        edge_count=int(edge.sum()),
        premult_roundtrip_max=int(cv2.absdiff(actual, masked)[edge].max()),
        transparent_rgb_leaks=int(
            (np.any(masked[:, :, :3] > 0, axis=2) & (masked[:, :, 3] == 0)).sum()
        ),
        strong_disagreement=int(newly_exposed.sum()),
        revealed_luma_gain=float((after.astype(float) - y)[newly_exposed].mean())
        if newly_exposed.any()
        else None,
        shared_coverage_mae=float(cv2.absdiff(old[:, :, 3], shared[:, :, 3])[support].mean()),
        stored_channels_recompose=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "stage", "rigs", "profiles", "library", "model"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    session = FieldSession(args.library, args.model)
    try:
        save(
            args.root / "hair.json",
            {
                s: inspect(args, session, s, t)
                for s, t in [("run", 2895), ("line", 2412), ("action", 1218)]
            },
        )
    finally:
        session.close()
