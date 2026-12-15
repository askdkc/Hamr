"""Transport must follow a surface, not a displaced pixel at an occlusion."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from astrally.direct.continuous import components, composite
from astrally.direct.curves3 import Stroke, attach, correspond, resample
from astrally.direct.fields import Fields, Mesh
from astrally.movie.project import sha256


def fixture(root: Path):
    rect = np.array([[1, 1, 2], [7, 1, 2], [7, 7, 2], [1, 7, 2]], np.float32)
    poses = np.array([np.vstack([rect, rect + [dx, 0, -1]]) for dx in (0, 2, 3)], np.float32)
    np.save(root / "poses.npy", poses)
    np.savez(
        root / "topology.npz",
        faces=[[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]],
        owner=[1, 1, 2, 2],
    )
    for f in ("animation.blend", "editable.blend", "sleeve.L.mdd", "sleeve.R.mdd", "contacts.json"):
        (root / f).write_bytes(b"fixture")
    meta = dict(
        start=10,
        stop=13,
        parts=["arm", "hand"],
        pixels_per_metre=12,
        hashes={p.name: sha256(p) for p in root.iterdir()},
    )
    (root / "geometry.json").write_text(json.dumps(meta))
    return Mesh(root)


def test_bidirectional_motion(tmp_path):
    m = fixture(tmp_path)
    a = np.array([[2.0, 2.0], [3, 5], [0, 5]])
    b = a + [4, 0]
    anchors = {10: attach(m, 10, "hand", a), 12: attach(m, 12, "hand", b)}
    curve = Stroke("lead/hand/hem", "hand", "hand", {10: a, 12: b}, anchors)
    np.testing.assert_allclose(curve.between(m, 10, 12, 10), a)
    np.testing.assert_allclose(curve.between(m, 10, 12, 12), b)
    np.testing.assert_allclose(curve.between(m, 10, 12, 11), a + [2.5, 0])
    assert anchors[10].ribbon.tolist() == [False, False, True]
    assert np.min(anchors[10].triangles) >= 2
    with pytest.raises(ValueError):
        m.at(9)


def test_registered_orientation():
    a = resample([[0, 0], [0, 2], [7, 3], [6, 0]], 24)
    np.testing.assert_allclose(correspond(a, np.roll(a[::-1], 7, axis=0) + 2), a + 2)
    with pytest.raises(ValueError):
        correspond(a, a[:-1])


@pytest.mark.skipif(not shutil.which("c++"), reason="C++20 compiler required")
def test_fields(tmp_path):
    m = fixture(tmp_path)
    f = Fields(m, size=(12, 9))
    x = f.sample(11, 10, 12, 1)
    assert x["part_id"][3, 1] == 1 and x["part_id"][3, 4] == 2
    assert x["disocclusion"][3, 1] and not x["disocclusion"][3, 4]
    np.testing.assert_allclose(x["backward_px"][3, 4], [-2, 0], atol=1.0e-5)
    np.testing.assert_allclose(x["forward_px"][3, 4], [1, 0], atol=1.0e-5)
    assert x["ribbon_part"].max() == 2 and x["ribbon_part"].min() == 1
    assert x["depth_m"][3, 4] == 1
    np.testing.assert_allclose(x["normal"][3, 4], [0, 0, 1])
    assert f.sample(10, 10, 12, 1)["disocclusion"][2, 2]
    assert f.sample(12, 10, 12, 1)["occlusion"][3, 5]
    np.testing.assert_allclose(f.sample(10, 10, 12, 2)["forward_px"][3, 4], [3, 0], atol=1.0e-5)


def test_material_visibility_and_separation():
    pytest.importorskip("cv2")
    ids = np.array([[1, 1, 2], [1, 2, 2], [2, 1, 2]])
    x = np.full((3, 3, 4), 25, np.uint8)
    y = np.full_like(x, 230)
    use = np.array([False, True, False])
    color, labels = composite((x, ids), (y, ids), use, np.zeros(3, bool))
    np.testing.assert_array_equal(color[ids == 1], y[ids == 1])
    np.testing.assert_array_equal(color[ids == 2], x[ids == 2])
    data = components(color, labels)
    np.testing.assert_array_equal(
        data["base"] + data["shadow"] + data["line"] + data["highlight"], color[:, :, :3]
    )
    _, labels = composite((x, ids), (y, ids), use, ~use)
    assert 2 not in labels


def test_invalidation(tmp_path):
    fixture(tmp_path)
    (tmp_path / "poses.npy").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="Changed"):
        Mesh(tmp_path)


def test_local_corrections_keep_keys(tmp_path):
    from astrally.direct.continuous import apply_edits, corrections

    a = np.array([[2.0, 2.0], [3, 5]])
    curve = Stroke("line", "hand", "hand", {10: a, 14: a}, {})
    tracks = corrections({"line": curve}, {"line": {"12": [[2, 0], [0, 0]]}}, [10, 14])
    for tick, amount in zip(range(10, 15), [0, 1, 2, 1, 0], strict=True):
        points = {"line": a.copy(), "nose": a.copy()}
        apply_edits(points, tracks, tick)
        np.testing.assert_array_equal(points["line"], a + [[amount, 0], [0, 0]])
        np.testing.assert_array_equal(points["nose"], a)
    with pytest.raises(ValueError, match="non-key"):
        corrections({"line": curve}, {"line": {"10": [[1, 0], [0, 0]]}}, [10, 14])
