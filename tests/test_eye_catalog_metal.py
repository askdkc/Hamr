import copy
import json

import numpy as np
import pytest

from astrally.direct.shot import Recipe, mesh
from astrally.production import catalog_eyes as c


def test_distinct_geometry_for_every_supplied_entry():
    rows = c.entries()
    assert len(rows) == len({row["id"] for row in rows}) == 26
    silhouettes = set()
    for row in rows:
        a, b = (c.ledge(row["aperture"], key) for key in ("upper", "lower"))
        assert not np.allclose(a, -b)
        assert np.max(b - a) > 0.1
        assert np.min(b - a) >= -1e-6
        silhouettes.add(np.array([a, b]).tobytes())
    assert len(silhouettes) == 26


def test_lash_override_adds_geometry_without_overwriting_catalog():
    source = c.entries()[0]
    row = copy.deepcopy(source)
    a, b, closed = c.Mesh(), c.Mesh(), c.Mesh()
    c.add_eye(a, row)
    c.add_eye(b, row, lower_lashes=2)
    c.add_eye(closed, row, blink=1.0)
    assert np.array_equal(a.points, b.points[: len(a.points)])
    assert len(b.points) > len(a.points) > len(closed.points)
    assert row == source


def test_generated_recipe_pins_distinct_blink_meshes(tmp_path):
    out = tmp_path / "one"
    result = c.build(out, "G09", [0.0, 0.65, 1.0], 0)
    assert result["poses"] == 3
    recipe = Recipe.model_validate(json.loads((out / "metal.json").read_bytes()))
    assert len({p.sha256 for p in recipe.source.poses}) == 3
    assert all(mesh(p)[1] > 100 for p in recipe.inputs(out))
    with pytest.raises(ValueError, match="unknown"):
        c.build(tmp_path / "bad", "not-an-id", [0.0], 0)
    assert not (tmp_path / "bad").exists()


def test_source_lid_control_changes_geometry_without_lash_or_iris_changes():
    row = c.entries()[0]
    wider = copy.deepcopy(row)
    wider["aperture"]["upper_beziers"][0][1][1] *= 0.5
    a, b = c.Mesh(), c.Mesh()
    c.add_eye(a, row)
    c.add_eye(b, wider)
    assert a.points[1][0] == b.points[1][0]
    assert not np.array_equal(a.points, b.points)
