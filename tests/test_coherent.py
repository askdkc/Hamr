from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest

from astrally.direct import coherent
from astrally.direct.continuous import components, composite, select_paint, serialize
from astrally.direct.curves3 import attach, native_attach
from astrally.direct.fast_archive import archive
from astrally.movie.project import sha256


def test_native_registration():
    rng = np.random.default_rng(53)
    vertices = rng.normal(size=(102, 3)).astype(np.float32)
    vertices[:3] = 0
    mesh = SimpleNamespace(
        owner=np.ones(34), ids={"a": 1}, faces=np.arange(102).reshape(-1, 3), at=lambda t: vertices
    )
    points = rng.normal(size=(200, 2)) * 3
    exact = attach(mesh, 1, "a", points)
    fast = native_attach(mesh, 1, "a", points)
    assert fast.ribbon.any() and not fast.ribbon.all()
    for key in ("triangles", "weights", "ribbon", "offset"):
        np.testing.assert_array_equal(getattr(exact, key), getattr(fast, key))


def test_lossless_fast_export(tmp_path):
    pytest.importorskip("isal")
    data = np.arange(4096, dtype="<i2").reshape(64, 64)
    arrays = dict(grid=data[:, ::3], other=data.T, scalar=9, visible=data > 3574, ribbon=data[:0])
    paths = [tmp_path / f"{i}.npz" for i in range(2)]
    for p in paths:
        archive(p, **arrays)
        with ZipFile(p) as bundle:
            assert bundle.testzip() is None
        with np.load(p, allow_pickle=False) as result:
            assert result.files == list(arrays)
            for name, value in arrays.items():
                np.testing.assert_array_equal(result[name], value)
    assert sha256(paths[0]) == sha256(paths[1])
    with pytest.raises(FileExistsError):
        archive(paths[0], **arrays)


def test_select_and_tones():
    pytest.importorskip("cv2")
    rng = np.random.default_rng(66)
    x, y = np.indices((16, 16), dtype=np.uint32)
    a, b = rng.integers(0, 256, size=(2, 16, 16, 4), dtype=np.uint8)
    for _ in range(15):
        choice, hidden = rng.integers(0, 2, size=(2, 16), dtype=np.bool_)
        choice[0] = hidden[0] = False
        args = ((a, x), (b, y), choice, hidden)
        color, labels = select_paint(*args)
        original = composite(*args)
        np.testing.assert_array_equal(color, original[0])
        np.testing.assert_array_equal(labels, original[1])
        slow = components(color, labels)
        fast = components(color, labels, True)
        for name in slow:
            np.testing.assert_array_equal(slow[name], fast[name])


def test_frame_only_has_no_inferred_archives(tmp_path: Path):
    (tmp_path / "frames").mkdir()
    rgba = np.zeros((10, 10, 4), np.uint8)
    result = serialize(tmp_path, 44, rgba, None, {}, None)
    assert result["sha256"] == sha256(tmp_path / "frames" / "frame-000044.png")
    assert not (tmp_path / "passes").exists() and not (tmp_path / "appearance").exists()


def test_rotation_and_constraints():
    x = np.array([[-1.0, 0], [1.0, 0]])
    y = np.array([[0.0, -1.0], [0.0, 1.0]])
    u = np.linspace(0, 1, 11)[:, None]
    arc = coherent.shape_path(x, y, u)
    np.testing.assert_allclose(np.linalg.norm(arc, axis=2), 1)
    s = SimpleNamespace(
        id="c/eye/ink",
        owner="eye",
        samples={1: x, 11: y},
        between=lambda mesh, a, b, t: x + (y - x) * ((t - a) / (b - a)) + (0.4 if t == 6 else 0.0),
    )
    solved = coherent.interval(s, None, 1, 11)
    np.testing.assert_array_equal(solved[[0, -1]], np.stack((x, y)))
    assert 0 < solved[5, :, 0].mean() < 0.4
    schedule = [dict(start=1, end=11, parts={"eye": dict(event="persist")})]
    assert coherent.solve({"eye": s}, None, schedule, {(1, "eye")}) == [{}]
    schedule[0]["parts"]["eye"]["event"] = "hide"
    assert coherent.solve({"eye": s}, None, schedule, set()) == [{}]


def test_disputed_paint_and_visibility(monkeypatch):
    monkeypatch.setattr(coherent, "register", lambda a, b: np.zeros((*a.shape[:2], 2), np.float32))
    a = np.array([[[25, 45, 80, 255], [75, 75, 75, 255]]], np.uint8)
    b = np.array([[[240, 222, 200, 255], [80, 80, 80, 255]]], np.uint8)
    ids = np.ones((1, 2), np.uint32)
    choice = np.array([False, True])
    flags = np.zeros_like(choice)

    def paint(hidden, locked):
        return coherent.paint((a, ids), (b, ids), 0.5, choice, hidden, locked)

    c, labels = paint(flags, flags)
    np.testing.assert_array_equal(c[0, 0], b[0, 0])
    assert 75 < c[0, 1, 0] < 80
    assert labels.all()
    np.testing.assert_array_equal(paint(flags, choice)[0], b)
    result, labels = paint(choice, flags)
    assert not result.any() and not labels.any()


def test_long_exposure_matches_constrained_solution():
    values = np.random.default_rng(120).normal(size=(145, 6))
    np.testing.assert_allclose(
        coherent.smooth_residual(values), coherent.smoother(147) @ values, atol=1e-12
    )
