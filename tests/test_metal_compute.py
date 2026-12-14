"""Hardware parity checks and portable fallback coverage for Astrally compute."""

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from astrally.core import gpu_profiles
from astrally.harness.comparison import similarity
from astrally.production import contours
from astrally.scripts import compute
from astrally.surface import dynamics, groom_ir


def test_mac_arm_is_not_raspberry_pi(monkeypatch):
    monkeypatch.setattr(gpu_profiles.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(gpu_profiles.platform, "system", lambda: "Darwin")
    assert gpu_profiles.auto_detect_profile() in {"desktop", "cloud"}


def test_no_gpu_preserves_cpu_and_strict_request_fails(monkeypatch):
    monkeypatch.setattr(compute, "_host", lambda: None)
    a, b = Image.new("L", (257, 256), 27), Image.new("RGB", (257, 256), "red")
    assert similarity(a, b) == similarity(a, b, device="cpu")
    with pytest.raises(ValueError, match="Metal unavailable"):
        similarity(a, b, device="metal")
    packet = groom_ir.generate(groom_ir.normalize_profile({}), 4, 32, 64)
    report = {}
    auto = list(dynamics.frames(packet, count=2, report=report))
    cpu = list(dynamics.frames(packet, count=2, device="cpu"))
    assert report["device"] == "cpu"
    np.testing.assert_array_equal(cpu[-1].strands, auto[-1].strands)


def test_failed_command_never_publishes_partial_output(monkeypatch):
    monkeypatch.setattr(compute, "_host", lambda: SimpleNamespace(compute=lambda *args: 5))
    a = Image.new("RGB", (256, 256), "red")
    assert similarity(a, a) == 1.0
    with pytest.raises(ValueError, match="status 5"):
        similarity(a, a, device="metal")


@pytest.fixture(scope="module")
def gpu():
    if compute._host() is None:
        pytest.skip("requires a live Apple silicon Metal device")


@pytest.mark.parametrize("shape", [(1, 1), (1, 11), (48, 33), (257, 260)])
def test_exact_ssim_and_replicated_border(gpu, shape):
    pair = np.random.default_rng(18).integers(0, 256, (2, *shape, 3), dtype=np.uint8)
    a, b = map(Image.fromarray, pair)
    assert similarity(a, b, device="metal") == similarity(a, b, device="cpu")


@pytest.mark.parametrize("shift", [1, 3, 16, 17, 53])
def test_exact_nearest_distance_including_distant_pixels(gpu, shift):
    source = np.zeros((96, 135), dtype=bool)
    source[0:80, 0] = True
    source[11:30, 25:58] = True
    source[16:19, 27:29] = False
    source[-1, -1] = True
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(source, 1), (3, 3))
    edges = contours._contour(source)
    np.testing.assert_array_equal(edges, source & ~windows.all(axis=(2, 3)))
    target = np.roll(edges, shift, axis=1)
    cpu = contours._mean_distance(edges, target, device="cpu")
    assert contours._mean_distance(edges, target, device="metal") == cpu


@pytest.mark.parametrize("points", [4, 16, 33, 128])
def test_guide_sizes_pins_and_sphere(gpu, points):
    xyz = np.zeros((2, points, 3))
    xyz[:, :, 1] = -np.linspace(0, 0.12, points)
    packet = groom_ir.generate(groom_ir.normalize_profile({}), 2, 4, 10, xyz)
    options = dict(count=3, sphere=(0.008, -0.115, 0, 0.012), rest_strength=0.2)
    reference = dynamics.frames(packet, device="cpu", **options)
    actual = dynamics.frames(packet, device="metal", **options)
    for a, b in zip(reference, actual, strict=True):
        np.testing.assert_array_equal(b.sim_guides[:, :2], packet.sim_guides[:, :2])
        np.testing.assert_array_equal(b.strands[:, :2], packet.strands[:, :2])
        np.testing.assert_allclose(b.sim_guides, a.sim_guides, atol=1e-5, rtol=0)
        np.testing.assert_allclose(b.strands, a.strands, atol=1e-5, rtol=0)


@pytest.mark.parametrize("correction", [0, -0.13])
def test_fusion_preserves_exact_surface_and_topology(gpu, correction):
    from astrally.production.volume import View, fuse

    y, x = np.mgrid[-60:60, -48:48]
    alpha = np.clip(40.1 - np.hypot(x, y), 0, 1)
    views = {
        "front": View(azimuth=0),
        "side": View(azimuth=90),
        "crop": View(azimuth=28, elevation=-13, crop=True, width=0.67),
    }
    masks = dict.fromkeys(views, alpha)
    args = (views, masks, [0, 0, 0], 1.05, 42, {"crop": correction * (x > 10)})
    assert fuse(*args, device="cpu") == fuse(*args, device="metal")


def test_native_probe_reads_back_known_values(gpu):
    assert compute.probe() == compute._host().device_name


def test_audit_covers_bundled_tools():
    import json
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    inventory = subprocess.check_output([sys.executable, "-m", "astrally.cli", "blender", "--list"])
    support = (root / "docs/Metal.md").read_text(encoding="utf-8")
    for tool in json.loads(inventory)["tools"]:
        assert tool in support, f"Missing Metal audit for {tool}"
