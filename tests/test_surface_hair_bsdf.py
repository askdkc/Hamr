import math
import os
from dataclasses import replace

import numpy as np
import pytest

from astrally.surface.metal_curves import HAIR_CONFIG, HairStyle, measured_energy, render_strands

GPU = pytest.mark.skipif(os.getenv("ASTRALLY_TEST_METAL_CURVES") != "1", reason="needs Metal GPU")


def _fibre():
    return np.array(
        [
            [[-0.025, -0.06, 0.00, 0.004], [-0.017, 0.0, 0.01, 0.003], [-0.006, 0.06, 0.0, 0.002]],
            [
                [0.026, -0.064, 0.015, 0.004],
                [0.019, -0.003, 0.02, 0.004],
                [0.016, 0.071, 0.0, 0.002],
            ],
        ]
    )


def test_hair_packet_carries_linear_absorption_and_light_unit_vector():
    parameters = HairStyle(light_direction=(2.0, 0.0, -2.0), lobes="trt")
    data = HAIR_CONFIG.unpack(parameters.encoded())
    assert data[:4] == pytest.approx((0.065, 0.31, 0.76, 1.55))
    assert math.hypot(*data[8:11]) == pytest.approx(1.0)
    assert data[-4:-2] == (1, 4)
    assert HAIR_CONFIG.size == 80


@pytest.mark.parametrize(
    "changes",
    [
        {"longitudinal": 0.0},
        {"azimuthal": 1.1},
        {"absorption": (-1.0, 0.0, 0.0)},
        {"ior": 1.0},
        {"light_direction": (0.0, 0.0, 0.0)},
        {"light_power": float("nan")},
        {"aspect": 0.75},
        {"ellipse_roll_deg": 1.0},
        {"model": "unknown"},
    ],
)
def test_invalid_physical_controls_do_not_reach_native(changes):
    with pytest.raises(ValueError):
        replace(HairStyle(), **changes).encoded()


def test_guard_rejects_damaged_quadrature():
    with pytest.raises(RuntimeError, match="size"):
        measured_energy(b"\x00" * 16)


def _render(path, hair):
    render = render_strands(_fibre(), np.array([101, 203]), path, width=128, height=128, hair=hair)
    raw = np.fromfile(path / "radiance.rgba32le", dtype="<f4").reshape(128, 128, 4)
    assert render["triangles"] == 0 and render["device"]
    assert np.isfinite(raw).all()
    energy = render["hair"]["angular_energy"]["max_estimated_integral"]
    assert 0 < energy < 1.025, energy
    return render, raw


@GPU
def test_gpu_scattering_total_is_sum_and_zero_light_is_black(tmp_path):
    base = HairStyle(light_direction=(-0.3, 0.1, -0.95), absorption=(0.014, 0.24, 0.62))
    all_proof, combined = _render(tmp_path / "all", base)
    total = np.zeros_like(combined[..., :3])
    for lobe in ("r", "tt", "trt", "tail"):
        _, isolated = _render(tmp_path / lobe, replace(base, lobes=lobe))
        assert np.any(isolated[..., :3] > 0), lobe
        assert np.array_equal(isolated[..., 3], combined[..., 3])
        total += isolated[..., :3]
    assert np.allclose(total, combined[..., :3], atol=2e-7, rtol=2e-6)
    dark, zero = _render(tmp_path / "dark", replace(base, light_power=0.0))
    assert np.all(zero[..., :3] == 0)
    assert dark["strand_id_raster_sha256"] == all_proof["strand_id_raster_sha256"]


@GPU
def test_gpu_roughness_and_orientation_change_radiance_not_geometry(tmp_path):
    model = HairStyle(longitudinal=0.17, azimuthal=0.45)
    ref, a = _render(tmp_path / "base", model)
    _, b = _render(tmp_path / "longitude", replace(model, longitudinal=0.54))
    _, c = _render(tmp_path / "azimuth", replace(model, azimuthal=0.68))
    hr, d = _render(tmp_path / "ellipse", replace(model, model="huang-inspired", aspect=0.55))
    _, e = _render(
        tmp_path / "roll",
        replace(model, model="huang-inspired", aspect=0.55, ellipse_roll_deg=55.0),
    )
    assert ref["hair_model"] == "chiang-direct"
    assert hr["hair_model"] == "huang-inspired-direct"
    assert all(np.array_equal(a[..., 3], x[..., 3]) for x in (b, c, d, e))
    assert all(np.mean(np.abs(a[..., :3] - x[..., :3])) > 1e-5 for x in (b, c, d))
    assert np.mean(np.abs(d[..., :3] - e[..., :3])) > 1e-5


