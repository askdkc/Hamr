from types import SimpleNamespace

import numpy as np
import pytest

from astrally.direct.contour import outline, validate
from astrally.direct.field_motion import colorize, fields, prepare


def test_interval_coverage():
    pytest.importorskip("cv2")

    class Fake:
        def infer(self, a, b, times):
            assert 1 <= len(times) <= 8
            assert a.shape == b.shape == (2, 2, 4)
            return times

    def key(t):
        tex = np.zeros((2, 2, 4), np.uint8)
        return SimpleNamespace(tick=t, textures={"all": (tex, np.zeros((2, 2), np.uint32))})

    keys = [key(t) for t in [0, 19, 42]]
    for stride in (1, 2):
        results = list(fields(Fake(), keys, range(0, 41, stride)))
        assert [t for t, _ in results] == [t for t in range(0, 41, stride) if t not in (0, 19)]
        for t, (_, _, rgb, mask) in results:
            assert rgb == mask == (t / 19 if t < 19 else (t - 19) / 23)


def test_premultiplication_and_guard():
    pytest.importorskip("cv2")
    rgba = np.array([[[200, 100, 0, 0], [255, 20, 40, 128]]], np.uint8)
    tex = prepare(SimpleNamespace(textures={"all": (rgba, np.ones((1, 2), np.uint32))}))
    np.testing.assert_array_equal(tex[0][0, 0], 0)
    np.testing.assert_array_equal(tex[2][0, 1], [20, 10, 128, 128])
    with pytest.raises(ValueError, match="Invalid shape"):
        colorize((tex, tex, None, None), np.array([0, 0]), np.array([1, 2, 3]))


def spec():
    path = [[30, 38], [43, 66], [62, 78], [80, 78], [98, 78], [122, 60], [132, 30]]
    waist = [[19, 20], [17, 40], [14, 70], [9, 100]]
    return dict(
        joint="elbow",
        parts=["upper", "lower"],
        keys={"0": path, "20": path},
        waist={"0": waist, "20": waist},
        cuff=[[0, 30, 38], [20, 30, 38]],
        ink=[90, 38, 24],
        interior=[228, 154, 120],
    )


def test_elbow_separates_and_keeps_crease():
    pytest.importorskip("cv2")
    s = spec()
    xyz = np.array([80.0, 60.0])
    ids = dict(upper=1, lower=2)
    validate(s, SimpleNamespace(master=SimpleNamespace(joints=["elbow"]), ids=ids, ticks=[0, 20]))
    # A painted wedge below the elbow. Preserve negative space inside the joint.
    canvas = np.full((110, 150, 4), 255, np.uint8)
    labels = np.ones((110, 150), np.uint32)
    canvas[:28, 70:90] = 0
    labels[:28, 70:90] = 0
    points = outline(s, 0, 20, 10, [xyz, xyz], xyz, ids, canvas, labels)
    assert points[2][1] == points[3][1] == points[4][1]
    assert not canvas[92, 80].any() and not labels[92, 80]
    assert canvas[72, 80, 3] == 255 and labels[72, 80] != 0
    assert not canvas[22, 76].any()
    assert canvas[92, 6, 3] == 255
    with pytest.raises(ValueError, match="interior"):
        outline(s, 0, 20, 0, [xyz, xyz], xyz, ids, canvas, labels)


def test_reject_folded_correspondence():
    s = spec()
    s["keys"]["0"][3] = s["keys"]["0"][0]
    with pytest.raises(ValueError, match="Degenerate"):
        validate(
            s,
            SimpleNamespace(
                master=SimpleNamespace(joints=["elbow"]),
                ids={"upper": 1, "lower": 2},
                ticks=[0, 20],
            ),
        )


def test_native_coverage_and_owner():
    from astrally.direct.sakuga_render import _library

    if not hasattr(_library(False), "field_color"):
        pytest.skip("Native half-precision sampler unavailable")
    n = 832
    rgba = np.zeros((n, n, 4), np.uint8)
    ids = np.zeros((n, n), np.uint32)
    rgba[20, 10] = [180, 125, 60, 255]
    ids[20, 10] = 1
    data = np.zeros(5 * n * n, np.float16)
    matte = data.copy()
    matte[(20 * n + 9) * 4 : (20 * n + 9) * 4 + 4] = [1, 0, 1, 0]
    args = (
        ((rgba, ids), (rgba, ids), data, matte),
        np.array([0, 1], np.uint8),
        np.array([50, 40, 30], np.uint8),
    )
    c, labels = colorize(*args)
    assert labels[20, 9] == 1 and c[20, 9, 3] > 0
    np.testing.assert_array_equal(c[20, 10], rgba[20, 10])
    lit, _ = colorize(*args, restore=True)
    assert lit[20, 9, 0] > c[20, 9, 0]
    data[0] = np.nan
    with pytest.raises(ValueError, match="Nonfinite"):
        colorize(*args)
