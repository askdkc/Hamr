"""Source-coordinate eyelid and lash traces. Never complete hidden anatomy."""

from __future__ import annotations

import json
from importlib.resources import files

import numpy as np


def records():
    return json.loads(
        files("astrally.production").joinpath("data/eye-traces-v1.json").read_bytes()
    )["records"]


def template(raw):
    up, low = (np.asarray(raw[key], float) for key in ("upper", "lower"))
    if len(up) < 5 or len(low) < 5 or not np.array_equal(up[[0, -1]], low[[0, -1]]):
        raise ValueError("trace requires shared corners and at least five points per lid")
    medial, temporal = up[0], up[-1]
    width = abs(temporal[0] - medial[0])
    if width < 10:
        raise ValueError("eye too small to trace")
    signed = temporal[0] - medial[0]

    def uv(points):
        return (np.asarray(points, float) - medial) / (signed, width)

    a, b = map(uv, (up, low))
    for path in (a, b):
        if np.any(np.diff(path[:, 0]) <= 0):
            raise ValueError("reference points must run strictly medial to temporal")
    control = np.linspace(0.0, 1.0, 161)

    def y(path):
        return np.interp(control, path[:, 0], path[:, 1])

    maximum = np.max(y(b) - y(a))
    if maximum <= 0 or np.max(y(a) - y(b)) > 1e-8:
        raise ValueError("invalid eye opening")
    cx, cy, rx, ry = raw["iris_px"]
    if min(rx, ry) <= 0:
        raise ValueError("invalid iris radii")
    iris = raw["iris_style"]
    paths = {}
    for side, path in (("upper", a), ("lower", b)):
        ink = np.asarray(raw[side + "_ink"], float)
        if len(ink) != len(path) or np.any(ink < 0):
            raise ValueError("invalid ink widths")
        paths[side] = list(zip(path[:, 0].tolist(), (ink / width).tolist(), strict=True))
    return dict(
        id=raw["id"],
        character=raw["character"],
        family="image_trace",
        parameter_provenance="manually traced raster; iris depth, blink and occlusion not measured",
        reference=raw["source"],
        aperture=dict(upper_trace=a.tolist(), lower_trace=b.tolist(), height_over_width=maximum),
        iris=dict(
            center=uv([cx, cy]).tolist(),
            width_over_aperture_width=2 * rx / width,
            height_over_aperture_height=2 * ry / (width * maximum),
            pupil_width_fraction=iris["pupil"][0],
            pupil_height_fraction=iris["pupil"][1],
            pattern=iris["pattern"],
            motif_color=iris.get("motif_color", "#e3d391"),
            top_color=iris["top"],
            bottom_color=iris["bottom"],
            limbal_ring_width_fraction=0.055,
            radial_fibers=False,
            highlights=iris.get("highlights", []),
        ),
        eyeliner=dict(
            color=raw["ink_color"],
            upper_width_over_aperture_width=max(raw["upper_ink"]) / width,
            lower_width_over_aperture_width=max(raw["lower_ink"]) / width,
            outer_lash_count=0,
            **{side + "_stroke": stroke for side, stroke in paths.items()},
            **{
                side + "_lashes": [uv(tri).tolist() for tri in raw[side + "_lashes"]]
                for side in ("upper", "lower")
            },
            lower_lash_state=raw["lower_lash_state"],
        ),
    )


def verify_sources(root, ids=None):
    """Verify local references against catalog pins without packaging the images."""
    from PIL import Image

    from astrally.direct.shot import Asset

    catalog = {row["id"]: row for row in records()}
    requested = set(catalog if ids is None else ids)
    missing = requested - catalog.keys()
    if missing:
        raise ValueError(f"unknown image trace: {sorted(missing)}")
    result = {}
    for key in sorted(requested):
        row = catalog[key]
        src = row["source"]
        image = Asset(file=src["local_evidence_path"], sha256=src["sha256"])
        path = image.resolve(root)
        with Image.open(path) as art:
            w, h = art.size
            x, y, right, bottom = src["crop_px"]
            if [w, h] != src["dimensions"] or not (0 <= x < right <= w and 0 <= y < bottom <= h):
                raise ValueError(f"{key}: invalid eye dimensions or crop")
            art.verify()
        template(row)
        result[key] = dict(
            character=row["character"],
            side=src["anatomical_side"],
            crop_px=src["crop_px"],
            image=image.model_dump(),
        )
    return result
