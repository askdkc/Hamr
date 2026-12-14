import argparse
from dataclasses import replace

import numpy as np
import pytest

from astrally.surface import groom_ir as g


def sample(**kwargs):
    return g.generate(g.normalize_profile({}), **kwargs)


def test_increasing_render_count_preserves_identity_geometry_and_lineage():
    lo = sample(strands=96)
    hi = sample(strands=288)
    np.testing.assert_array_equal(lo.strands, hi.strands[:96])
    np.testing.assert_array_equal(lo.strand_ids, hi.strand_ids[:96])
    np.testing.assert_array_equal(lo.render_parent, hi.render_parent[:96])
    np.testing.assert_array_equal(lo.sim_guides, hi.sim_guides)


def test_nested_lod_preserves_every_simulation_guide():
    p = sample(strands=800)
    near, mid, far = [g.lod(p, key) for key in ("near", "mid", "far")]
    assert set(far) < set(mid) < set(near)
    for index in near, mid, far:
        assert set(p.render_parent[index]) == set(range(len(p.sim_guides)))
    for v, expected in [(200, "near"), (199.9, "mid"), (80, "mid"), (79.9, "far")]:
        assert g.tier_for_distance(v) == expected
    with pytest.raises(ValueError, match="projected"):
        g.tier_for_distance(0)


def test_guide_phase_preserves_roots_and_moves_only_guide_descendants():
    a = sample(phase=0)
    b = sample(phase=0.6)
    np.testing.assert_array_equal(a.styles, b.styles)
    np.testing.assert_array_equal(a.sim_guides[:, 0], b.sim_guides[:, 0])
    np.testing.assert_array_equal(a.strands[:, 0], b.strands[:, 0])
    np.testing.assert_array_equal(a.strand_ids, b.strand_ids)
    assert not np.array_equal(a.sim_guides[:, -1], b.sim_guides[:, -1])
    np.testing.assert_allclose(
        (b.sim_guides - a.sim_guides)[a.render_parent], b.strands - a.strands, atol=1e-9
    )


def test_manifest_packet_round_trip_and_changed_digest(tmp_path):
    parser = argparse.ArgumentParser()
    g.register(parser.add_subparsers(dest="op"))
    folder = tmp_path / "groom"
    args = parser.parse_args(["groom", "generate", str(folder), "--strands", "128"])
    assert args.func(args) == 0
    manifest, packet, path = g.verified(folder)
    assert manifest["control_point_bytes"] == sum(
        x.nbytes for x in [packet.styles, packet.sim_guides, packet.strands]
    )
    assert np.all(packet.strands[:, -1, 3] < packet.strands[:, 0, 3])
    path.write_bytes(path.read_bytes()[:-1] + b"\xff")
    with pytest.raises(ValueError, match="digest mismatch"):
        g.verified(folder)


def test_duplicate_ids_or_invalid_parent_refuse_packet(tmp_path):
    p = sample()
    path = tmp_path / "test.astrgroom"
    ids = p.strand_ids.copy()
    ids[0] = ids[1]
    with pytest.raises(ValueError, match="duplicate"):
        g.write_packet(path, replace(p, strand_ids=ids))
    assert not path.exists()
    parents = p.render_parent.copy()
    parents[0] = len(p.sim_guides)
    with pytest.raises(ValueError, match="parent"):
        g.write_packet(path, replace(p, render_parent=parents))


def test_reject_unbounded_number_of_points_and_unsupported_topologies():
    with pytest.raises(ValueError, match="point budget"):
        sample(strands=1_000_000_000)
    for kind in ["mesh_clumps", "ribbon_clusters"]:
        with pytest.raises(ValueError, match="does not replace"):
            g.normalize_profile({"representation": kind})


def test_custom_style_guides_are_preserved_exactly():
    authored = np.array([[[0.0, 0.0, 0.0], [0.0, 0.1, 0.0], [0.0, 0.2, 0.0], [0.1, 0.3, 0.0]]])
    p = sample(authored_xyz=authored)
    np.testing.assert_array_equal(p.styles[..., :3], authored)
