"""Compare real Apple GPU dispatches with the portable CPU exposure reference."""

import os

import numpy as np
import pytest
from PIL import Image

from astrally.direct.shutter import _LINEAR, _expose, expose
from astrally.direct.shutter_metal import MetalExposure

cv = pytest.importorskip("cv2")
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DIRECT_METAL") != "1", reason="requires a local Metal device"
)


@pytest.mark.parametrize(
    "shape",
    [(259, 137, 259, 137), (519, 369, 279, 165), (1920, 1080, 1024, 576), (3840, 2160, 1024, 576)],
)
def test_masked_exposure_and_buffer_reuse(shape):
    w, h, fw, fh = shape
    rng = np.random.default_rng(190)
    rgb = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    mask = rng.integers(0, 256, size=(h, w), dtype=np.uint8)
    gpu = MetalExposure((w, h), (fw, fh), 180, _LINEAR)
    try:
        for vector, protection in [
            ((10, 0), None),
            ((8, -6), mask),
            ((32, 19), None),
            ((0, 0), None),
            ((-8, 7), np.full_like(mask, 255)),
        ]:
            velocity = np.full((fh, fw, 2), vector, dtype=np.float32)
            expected = _expose(cv, rgb, velocity, 180, protection)
            result = gpu.apply(rgb, velocity, protection)
            diff = cv.absdiff(expected, result)
            assert diff.max() <= 1 and diff.mean() < 0.01
            if protection is not None:
                assert np.array_equal(result[protection == 255], rgb[protection == 255])
        assert gpu.device and gpu.frames == 5 and gpu.gpu_ms > 0
    finally:
        gpu.close()


def test_auto_and_forced_gpu_on_moving_plates(tmp_path):
    paths = []
    masks = tmp_path / "masks"
    masks.mkdir()
    for i in range(6):
        image = np.full((180, 320, 3), 20, np.uint8)
        x = 55 + 16 * i
        image[55:140, x : x + 76] = (232, 134, 68)
        image[58:136, x + 4 : x + 71] = (25, 110, 150)
        image[70:120, x + 36 : x + 39] = 240
        path = tmp_path / f"frame-{i:06}.png"
        Image.fromarray(image).save(path)
        mask = np.zeros((180, 320), np.uint8)
        mask[:90] = 255
        Image.fromarray(mask).save(masks / path.name)
        paths.append(path)
    for backend in ("cpu", "auto", "metal"):
        report = expose(
            paths, tmp_path / backend, (320, 180), 90, cuts=(3,), protect=masks, backend=backend
        )
        assert report["frames"][2]["next_pair"] == "cut"
        if backend == "cpu":
            continue
        info = report["execution"]
        assert info["backend"] == "metal" and info["gpu_frames"] == 6
        assert info["gpu_ms"] > 0 and info["device"]
        for path in paths:
            clean, cpu, metal = [
                np.asarray(Image.open(p))
                for p in (path, tmp_path / "cpu" / path.name, tmp_path / backend / path.name)
            ]
            assert np.array_equal(metal[:90], clean[:90])
            assert not np.array_equal(metal[90:], clean[90:])
            assert cv.absdiff(cpu, metal).max() <= 1
