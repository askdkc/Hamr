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


@pytest.mark.parametrize("count", [1, 31, 32, 33, 2049])
def test_trace_distance_matches_float64_even_at_ties(gpu, count):
    from astrally.core.portrait_qa import _distance

    rng = np.random.default_rng(12)
    a = rng.uniform(-1024, 4096, (531, 2))
    b = rng.uniform(-1024, 4096, (count, 2))
    if count > 3:
        # Distinct in float64, coincident in float32. Include exact repetitions too.
        a[0] = [4000, 4000]
        b[:4] = a[0] + np.array([[0, 1e-6], [0, 1e-6], [1e-7, 0], [0, -1e-8]])
    for target in (b, b[::-1]):
        np.testing.assert_array_equal(
            _distance(a, target, device="metal"), _distance(a, target, device="cpu")
        )


@pytest.mark.parametrize("shape", [(1, 1), (257, 1), (32, 32), (281, 1051)])
def test_rgba_fit_preserves_paste_alpha_bounds_and_tile_order(gpu, shape):
    from astrally.production.fit import _initial_score

    a, b = np.random.default_rng(15).integers(0, 256, (2, *shape, 4), dtype=np.uint8)
    for rgb, alpha in [(b, a), (a, b)]:
        other = rgb.copy()
        other[..., 3] = alpha[..., 3]
        if min(shape) > 4:
            a[:2, :, 3] = other[:2, :, 3] = 0
            a[:, :3, 3] = other[:, :3, 3] = 0
        pair = Image.fromarray(a), Image.fromarray(other)
        assert _initial_score(*pair, device="metal") == _initial_score(*pair, device="cpu")


@pytest.mark.parametrize("shape", [(1, 37), (65, 1), (17, 29), (261, 253)])
def test_id_pass_metrics_and_diagnostic_pixels(gpu, shape):
    from astrally.production.inspect import _emission_ids

    rng = np.random.default_rng(73)
    rgb = rng.integers(0, 256, (*shape, 3), dtype=np.uint8)
    rgb.reshape(-1, 3)[:4] = [[127] * 3, [128] * 3, [1, 255, 255], [0, 0, 255]]
    np.testing.assert_array_equal(
        _emission_ids(rgb, device="metal"), _emission_ids(rgb, device="cpu")
    )
    ref = rng.integers(0, 4, shape, dtype=np.uint8)
    ref.flat[0] = 255
    got = np.roll(ref, 3)
    for label in (None, 0, 2, 255):
        assert contours.compare_ids(ref, got, label=label, device="metal") == contours.compare_ids(
            ref, got, label=label, device="cpu"
        )
    np.testing.assert_array_equal(
        contours.overlay_pixels(ref, got, device="metal"),
        contours.overlay_pixels(ref, got, device="cpu"),
    )


def test_unavailable_or_failed_gpu_preserves_all_comparisons(monkeypatch):
    from astrally.core.portrait_qa import _distance
    from astrally.production.fit import _initial_score
    from astrally.production.inspect import _emission_ids

    rgb = np.random.default_rng(2).integers(0, 256, (260, 257, 3), dtype=np.uint8)
    a = Image.fromarray(rgb).convert("RGBA")
    b = a.copy()
    b.putpixel((34, 16), (0, 1, 2, 3))
    ref = _emission_ids(rgb, device="cpu")
    got = np.roll(ref, 1)
    points = np.arange(1600.0).reshape(-1, 2)
    for run in (
        lambda d: _distance(points, points + 0.125, device=d),
        lambda d: _initial_score(a, b, device=d),
        lambda d: _emission_ids(rgb, device=d),
        lambda d: contours.compare_ids(ref, got, device=d),
        lambda d: contours.overlay_pixels(ref, got, device=d),
    ):
        monkeypatch.setattr(compute, "_host", lambda: None)
        expected = run("cpu")
        np.testing.assert_equal(run("auto"), expected)
        with pytest.raises(ValueError, match="Metal unavailable"):
            run("metal")
        monkeypatch.setattr(compute, "_host", lambda: SimpleNamespace(compute=lambda *args: 5))
        np.testing.assert_equal(run("auto"), expected)
        with pytest.raises(ValueError, match="status 5"):
            run("metal")


def test_sample_lines_matches_individual_segments():
    from astrally.core.portrait_qa import sample_lines

    rng = np.random.default_rng(12)
    lines = [
        rng.uniform(-60, 180, (67, 2)),
        np.array([[0.0, 0.0], [1.5, 2.0], [3.0, 4.0], [7.0, 1.0]]),
        np.array([[1.0, 3.0], [1.0, 3.0], [1.0, 7.0], [2.0, 7.0]]),
    ]
    expected = []
    for points in lines:
        for a, b in zip(points, points[1:], strict=False):
            expected.append(np.linspace(a, b, max(1, round(np.linalg.norm(b - a))), endpoint=False))
        expected.append(points[-1:])
    np.testing.assert_array_equal(sample_lines(lines), np.concatenate(expected))


def test_bidirectional_trace_on_raster_order_boundary(gpu):
    from astrally.core.portrait_qa import contour, trace_distance

    mask = np.zeros((600, 900), bool)
    mask[12:589, 15:872] = True
    lines = [[[14.5, 12.5], [872.5, 12.5], [872.5, 588.5], [14.5, 588.5], [14.5, 12.5]]]
    edge = contour(mask)
    assert trace_distance(lines, edge, device="metal") == trace_distance(lines, edge, device="cpu")


def test_many_ties_keep_exact_distance_and_per_axis_margin(gpu):
    from astrally.core.portrait_qa import _distance, trace_distance

    a = np.full((128, 2), 4096.0)
    b = a + np.arange(128)[:, None] * 1e-7
    np.testing.assert_array_equal(
        _distance(a, b[::-1], device="metal"), _distance(a, b[::-1], device="cpu")
    )
    lines = [[[0, 0], [10, 0]]]
    edges = np.array([[5.0, 1.0], [5.0, 2.0], [12.0, 0.0]])
    actual = trace_distance(lines, edges, margin=[1, 1], device="metal")
    assert actual == trace_distance(lines, edges[:1], device="cpu")
