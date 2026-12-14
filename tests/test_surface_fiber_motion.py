"""Numerical and movie regressions for the coupled macro study."""

import json
import shutil
import subprocess

import numpy as np
import pytest

from astrally.movie.project import sha256
from astrally.surface import fiber_calibration as calibration
from astrally.surface import fiber_contact as contact
from astrally.surface import fiber_stage as study
from astrally.surface import fiber_video as video
from astrally.surface import master


def test_crossing_with_clear_endpoints_and_one_pinned_end():
    grid = contact.Chart((0.0, 0.0), (1.0, 1.0), (2, 2))
    height = np.eye(2)
    line = np.array([[[0.0, 1.0, 0.6], [1.0, 0.0, 0.6]]])
    radius = np.full((1, 2), 0.1)
    gaps, _, _ = grid.gaps(line, height, radius)
    np.testing.assert_allclose(gaps, [0.5, 0.5, -0.5])
    with pytest.raises(ValueError, match="fixed segment"):
        grid.clear(line, height, radius, np.array([[True, True]]))
    assert grid.clear(line, height, radius, np.array([[True, False]])) == pytest.approx(1.0)
    assert line[0, 0, 2] == 0.6
    assert min(grid.gaps(line, height, radius)[0]) >= -1e-10


def test_grid_gap_is_tight_for_reverse_tapered_crossings():
    grid = contact.Chart((-1, -1), (0.5, 0.5), (6, 8))
    rng = np.random.default_rng(213)
    z = rng.uniform(size=grid.shape)
    hair = rng.uniform(-1, 1, size=(3, 8, 3))
    radius = rng.uniform(0, 0.1, hair.shape[:2])
    gap = grid.gaps(hair, z, radius)[0].min()
    assert grid.gaps(hair[:, ::-1], z, radius[:, ::-1])[0].min() == pytest.approx(gap)
    t = np.linspace(0, 1, 4001)
    dense = hair[:, :-1, None, :] + np.diff(hair, axis=1)[:, :, None, :] * t[:, None]
    width = radius[:, :-1, None] + np.diff(radius, axis=1)[:, :, None] * t
    ids, w = grid.mapping(dense[..., :2].reshape(-1, 2))
    sampled = dense[..., 2].ravel() - width.ravel() - (z.ravel()[ids] * w).sum(axis=1)
    assert -1e-10 <= sampled.min() - gap < 0.001
    with pytest.raises(ValueError, match="left"):
        grid.mapping(np.array([[3, 0]]))


def test_contact_exchanges_mass_weighted_displacements():
    grid = contact.Chart((0, 0), (1, 1), (3, 3))
    ids, w = grid.mapping(np.array([[1, 1], [1, 1]]))
    cloth = np.zeros(grid.shape)
    wh = np.array([2.0, 2.0])
    h = np.full(2, -0.3)
    count, response = contact.exchange(h, cloth, ids, w, wh, np.ones_like(cloth), np.zeros(2))
    assert count == 2 and response > 0
    np.testing.assert_allclose(h, cloth[1, 1])
    assert ((h + 0.3) / wh).sum() + cloth.sum() == pytest.approx(0.0)
    with pytest.raises(ValueError, match="anchors"):
        contact.support(
            cloth, np.ones_like(cloth), np.zeros_like(cloth), np.zeros_like(cloth), 0.01
        )


def test_pinned_boundary_tracks_animated_skin():
    grid = contact.Chart((0, 0), (0.002, 0.002), (8, 8))
    skin = np.zeros(grid.shape)
    sheet = skin + 0.00035
    line = np.array(
        [
            [
                [0.003, 0.005, 0.004],
                [0.005, 0.005, 0.003],
                [0.007, 0.005, 0.002],
                [0.009, 0.005, 0.0005],
            ]
        ]
    )
    frames = [(line, skin + i * 0.0006) for i in range(3)]
    opts = dict(thickness=0.0004, areal_density=0.15, substeps=8, follow_skin=True)

    def evaluate():
        return list(
            contact.solve(grid, line, np.full((1, 4), 0.00003), sheet, skin, skin, frames, **opts)
        )

    run = evaluate()
    for i, (h, c, _s, row) in enumerate(run):
        assert row["max_root_error_m"] == 0
        assert row["min_hair_gap_m"] >= -1e-10
        assert row["min_body_gap_m"] >= -1e-10
        assert h[0, 0, 2] == pytest.approx(0.004 + i * 0.0006)
        assert c[0, 0] == pytest.approx(0.00035 + i * 0.0006)
    assert run[-1][-1] == evaluate()[-1][-1]
    opts["friction"] = 1.01
    with pytest.raises(ValueError, match="inputs"):
        evaluate()