@GPU
@pytest.mark.parametrize("model", ["chiang", "huang-inspired"])
def test_gpu_clear_fibre_is_neutral_and_bounded_at_roughness_boundary(tmp_path, model):
    _, view = _render(
        tmp_path / model,
        HairStyle(model=model, absorption=(0.0, 0.0, 0.0), longitudinal=0.08, azimuthal=0.10),
    )
    assert np.array_equal(view[..., 0], view[..., 1]) and np.array_equal(view[..., 1], view[..., 2])


def test_transport_flags_remain_inside_existing_wire_record():
    base = HairStyle()
    assert HAIR_CONFIG.unpack(base.encoded())[-2:] == (0, 0)
    assert HAIR_CONFIG.unpack(replace(base, transport="shadow").encoded())[-2:] == (1, 0)
    assert HAIR_CONFIG.unpack(replace(base, transport="one-bounce", transport_rays=32).encoded())[
        -2:
    ] == (2, 32)
    for controls in ({"transport": "fake"}, {"transport_rays": 3}):
        with pytest.raises(ValueError):
            replace(base, **controls).encoded()


@GPU
def test_inter_fibre_rays_reduce_direct_and_restore_indirect_without_changing_geometry(tmp_path):
    # Parallel, offset strands separate by roughly a fibre diameter; far back
    # lighting means some, but not all, primary hits see a neighbouring blocker.
    fibre = np.array(
        [[-0.004, -0.04, 0.0, 0.004], [-0.004, 0.00, 0.0, 0.004], [-0.004, 0.04, 0.0, 0.004]]
    )
    pair = np.stack([fibre, fibre + np.array([0.007, 0.0, -0.009, 0.0])])
    base = HairStyle(light_direction=(0.53, 0.08, -0.84), longitudinal=0.43, azimuthal=0.55)
    common = dict(width=128, height=128, samples=4)

    def run(name, hair, geometry=pair, ids=(101, 203)):
        dst = tmp_path / name
        proof = render_strands(geometry, np.asarray(ids), dst, hair=hair, **common)
        raw = np.fromfile(dst / "radiance.rgba32le", dtype="<f4").reshape(128, 128, 4)
        return raw, proof

    direct, d = run("direct", base)
    shadow, s = run("shadow", replace(base, transport="shadow"))
    method = replace(base, transport="one-bounce", transport_rays=64)
    bounce, b = run("bounce", method)
    black, _ = run("black", replace(method, light_power=0))
    one_shadow, _ = run("one-shadow", replace(base, transport="shadow"), pair[:1], (101,))
    one_bounce, _ = run("one-bounce", method, pair[:1], (101,))
    assert (
        d["strand_id_raster_sha256"] == s["strand_id_raster_sha256"] == b["strand_id_raster_sha256"]
    )
    assert np.all(shadow[..., :3] <= direct[..., :3] + 2e-7)
    assert np.max(direct[..., :3] - shadow[..., :3]) > 1e-4
    assert np.all(bounce[..., :3] + 2e-7 >= shadow[..., :3])
    assert np.max(bounce[..., :3] - shadow[..., :3]) > 1e-5
    assert np.array_equal(one_shadow, one_bounce)
    assert np.all(black[..., :3] == 0)


def test_multiple_bounce_wire_mode():
    config = HairStyle(transport="path", transport_rays=32)
    assert HAIR_CONFIG.unpack(config.encoded())[-2:] == (3, 32)


@GPU
def test_curve_path_visibility_positive_contribution_and_repeatability(tmp_path):
    strand = np.array([[-0.004, y, 0.0, 0.004] for y in (-0.04, 0, 0.04)])
    base = HairStyle(light_direction=(0.53, 0.08, -0.84), longitudinal=0.43, azimuthal=0.55)
    geometry = np.stack([strand, strand + [0.007, 0, -0.009, 0]])

    def trace(name, mode, power=1.0):
        dest = tmp_path / name
        hair = replace(base, transport=mode, light_power=power)
        proof = render_strands(geometry, np.array([81, 56]), dest, width=96, height=96, hair=hair)
        raw = np.fromfile(dest / "radiance.rgba32le", dtype="<f4").reshape(-1, 4)
        return proof, raw

    shadow, a = trace("shadow", "shadow")
    path, b = trace("path", "path")
    _, c = trace("repeat", "path")
    _, zero = trace("zero", "path", 0.0)
    assert path["max_inter_fibre_bounces"] == 4
    assert path["strand_id_raster_sha256"] == shadow["strand_id_raster_sha256"]
    assert np.array_equal(b, c)
    assert (b >= a - 1e-6).all() and (b > a + 1e-5).any()
    assert not zero[:, :3].any()
