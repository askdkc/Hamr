import os
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from astrally.surface.groom_ir import generate, lod, normalize_profile
from astrally.surface.metal_curves import (
    PACKET,
    HairStyle,
    guide_follow,
    pack_curves,
    render_strands,
)


def _strands():
    return np.array(
        [
            [[-0.06, -0.07, 0.0, 0.004], [-0.03, 0.0, 0.02, 0.003], [0.0, 0.07, 0.0, 0.001]],
            [[0.03, -0.065, 0.04, 0.005], [0.04, 0.0, 0.05, 0.004], [0.075, 0.08, 0.0, 0.002]],
        ]
    )


def test_packet_preserves_radii_and_strand_ids_and_does_not_join_adjacent_strands():
    data = pack_curves(_strands(), np.array([0, 17], dtype=np.uint32), 640, 480, 0)
    assert len(data) == 80 + 6 * 16 + 4 * 8
    header = PACKET.unpack_from(data)
    assert header[:3] == (b"ASTCV001", 6, 4)
    assert header[-4:-2] == (640, 480)
    radii = np.frombuffer(data, "<f4", count=6, offset=80 + 6 * 12)
    assert radii == pytest.approx(_strands()[..., 3].ravel())
    starts, ids = np.frombuffer(data, "<u4", offset=80 + 6 * 16).reshape(2, 4)
    assert starts.tolist() == [0, 1, 3, 4]
    assert ids.tolist() == [0, 0, 17, 17]


def test_cubic_packet_repeats_both_end_controls_without_creating_cross_strand_segments():
    authored = _strands()
    data = pack_curves(authored, np.array([0, 17]), 480, 480, 0, smooth=True)
    header = PACKET.unpack_from(data)
    assert header[:3] == (b"ASTCV001", 10, 4)
    assert header[-1] == 1
    xyz = np.frombuffer(data, "<f4", count=30, offset=80).reshape(2, 5, 3)
    radii = np.frombuffer(data, "<f4", count=10, offset=80 + 30 * 4).reshape(2, 5)
    assert xyz == pytest.approx(authored[:, [0, 0, 1, 2, 2], :3])
    assert radii == pytest.approx(authored[:, [0, 0, 1, 2, 2], 3])
    starts, ids = np.frombuffer(data, "<u4", offset=80 + 10 * 16).reshape(2, 4)
    assert starts.tolist() == [0, 1, 5, 6]
    assert ids.tolist() == [0, 0, 17, 17]


@pytest.mark.parametrize("ids", [[0, 0], [-1, 11], [0, 0xFFFFFFFF], [1.2, 2.0]])
def test_bad_visibility_ids_are_refused(ids):
    with pytest.raises(ValueError, match="ID"):
        pack_curves(_strands(), np.array(ids), 640, 480, 0)


def test_zero_length_segment_is_refused_after_narrowing():
    data = _strands()
    data[0, 1, :3] = data[0, 0, :3]
    with pytest.raises(ValueError, match="control points"):
        pack_curves(data, np.array([0, 17]), 640, 480, 0)


def test_reframe_does_not_change_curve_geometry():
    ids = np.array([0, 17])
    a = pack_curves(_strands(), ids, 480, 480, 0)
    b = pack_curves(_strands(), ids, 480, 480, 32)
    assert a[:80] != b[:80]
    assert a[80:] == b[80:]


def test_pinned_blender_orthographic_view_validation():
    data = pack_curves(_strands(), np.array([0, 17]), 768, 768, 0, framing=([0.4, 0.2, 0.1], 1.5))
    assert PACKET.unpack_from(data)[3:7] == pytest.approx((0.4, 0.2, 0.1, 0.75))
    with pytest.raises(ValueError, match="zero yaw"):
        pack_curves(_strands(), np.array([0, 17]), 768, 768, 1, framing=([0.4, 0.2, 0.1], 1.5))


@pytest.mark.skipif(os.getenv("ASTRALLY_TEST_METAL_CURVES") != "1", reason="requires Metal GPU")
def test_true_metal_curve_geometry_on_hardware(tmp_path: Path):
    proof = render_strands(
        _strands(), np.array([0, 17]), tmp_path / "fixture", width=480, height=360
    )
    assert proof["command_status"] == "completed"
    assert proof["triangles"] == 0 and proof["curve_segments"] == 4
    assert proof["visible_strand_count"] == 2
    assert proof["hit_pixels"] > 100


