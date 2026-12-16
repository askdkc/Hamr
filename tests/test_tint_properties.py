"""Pixel semantics, native dispatch, recovery and small texture boundaries."""

import colorsys
import ctypes
import shutil
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from PIL import Image

from astrally.core.texture_procedural import ProceduralTexturePipeline
from astrally.core.textures import generate_gradient_texture, shift_hsv, tint_texture
from astrally.scripts import tint


class Pixels:
    def __init__(self, rgba):
        self.data = np.array(rgba, dtype="f").ravel()
        self.size = (len(rgba), 1)
        self.pixels = self
        self.updates = 0

    def __len__(self):
        return self.data.size

    def foreach_get(self, dest):
        dest[:] = self.data

    def foreach_set(self, src):
        self.data[:] = src

    def update(self):
        self.updates += 1


def scalar(pixel, target, blend):
    r, g, b, a = map(float, pixel)
    if a < 0.01 or r + g + b < 0.03:
        return pixel
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    h = (h + target[0] * blend) / (1 + blend)
    s = s * (1 - blend) + target[1] * blend
    return (*colorsys.hsv_to_rgb(h % 1.0, min(1, s), v), a)


unit = st.floats(0, 1, width=32, allow_subnormal=False)
rgba = st.tuples(unit, unit, unit, unit)
edge = [
    (1, 0, 0, 1),
    (0, 1, 0, 1),
    (0, 0, 1, 1),
    (0.2, 0.2, 0.2, 1),
    (1, 1, 0, 0.01),
    (1, 0, 1, 0.0101),
    (0.01, 0.01, 0.01, 1),
    (0, 0, 0, 1),
    (1, 0, 1e-30, 1),
]


@given(st.lists(rgba, min_size=1, max_size=32), rgba, unit)
@example(edge, (0.2, 0.3, 0.4, 1), 0.7)
def test_bulk_matches_scalar_and_preserves_alpha(rows, target, blend):
    image = Pixels(rows)
    before = image.data.copy().reshape(-1, 4)
    expected = np.array([scalar(row, target, blend) for row in before])
    assert tint.shift(image, target[:3], blend)
    result = image.data.reshape(-1, 4)
    np.testing.assert_allclose(result, expected, rtol=0, atol=1e-7)
    np.testing.assert_array_equal(result[:, 3], before[:, 3])
    np.testing.assert_array_equal(result[:, :3].max(1), before[:, :3].max(1))
    assert image.updates == 1


def test_failed_dispatch_rereads_pristine_pixels(monkeypatch):
    class Failed:
        def tint_rgba(self, address, length, *args):
            ctypes.memset(address, 0, length)
            return 0

    image = Pixels(edge)
    expected = [scalar(row, (0.2, 0.4), 0.7) for row in image.data.reshape(-1, 4).copy()]
    monkeypatch.setattr(tint, "METAL_MIN_PIXELS", 1)
    monkeypatch.setattr(tint, "_metal", Failed)
    assert tint.shift(image, (0.2, 0.4, 1), 0.7)
    np.testing.assert_allclose(image.data.reshape(-1, 4), expected, atol=1e-7)
    assert image.updates == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="Metal requires macOS")
def test_real_metal_odd_grid():
    if tint._metal() is None:
        pytest.skip("No usable unified-memory GPU or compiler")
    rows = np.random.default_rng(15).random((4099, 4), dtype="f")
    rows[:6] = edge[:6]
    with (
        patch.object(tint, "METAL_MIN_PIXELS", 1),
        patch.object(tint, "_cpu", side_effect=AssertionError("unexpected CPU fallback")),
    ):
        for blend in (0, 0.6, 0.7, 1):
            image = Pixels(rows)
            target = (0.95, 0.74, 1)
            assert tint.shift(image, target, blend)
            result = image.data.reshape(-1, 4)
            expected = [scalar(row, target, blend) for row in rows]
            np.testing.assert_allclose(result, expected, rtol=0, atol=2e-6)
            np.testing.assert_array_equal(result[:, 3], rows[:, 3])


@given(st.integers(1, 35), st.integers(1, 35), st.booleans())
@example(1, 1, True)
@example(1, 13, False)
@example(16, 1, True)
@settings(max_examples=25, deadline=None)
def test_positive_dimensions_produce_rgb_maps(width, height, veins):
    config = {"width": width, "height": height, "include_veins": veins}
    pipeline = ProceduralTexturePipeline()
    for make in (
        pipeline.generate_skin_detail,
        pipeline.generate_skin_normal,
        pipeline.generate_fabric_normal,
    ):
        texture = make(config)
        with Image.open(BytesIO(texture.data)) as img:
            assert img.size == (width, height) and img.mode == "RGB"
            if texture.texture_type == "normal":
                assert np.asarray(img)[:, :, 2].min() >= 127


@given(
    st.integers(1, 32),
    st.integers(1, 32),
    st.sampled_from(["vertical", "horizontal"]),
    st.integers(-3, 3),
)
def test_gradient_endpoints_and_whole_hue_turns(w, h, direction, turns):
    img = generate_gradient_texture(w, h, "#ff0000", "#000000", direction)
    assert img.getpixel((0, 0)) == (255, 0, 0)
    if (h if direction == "vertical" else w) > 1:
        assert img.getpixel((w - 1, h - 1)) == (0, 0, 0)
    with np.errstate(all="raise"):
        assert shift_hsv(img, 360 * turns, 1, 1, 1).tobytes() == img.tobytes()
        assert tint_texture(img, "#ffffff", 0).tobytes() == img.tobytes()


@pytest.mark.skipif(not shutil.which("z3"), reason="install Z3 to check the SMT models")
@pytest.mark.parametrize(("model", "claims"), [("tint", 5), ("export", 2)])
def test_invariant_models(model, claims):
    proof = Path(__file__).with_name(f"{model}.smt2")
    output = subprocess.check_output(["z3", str(proof)], text=True, timeout=15)
    assert output.split() == ["unsat"] * claims
