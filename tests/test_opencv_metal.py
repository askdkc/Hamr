"""OpenCV Metal transform and exact distance checks against the portable paths."""

import numpy as np
import pytest
from PIL import Image, ImageOps

from astrally.production import contours, opencv_accel


@pytest.fixture(scope="module")
def bridge():
    if not opencv_accel.probe():
        pytest.skip("build astrally.production.opencv_accel with an OpenCV Metal device")


@pytest.mark.parametrize("tag", range(2, 9))
@pytest.mark.parametrize("shape", [(259, 263), (257, 271, 3)])
def test_orientation(bridge, tag, shape):
    pixels = np.random.default_rng(72).integers(0, 256, shape, dtype=np.uint8)
    image = Image.fromarray(pixels)
    image.getexif()[274] = tag
    expected = np.asarray(ImageOps.exif_transpose(image))
    np.testing.assert_array_equal(opencv_accel.orient(pixels, tag), expected)


def test_transpose_for_distant_contours(bridge):
    mask = np.zeros((231, 307), dtype=bool)
    mask[22:49, 81:117] = True
    mask[0, -1] = True
    mask[-1, 0] = True
    indices = np.arange(0, mask.size, 17)
    np.testing.assert_array_equal(
        opencv_accel.distances(mask, indices), contours._distances(mask, indices)
    )
    other = np.roll(mask, 115, axis=0)
    assert contours._mean_distance(mask, other, device="metal") == contours._mean_distance(
        mask, other, device="cpu"
    )


def test_optional_bridge_absent(monkeypatch):
    monkeypatch.setattr(opencv_accel, "_installed", lambda: None)
    assert opencv_accel.probe() is None
    assert opencv_accel.orient(np.zeros((10, 11), np.uint8), 6) is None
    assert opencv_accel.distances(np.ones((300, 300), bool), np.arange(20)) is None
