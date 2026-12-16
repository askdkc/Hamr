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


@pytest.mark.parametrize("cpu_flow", [True, False])
def test_auto_and_forced_gpu_on_moving_plates(tmp_path, monkeypatch, cpu_flow):
    def forbid_dis(*args):
        pytest.fail("Metal tracking must not invoke CPU DIS")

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
    if not cpu_flow:
        monkeypatch.setattr(cv, "DISOpticalFlow_create", forbid_dis)
    for backend in ("cpu", "auto", "metal") if cpu_flow else ("auto", "metal"):
        report = expose(
            paths,
            tmp_path / backend,
            (320, 180),
            90,
            cuts=(3,),
            protect=masks,
            backend=backend,
            cpu_flow=cpu_flow,
        )
        assert report["frames"][2]["next_pair"] == "cut"
        if backend == "cpu":
            continue
        info = report["execution"]
        assert info["backend"] == "metal" and info["gpu_frames"] == 6
        assert info["gpu_ms"] > 0 and info["device"]
        assert info["tracking"] == ("opencv-dis" if cpu_flow else "metal-pyramid")
        assert info["flow_pairs"] == 4
        assert info["flow_gpu_pairs"] == (0 if cpu_flow else 4)
        assert (info["flow_gpu_ms"] > 0) == (not cpu_flow)
        for row in report["frames"]:
            assert (row["flow_ms"] > 0) == (row["next_pair"] == "tracked")
        for path in paths:
            clean, metal = [
                np.asarray(Image.open(p)) for p in (path, tmp_path / backend / path.name)
            ]
            assert np.array_equal(metal[:90], clean[:90])
            assert not np.array_equal(metal[90:], clean[90:])
            if cpu_flow:
                # With identical motion, only rounding differences are acceptable.
                cpu = np.asarray(Image.open(tmp_path / "cpu" / path.name))
                assert cv.absdiff(cpu, metal).max() <= 1
            else:
                # The vertical stroke travels 16 px, so a 90-degree shutter
                # should soften it horizontally over a four-pixel span.
                x = 55 + 16 * int(path.stem.split("-")[1]) + 36
                assert metal[105, x - 1, 0] > clean[105, x - 1, 0] + 30
                assert metal[105, x, 0] < clean[105, x, 0] - 20


@pytest.mark.parametrize(
    "size, shift", [((79, 51), (-3, 2)), ((1024, 576), (28, -11)), ((321, 183), (7.5, -2.25))]
)
def test_bidirectional_tracking(size, shift):
    w, h = size
    rng = np.random.default_rng(60)
    a = cv.GaussianBlur(rng.integers(0, 256, (h, w), np.uint8), (5, 5), 0)
    dx, dy = shift
    b = cv.warpAffine(a, np.float32([[1, 0, dx], [0, 1, dy]]), size, borderMode=cv.BORDER_REFLECT)
    gpu = MetalExposure(size, size, 90, _LINEAR, track=True)
    try:
        forward, backward = gpu.estimate(a, b)
        for field, sign in [(forward, 1), (backward, -1)]:
            assert np.isfinite(field).all()
            interior = field[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]
            error = np.linalg.norm(interior - sign * np.array(shift), axis=2)
            assert np.percentile(error, 90) < 0.3
        assert gpu.pairs == 1 and gpu.flow_ms > 0
    finally:
        gpu.close()


def test_opposing_motion_and_stationary_background():
    size = (512, 256)
    rng = np.random.default_rng(38)
    a = np.full(size[::-1], 60, np.uint8)
    b = a.copy()
    for x, dx in ((40, 14), (312, -11)):
        texture = rng.integers(20, 235, (144, 144), np.uint8)
        a[56:200, x : x + 144] = texture
        b[56:200, x + dx : x + dx + 144] = texture
    gpu = MetalExposure(size, size, 90, _LINEAR, track=True)
    try:
        forward, backward = gpu.estimate(a, b)
        for x, dx in ((40, 14), (312, -11)):
            for field, offset, expected in ((forward, 0, dx), (backward, dx, -dx)):
                region = field[80:176, x + offset + 24 : x + offset + 120]
                error = np.linalg.norm(region - [expected, 0], axis=2)
                assert np.percentile(error, 90) < 0.3
                assert not field[:40].any()
        # A second dispatch must not retain motion from the previous pair.
        assert not np.any(gpu.estimate(a, a))
    finally:
        gpu.close()