def _fixture_pose():
    profile = normalize_profile({"id": "test", "length_mm": 120, "diameter_mm": 1.8})
    rest = generate(profile, styles=2, simulations=4, strands=12)
    pose = generate(profile, styles=2, simulations=4, strands=12, phase=0.2)
    return rest, pose


def test_guide_follow_preserves_fibre_identity_and_matches_independent_pose():
    rest, pose = _fixture_pose()
    selected = lod(rest, "mid")
    expected, packet = guide_follow(rest, pose, selected)
    assert np.array_equal(expected[..., 3], rest.strands[selected, ..., 3])
    assert not np.array_equal(expected[..., :3], rest.strands[selected, ..., :3])
    assert np.allclose(pose.strands[selected], expected, atol=1e-8)
    assert packet.startswith(b"ASTMV001")
    points = len(selected) * rest.strands.shape[1]
    upstream_controls = np.frombuffer(packet[-points * 4 :], dtype="<u4")
    starts = upstream_controls[:: rest.strands.shape[1]]
    assert np.array_equal(starts, rest.render_parent[selected] * rest.strands.shape[1])


def test_guide_follow_rejects_wrong_parent_and_nonmatching_fibre_shape():
    rest, pose = _fixture_pose()
    selected = lod(rest, "near")
    with pytest.raises(ValueError, match="lineage"):
        guide_follow(rest, replace(pose, render_parent=np.roll(pose.render_parent, 1)), selected)
    strand_data = pose.strands.copy()
    strand_data[0, 1, 0] += 0.002
    with pytest.raises(ValueError, match="owning guide"):
        guide_follow(rest, replace(pose, strands=strand_data), selected)


@pytest.mark.skipif(os.getenv("ASTRALLY_TEST_METAL_CURVES") != "1", reason="requires Metal GPU")
def test_native_curve_build_uses_gpu_deformation_and_rejects_bad_offsets(tmp_path):
    rest, pose = _fixture_pose()
    chosen = lod(rest, "near")
    data, packet = guide_follow(rest, pose, chosen)
    opts = dict(width=240, height=256)
    proof = render_strands(data, rest.strand_ids[chosen], tmp_path / "valid", motion=packet, **opts)
    evidence = proof["gpu_guide_follow"]
    assert evidence["feeds_curve_acceleration_structure"]
    assert evidence["max_abs_error_m"] < 2e-7
    fault = bytearray(packet)
    location_of_first_child_offset = 16 + pose.sim_guides.shape[0] * pose.sim_guides.shape[1] * 12
    fault[location_of_first_child_offset : location_of_first_child_offset + 4] = np.asarray(
        [0.5], dtype="<f4"
    ).tobytes()
    with pytest.raises(RuntimeError, match="diverges"):
        render_strands(data, rest.strand_ids[chosen], tmp_path / "bad", motion=fault, **opts)
    assert not (tmp_path / "bad").exists()


def test_coverage_uses_only_native_header_and_is_bounded():
    a = pack_curves(_strands(), np.array([0, 17]), 768, 768, 0)
    b = pack_curves(_strands(), np.array([0, 17]), 768, 768, 0, samples=16)
    assert PACKET.unpack_from(a)[-2] == 0
    assert PACKET.unpack_from(b)[-2] == 16
    assert a[80:] == b[80:]
    for width, height, samples in [(64, 64, 8), (2048, 2048, 16)]:
        with pytest.raises(ValueError, match="coverage"):
            pack_curves(_strands(), np.array([0, 17]), width, height, 0, samples=samples)


@pytest.mark.skipif(os.getenv("ASTRALLY_TEST_METAL_CURVES") != "1", reason="requires Metal GPU")
def test_smooth_optical_curve_uses_gpu_guides_without_changing_authored_control_count(tmp_path):
    rest, pose = _fixture_pose()
    chosen = lod(rest, "near")
    authored, packet = guide_follow(rest, pose, chosen)
    proof = render_strands(
        authored,
        rest.strand_ids[chosen],
        tmp_path / "smooth",
        motion=packet,
        width=160,
        height=160,
        hair=HairStyle(),
    )
    assert proof["primitive"] == "round-catmull-rom-curve"
    assert proof["authored_control_points"] == len(chosen) * authored.shape[1]
    assert proof["control_points"] == proof["authored_control_points"] + 2 * len(chosen)
    assert proof["gpu_guide_follow"]["control_points"] == proof["control_points"]
    assert proof["gpu_guide_follow"]["max_abs_error_m"] < 2e-7