def test_reference_records_stay_separate_and_require_evidence(tmp_path):
    calibration.reference_masters(tmp_path)
    silk = master.load(tmp_path / "mulberry_s9.json")
    hair = master.load(tmp_path / "hair_shaft.json")
    assert dict(silk.properties())["warp_spacing"].value == pytest.approx(25.4 / 126)
    assert dict(hair.properties())["fiber_diameter"].value == 63
    with pytest.raises(ValueError, match="pinned"):
        calibration.calibrate(tmp_path / "mulberry_s9.json", tmp_path / "fit")
    with pytest.raises(ValueError, match="density"):
        study.stage(tmp_path, tmp_path / "stage", strands=4096, points=80)


def test_video_pin_and_missing_frames_fail_before_decoding(tmp_path):
    (tmp_path / "verification.json").write_text("{}")
    with pytest.raises(ValueError, match="digest"):
        video.verify_video(tmp_path, "bad-pin")
    (tmp_path / "render.json").write_text(
        json.dumps(dict(devices=["Metal"], width=2048, height=1080, fps=24, frames=[]))
    )
    with pytest.raises(ValueError, match="incomplete"):
        video.source_frames(tmp_path)


def test_moving_fine_lines_known_clean_reference():
    cv = pytest.importorskip("cv2")
    rng = np.random.default_rng(17)
    y, x = np.indices((256, 256))
    clean = np.float32(104 + 19 * np.sin(1.36 * x + 0.28 * y) + 13 * np.sin(0.16 * x + 0.11 * y))

    def capture(distance):
        truth = np.roll(clean, distance, axis=1)
        smooth = np.rint(cv.GaussianBlur(truth, (0, 0), 0.86))
        noisy = truth + rng.normal(0, 6, truth.shape).astype("f")
        return np.repeat(smooth[..., None], 3, axis=2), smooth, noisy

    center = capture(0)
    after = video.recover(center, [capture(-1), capture(1)])[..., 0].astype("f")
    assert np.abs(after - clean).mean() < np.abs(center[1] - clean).mean()
    assert video.block_ssim(after, clean) > video.block_ssim(center[1], clean)
    assert video.block_ssim(clean, clean) == pytest.approx(1.0)
    flat = np.full_like(clean, 64)
    rgb = np.repeat(flat[..., None], 3, axis=2)
    fixed = rgb, flat, flat
    assert np.array_equal(video.recover(fixed, [fixed]), rgb)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg"
)
def test_movie_roundtrip_and_corrupt_plate(tmp_path, monkeypatch):
    cv = pytest.importorskip("cv2")
    if "libx264rgb" not in subprocess.check_output(
        ["ffmpeg", "-hide_banner", "-encoders"], text=True
    ):
        pytest.skip("needs RGB x264")
    monkeypatch.setattr(video, "DIM", (192, 112))
    monkeypatch.setattr(video, "COUNT", 3)
    monkeypatch.setattr(video, "REGIONS", {"weave": (8, 8, 96, 96)})
    monkeypatch.setattr(video, "DETAIL_CROPS", [(8, 8, 96, 96)])
    source = tmp_path / "frames"
    source.mkdir()
    scene = tmp_path / "study.blend"
    scene.write_bytes(b"test scene fixture")
    rows = []
    y, x = np.indices((112, 192))
    for i in range(1, 4):
        image = np.stack((x + i * 3, y * 2, x + y + i), axis=-1).astype("uint8")
        clean = source / f"clean_{i:04}.png"
        raw = source / f"raw_{i:04}.png"
        assert cv.imwrite(str(clean), image) and cv.imwrite(str(raw), image.astype("uint16") * 257)
        rows.append(
            dict(frame=i, seconds=1, peak_rss=1, sha256=sha256(clean), raw_sha256=sha256(raw))
        )
    (source / "render.json").write_text(
        json.dumps(
            dict(
                devices=["fixture"],
                width=192,
                height=112,
                fps=24,
                scene_sha256=sha256(scene),
                frames=rows,
            )
        )
    )
    out = tmp_path / "delivery"
    receipt = video.finish(source, out)
    pin = receipt["verification_sha256"]
    assert video.verify_video(out, pin, source)["frames"] == 3
    raw.write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        video.verify_video(out, pin, source)
    (out / "silk-2k.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError, match="movie"):
        video.verify_video(out, pin)


def test_signed_contrast_rejects_superimposed_lines(monkeypatch):
    pytest.importorskip("cv2")
    from astrally.surface import fiber_contrast as fc

    monkeypatch.setattr(video, "DIM", (128, 128))
    center = fc.project(np.array([[0.0, 0.0, 0.0]]), 0.06)
    np.testing.assert_allclose(center, [[63.5, 63.5]])
    isolated = np.array([[[16.0, 64.0], [48.0, 64.0], [80.0, 64.0], [112.0, 64.0]]])
    ids, points = fc.probes(isolated)
    assert len(ids) == 1
    y = np.full((128, 128), 30, dtype="f")
    y[64] = 50
    assert fc.contrast(y, points)[0] == pytest.approx(20)
    assert len(fc.probes(np.repeat(isolated, 2, axis=0))[0]) == 0
    out = fc.summarize(np.array([[20.0, 5.0, 15.0, -5.0], [2.0, 0.0, 0.0, 0.0]]))
    assert out["strong"] == 1 and out["decoded"]["inverted"] == 1
    assert out["oidn"]["below_half"] == 1 and out["restored"]["below_half"] == 0


def test_metal_event_layout_and_constant_radiance():
    from astrally.surface.fiber_gpu import cosine_grid, packet

    model = dict(
        version="astrally.fiber-reflection-net/1",
        hidden=np.zeros((64, 10)),
        readout=np.zeros((65, 3)),
    )
    model["readout"][0] = np.log1p([0.2, 0.3, 0.4])
    wi, pdf = cosine_grid()
    wo = np.broadcast_to([0.0, 0.0, 1.0], wi.shape)
    net, events = packet(model, wi, wo, pdf)
    assert net.nbytes == 3340 and events.shape == (1080, 8)
    np.testing.assert_allclose(np.expm1(net[640:643]), [0.2, 0.3, 0.4], rtol=1e-6)
    np.testing.assert_allclose(events[:, 2] / events[:, 3], np.pi * (1 - 0.32**2), rtol=1e-6)
    np.testing.assert_allclose(events[:, 4:7], wo)
    with pytest.raises(ValueError, match="densities"):
        packet(model, wi, wo, -pdf)
    with pytest.raises(ValueError, match="unit"):
        packet(model, wi, wo * 2, pdf)


def test_metal_neural_and_importance_match_reference():
    import os

    from astrally.surface.fiber_gpu import cosine_grid, scatter
    from astrally.surface.fiber_scattering import predict

    if os.getenv("RUN_SURFACE_NATIVE_MATERIALS") != "1":
        pytest.skip("requires native Metal")
    rng = np.random.default_rng(55)
    model = dict(
        version="astrally.fiber-reflection-net/1",
        hidden=rng.uniform(-0.4, 0.4, (64, 10)),
        readout=rng.uniform(-0.02, 0.02, (65, 3)),
    )
    model["readout"][0] = [0.12, 0.19, 0.21]
    wi, pdf = cosine_grid(6, 8)
    wo = wi[::-1].copy()
    pdf[::2] = 0
    rgb, receipt = scatter(model, wi, wo, pdf)
    weights = np.divide(wi[:, 2], pdf, out=np.ones_like(pdf), where=pdf > 0)
    assert receipt["events"] == 48
    np.testing.assert_allclose(rgb, predict(model, wi, wo) * weights[:, None], atol=2e-6)
