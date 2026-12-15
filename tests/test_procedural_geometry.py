"""Geometry and placement invariants for the built-in world/2 generators."""

import numpy as np
import pytest

from astrally.procedural.compiler import Builder
from astrally.procedural.generators import TYPES, generate


def compile_geometry(kind, detail=True, **settings):
    rule = TYPES[kind](type=kind, **settings)
    builder = Builder(
        "scene", dict(origin=[0, 0, 0], velocity=[0, 0, 0], hidden=False), 1234, detail
    )
    generate(builder, rule)
    return builder


@pytest.mark.parametrize("kind", sorted(TYPES))
@pytest.mark.parametrize("detail", [False, True])
def test_generator_meshes(kind, detail):
    model = compile_geometry(
        kind, detail, **({"count": 12} if "count" in TYPES[kind].model_fields else {})
    )
    assert model.prototypes.keys() == model.rows.keys()
    for key, p in model.prototypes.items():
        assert len(model.rows[key]) > 0
        for mesh in [p, p["lod"]] if p["lod"] else [p]:
            vertices = np.asarray(mesh["vertices"])
            a, b, c = vertices[mesh["faces"]].transpose(1, 0, 2)
            assert np.all(np.linalg.norm(np.cross(b - a, c - a), axis=1) > 1e-12)
            if key not in ("earth", "water"):
                assert (np.cross(a, b) * c).sum() > 0


def test_platform_and_rolling_stock_share_datum():
    train = compile_geometry("mechanical.train", cars=3)
    station = compile_geometry("transport.station")
    wheels = np.asarray(train.prototypes["bogies"]["vertices"])
    rail = np.asarray(station.prototypes["steel"]["vertices"])
    deck = np.asarray(station.prototypes["platform"]["vertices"])
    coach = np.asarray(train.prototypes["coach"]["vertices"])
    assert wheels[:, 2].min() == pytest.approx(0)
    assert rail[rail[:, 2] < 1, 2].max() == pytest.approx(0)
    assert deck[deck[:, 2] < 2, 2].max() == pytest.approx(coach[:, 2].min())
    assert deck[:, 0].min() > coach[:, 0].max()
    assert train.rows["coach"] == train.rows["bogies"]


def test_tree_clearance_and_detail_invariance():
    spec = dict(count=64, area_m2=3600, exclude_m=[14, 40])
    trees = compile_geometry("ecology.temperate", **spec)
    rows = np.asarray(trees.rows["oak"]).reshape(-1, 8)
    assert trees.rows["oak"] == trees.rows["leaves"]
    assert trees.rows["oak"] == compile_geometry("ecology.temperate", False, **spec).rows["oak"]
    assert np.all((np.abs(rows[:, 0]) >= 7) | (np.abs(rows[:, 1]) >= 20))


@pytest.mark.parametrize("end", [[0, 0, 1], [0, -1, 0]])
def test_invalid_sweep(end):
    with pytest.raises(ValueError, match="path"):
        compile_geometry("path.road", points=[[0, -1, 0], [0, 0, 0], end])


def test_school_motion_envelopes_are_disjoint():
    from astrally.procedural.runtime import sample

    args = dict(count=320, size_m=[5, 2.5, 1.8], length_m=0.23)
    school = compile_geometry("fauna.school", **args)
    assert school.rows["fish"] == compile_geometry("fauna.school", False, **args).rows["fish"]
    fish = school.prototypes["fish"]
    vertices = np.asarray(fish["vertices"])
    rows = np.asarray(school.rows["fish"]).reshape(-1, 8)
    for t in np.linspace(0, fish["motion"]["period"], 17):
        state = sample(rows, fish, {}, t)
        xyz = vertices[None, :, :] * state[:, 3, None, None]
        cos = np.cos(state[:, 4, None])
        sin = np.sin(state[:, 4, None])
        x, y = xyz[:, :, 0].copy(), xyz[:, :, 1].copy()
        xyz[:, :, 0] = cos * x - sin * y
        xyz[:, :, 1] = sin * x + cos * y
        xyz += state[:, None, :3]
        low, high = xyz.min(axis=1), xyz.max(axis=1)
        separated = (high[:, None, :] < low[None, :, :]).any(axis=2)
        assert (separated | separated.T | np.eye(len(state), dtype=bool)).all()


def test_impossible_school_density_fails():
    with pytest.raises(ValueError, match="collisions"):
        compile_geometry("fauna.school", size_m=[0.2, 0.2, 0.2], count=500)
