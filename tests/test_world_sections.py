"""Topology, indexed queries and revision recovery for editable world assets."""

import json
import math
from collections import Counter

import numpy as np
import pytest

from astrally.movie.project import read_json, sha256
from astrally.procedural import profiles, spatial
from astrally.procedural.compiler import build, load
from astrally.procedural.observe import query
from astrally.procedural.revisions import checkout


def recipe(tmp, **rules):
    p = tmp / "world.json"
    p.write_text(json.dumps(dict(version="astrally.world/2", seed=29, generators=rules)))
    return p


def geometry(tmp, rule):
    folder = tmp / "out"
    build(recipe(tmp, obj=rule), folder)
    p = load(folder)["prototypes"]["obj/shape"]
    vs, faces = np.array(p["vertices"]), np.array(p["faces"])
    edges = Counter((v, f[(i + 1) % 3]) for f in faces for i, v in enumerate(f))
    assert all(count == 1 and edges[b, a] == 1 for (a, b), count in edges.items())
    a, b, c = vs[faces].transpose(1, 0, 2)
    assert (np.linalg.norm(np.cross(b - a, c - a), axis=1) > 1e-12).all()
    return np.sum(np.cross(a, b) * c) / 6


@pytest.mark.parametrize("inside", [0, 0.45])
@pytest.mark.parametrize("reverse", [False, True])
def test_lathe_topology_and_volume(tmp_path, inside, reverse):
    profile = [[inside, 0], [1, 0], [1, 2], [inside, 2]]
    if reverse:
        profile.reverse()
    expected = 2 * (1 - inside**2) * 64 * math.sin(math.tau / 64) * 0.5
    assert geometry(tmp_path, dict(type="geometry.lathe", profile_m=profile)) == pytest.approx(
        expected
    )


@pytest.mark.parametrize(
    "points",
    [
        [[0, 0, 0], [3, 0, 0]],
        [[0, 0, 0], [0, 2, 0], [0, 2, 1]],
        [[0, 0, 0], [0, 0, 1], [2, 0, 1]],
    ],
)
def test_swept_concave_section(tmp_path, points):
    p = [[-0.3, -0.2], [0.3, -0.2], [0.3, 0], [0, 0.2], [-0.3, 0], [-0.3, -0.1]]
    p[-1] = [-0.23, -0.09]
    spec = dict(
        type="geometry.sweep",
        profile_m=p,
        points=points,
        up=[0, 1, 0] if points[1][2] else [0, 0, 1],
    )
    v = geometry(tmp_path, spec)
    assert v > 0
    if len(points) == 2:
        assert v == pytest.approx(3 * (0.18 - 0.007))


def test_reject_invalid_sections():
    for profile in (
        [[0, 0], [1, 1], [0, 1], [1, 0]],
        [[0, 0], [1, 0], [1, 1]],
        [[1, 0], [1, 0], [1, 1]],
    ):
        with pytest.raises(ValueError):
            profiles.Lathe(type="geometry.lathe", profile_m=profile)
    for points in (
        [[0, 0, 0], [0, 0, 1]],
        [[0, 0, 0], [1, 0, 0], [0, 0, 0]],
        [[0, 0, 0], [0.1, 0, 0], [0.1, 0.1, 0]],
    ):
        with pytest.raises(ValueError):
            profiles.Sweep(
                type="geometry.sweep", profile_m=[[-1, -1], [1, -1], [1, 1], [-1, 1]], points=points
            )


def test_checkout_recovers_original_mesh_and_camera(tmp_path):
    mesh = tmp_path / "m.json"
    mesh.write_text(
        json.dumps(
            dict(
                version="astrally.world-mesh/1",
                vertices=[[0, 0, 0], [2, 0, 0], [2, 2, 0], [1, 0.5, 0], [0, 2, 0]],
                faces=[[0, 1, 2, 3, 4]],
                colors_srgb=[[128, 255, 0]] * 5,
            )
        )
    )
    spec = dict(
        type="geometry.mesh",
        source=dict(file=mesh.name, sha256=sha256(mesh)),
        sites=[dict(position=[2, 0, 0], scale=2, yaw_degrees=90)],
    )
    path = recipe(tmp_path, model=spec)
    root = tmp_path / "build"
    first = build(path, root)
    scene = load(root)
    shape = scene["prototypes"]["model/shape"]
    a, b, c = np.asarray(shape["vertices"])[shape["faces"]].transpose(1, 0, 2)
    assert np.cross(b - a, c - a)[:, 2].sum() / 2 == pytest.approx(2.5)
    assert shape["colors"][0] == pytest.approx([0.2158605, 1, 0])
    assert query(root, scene, 0, "main")["objects"][0]["yaw"] == pytest.approx(math.pi / 2)
    mesh.write_text("changed")
    with pytest.raises(ValueError, match="stale"):
        build(path, root)
    current = build(recipe(tmp_path, other=dict(type="water.surface", size_m=10)), root)
    out = tmp_path / "copy"
    checkout(root, out, first["revision"])
    assert sha256(out / "m.json") == spec["source"]["sha256"]
    assert build(out / "world.json", tmp_path / "rebuilt")["revision"] == first["revision"]
    assert load(root)["revision"] == current["revision"]
    with pytest.raises(ValueError):
        checkout(root, out)
    with pytest.raises(ValueError):
        checkout(root, tmp_path / "bad", "../manifest")


def test_indexed_query_loads_only_verified_target(tmp_path, monkeypatch):
    root = tmp_path / "out"
    path = recipe(tmp_path, school=dict(type="fauna.school", count=100000, origin=[7, 0, 0]))
    build(path, root)
    scene = load(root, verify_cells=False)
    calls = []
    read = spatial.read_block

    def count(*args):
        calls.append(args[1])
        return read(*args)

    monkeypatch.setattr(spatial, "read_block", count)
    row = query(root, scene, 1.2, "main", object_id="school/fish/91083")["objects"][0]
    assert len(calls) == 2
    cell = calls[-1]
    direct = query(root, scene, 1.2, "main", near=row["position"], radius=0.0001)
    assert direct["objects"] == [row]
    assert len(calls) < len(scene["chunks"])
    (root / "cells" / (cell + ".bin")).write_bytes(b"bad")
    with pytest.raises(ValueError, match="invalid cell"):
        query(root, scene, 1.2, "main", object_id=row["id"])
    build(path, root)
    assert query(root, load(root), 1.2, "main", object_id=row["id"])["objects"][0] == row


def test_water_does_not_change_spatial_filter(tmp_path):
    root = tmp_path / "out"
    build(
        recipe(
            tmp_path,
            a=dict(type="water.surface", size_m=10),
            b=dict(type="physics.body", size_m=[1, 1, 1]),
        ),
        root,
    )
    assert len(query(root, load(root), 1, "main", near=[0, 0, 0], radius=0.01)["objects"]) == 2


def test_compact_index_is_derived_and_read_only(tmp_path):
    from astrally.procedural.compiler import load_query

    root = tmp_path / "out"
    build(recipe(tmp_path, lake=dict(type="water.surface", size_m=12)), root)
    state = load_query(root)
    assert "faces" not in state["prototypes"]["lake/water"]
    assert query(root, state, 0.37, "main") == query(root, load(root), 0.37, "main")
    cache = root / "query.json"
    bad = read_json(cache)
    bad["state"]["duration"] = 99
    cache.write_text(json.dumps(bad))
    assert load_query(root)["duration"] == 4
    assert read_json(cache)["state"]["duration"] == 99
    manifest = read_json(root / "manifest.json")
    manifest["duration"] = 31
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="changed compiled"):
        load_query(root)
