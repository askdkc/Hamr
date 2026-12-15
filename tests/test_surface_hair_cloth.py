from pathlib import Path

import numpy as np
import pytest

from astrally.movie.project import sha256
from astrally.surface import groom_ir as gr
from astrally.surface import hair_cloth as hc


def small():
    profile = gr.normalize_profile(
        {"guide_points": 6, "length_mm": 130.0, "diameter_mm": 0.25, "curl": 0.25}
    )
    return gr.generate(profile, styles=2, simulations=4, strands=12)


def panel(p):
    return hc.cloth_data(hc.demo_panel(p))


def test_contact_shared_projection_balances_mass_and_respects_pins():
    h = np.array([[0.0, 0.0, 0.006], [0.2, 0, 0.005]])
    c = np.array([[0.0, 0.0, 0.0], [1.0, 0, 0.0], [0.0, 1.0, 0.0]])
    init_h, init_c = h.copy(), c.copy()
    w = np.array([2.0, 0.0])
    v = np.array([0.5, 1.5, 0.0])
    ha = np.array([0.75, 0.25])
    cb = np.array([0.5, 0.35, 0.15])
    n = np.array([0.0, 0.0, 1.0])
    dh, dc = hc.solve_contact(h, c, np.arange(2), np.arange(3), ha, cb, w, v, n, 0.01)
    assert dh > 0 and dc > 0
    np.testing.assert_array_equal(h[1], init_h[1])
    np.testing.assert_array_equal(c[2], init_c[2])
    total = (h[0] - init_h[0]) / w[0] + ((c[:2] - init_c[:2]) / v[:2, None]).sum(axis=0)
    # Fixed supports absorb their missing fractions; all-free net is zero.
    amount = 0.01 / (np.dot(w, ha**2) + np.dot(v, cb**2))
    np.testing.assert_allclose(total, amount * (ha[0] - cb[:2].sum()) * n, atol=1e-12)
    a_all = np.array([2.0, 1.0])
    b_all = np.array([0.5, 1.5, 0.7])
    hf, cf = init_h.copy(), init_c.copy()
    hc.solve_contact(hf, cf, np.arange(2), np.arange(3), ha, cb, a_all, b_all, n, 0.01)
    np.testing.assert_allclose(
        ((hf - init_h) / a_all[:, None]).sum(axis=0) + ((cf - init_c) / b_all[:, None]).sum(axis=0),
        0,
        atol=1e-12,
    )
    gap = ((ha @ h - ha @ init_h) - (cb @ c - cb @ init_c)) @ n
    assert gap == pytest.approx(0.01)


def test_swept_contact_catches_fast_crossing_without_an_infinite_panel():
    tri = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    hit = hc.contact(np.array([0.3, 0.3, -0.05]), np.array([0.3, 0.3, 0.05]), tri, tri, 0.001)
    assert hit is not None
    assert hit[2] == pytest.approx(0.051)
    assert hit[1][2] > 0
    assert (
        hc.contact(np.array([1.0, 1.0, -0.1]), np.array([1.0, 1.0, 0.1]), tri, tri, 0.001) is None
    )


@pytest.mark.parametrize("attack", ["hair", "cloth"])
def test_coupling_moves_receiving_body_under_exclusive_source_force(attack):
    p = small()
    c = panel(p)
    acc = (
        dict(hair_accel=(0.0, 0.0, -3.5), cloth_accel=(0.0, 0.0, 0.0))
        if attack == "hair"
        else dict(hair_accel=(0.0, 0.0, 0.0), cloth_accel=(0.0, 0.0, 3.5))
    )

    def play(mode):
        return list(hc.simulate(p, c, frames=11, substeps=2, iterations=3, mode=mode, **acc))

    pair, one, off = (play(mode) for mode in hc.MODES)
    assert sum(row[-1]["contacts"] for row in pair) > 0
    assert any(
        row[-1]["cloth_correction_m"] > 0 and row[-1]["hair_correction_m"] > 0 for row in pair
    )
    assert all(row[-1]["cloth_correction_m"] == 0 for row in one)
    assert all(row[-1]["contacts"] == 0 for row in off)

    def difference(where, kind):
        a, b = pair[where][kind], off[where][kind]
        if kind == 0:
            return a.sim_guides - b.sim_guides
        return a - b

    if attack == "hair":
        assert np.max(np.abs(difference(-1, 1))) > 0.003
        np.testing.assert_array_equal(one[-1][1], off[-1][1])
    else:
        assert np.max(np.abs(difference(-1, 0))) > 0.003
    for h, cverts, _ in pair:
        np.testing.assert_array_equal(h.sim_guides[:, :2], p.sim_guides[:, :2])
        np.testing.assert_array_equal(cverts[c.pinned], c.vertices[c.pinned])
        np.testing.assert_array_equal(h.strand_ids, p.strand_ids)
        np.testing.assert_array_equal(h.strands[..., 3], p.strands[..., 3])


def test_panel_rejects_unanchored_and_degenerate_meshes():
    d = hc.demo_panel(small())
    with pytest.raises(ValueError, match="pins|anchor"):
        hc.cloth_data({**d, "pins": []})
    with pytest.raises(ValueError, match="degenerate"):
        hc.cloth_data({**d, "triangles": [[0, 0, 1], *d["triangles"][1:]]})


def test_export_receipts_refuse_changed_groom_packet_frame(tmp_path: Path):
    p = small()
    f = tmp_path / "rest.astrgroom"
    gr.write_packet(f, p)
    out = tmp_path / "no-contact"
    hc.save_run(p, sha256(f), hc.demo_panel(p), out, frames=2, mode="off")
    hc.verify(out)
    bad = out / "hair-001.astrgroom"
    bad.write_bytes(bad.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="changed contact frame"):
        hc.verify(out)


def test_native_projection_matches_reference_for_disjoint_contacts():
    import os

    if os.environ.get("RUN_METAL_CONTACT") != "1":
        pytest.skip("Metal device proof is opt-in")
    from astrally.surface.hair_cloth_gpu import Projector

    h = np.array([[0.0, 0.0, 0.004], [0.01, 0.005, 0.001], [0.21, 0.11, 0.002]])
    c = np.array(
        [
            [0.0, 0.0, 0.0],
            [0.01, 0.0, 0.0],
            [0.0, 0.02, 0.0],
            [0.2, 0.1, 0.0],
            [0.22, 0.1, 0.0],
            [0.2, 0.12, 0.0],
        ]
    )
    wh = np.array([0.0, 2.0, 0.7])
    wc = np.array([0.4, 0.0, 0.7, 0.2, 0.5, 0.9])
    contacts = [
        (
            np.array([0, 1]),
            np.array([0, 1, 2]),
            np.array([0.25, 0.75]),
            np.array([0.5, 0.3, 0.2]),
            np.array([0.0, 0.0, 1.0]),
            0.006,
        ),
        (
            np.array([2]),
            np.array([3, 4, 5]),
            np.array([1.0]),
            np.array([0.25, 0.25, 0.5]),
            np.array([0.0, 0.0, 1.0]),
            0.006,
        ),
    ]
    expected_h, expected_c = h.copy(), c.copy()
    for idx, face, a, b, n, target in contacts:
        deficit = target - (a @ expected_h[idx] - b @ expected_c[face]) @ n
        hc.solve_contact(expected_h, expected_c, idx, face, a, b, wh, wc, n, deficit)
    with Projector() as gpu, Projector() as second:
        assert gpu.lib is second.lib and gpu.handle != second.handle
        applied, dh, dc = gpu.project(h, c, wh, wc, contacts)
        assert gpu.dispatches == 1 and gpu.contacts == 2 and gpu.device
    assert applied == 2 and dh > 0 and dc > 0
    np.testing.assert_allclose(h, expected_h, rtol=1e-6, atol=1e-10)
    np.testing.assert_allclose(c, expected_c, rtol=1e-6, atol=1e-10)


def test_backing_follows_current_xy_with_occupied_holes_and_fixed_pins():
    raw = dict(
        version="astrally.cloth-backstop/1",
        x0=0.0,
        y0=0.0,
        dx=0.10,
        dy=0.10,
        nx=3,
        ny=2,
        values_z_m=[0.0, 0.1, None, 0.2, 0.3, None],
        clearance_m=0.01,
    )
    backing = hc.read_backstop(raw)
    np.testing.assert_allclose(
        backing.ceiling(np.array([[0.05, 0.05], [0.15, 0.07], [0.2, 0.10]])),
        [0.14, 0.09, 0.09],
        atol=1.0e-12,
    )
    assert np.isposinf(backing.ceiling(np.array([[-0.005, 0.04]]))[0])
    vertices = np.array([[0.05, 0.05, 0.20], [0.05, 0.05, 0.18], [-0.01, 0.03, 0.50]])
    mass = np.array([1.0, 0.0, 1.0])
    with pytest.raises(ValueError, match="fixed pin"):
        backing.check_pins(vertices, np.array([1]))
    backing.project(vertices, mass)
    np.testing.assert_allclose(vertices[:, 2], [0.14, 0.18, 0.50])
    vertices[0, 0] = 0.025
    hits, depth = backing.project(vertices, mass)
    assert hits == 1 and depth == pytest.approx(0.025)
    assert vertices[0, 2] == pytest.approx(0.115)
    with pytest.raises(ValueError, match="row-major"):
        hc.read_backstop({**raw, "values_z_m": [[0, 1], [2, 3]]})


def test_backstop_receipt_enforces_new_frames_without_editing_rest_patch(tmp_path):
    p = small()
    f = tmp_path / "rest.astrgroom"
    gr.write_packet(f, p)
    pane = hc.demo_panel(p)
    vertices = np.asarray(pane["vertices_m"])
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    # Pins at rest, positive z forcing crosses the backing on other free vertices.
    z = float(hi[2] + 0.0005)
    raw = dict(
        version="astrally.cloth-backstop/1",
        x0=float(lo[0] - 0.1),
        y0=float(lo[1] - 0.1),
        dx=0.5,
        dy=0.5,
        nx=2,
        ny=2,
        values_z_m=[z] * 4,
        clearance_m=0.0002,
    )
    out = tmp_path / "rigid"
    out_no = tmp_path / "unconstrained"
    kwargs = dict(frames=4, mode="off", hair_accel=(0.0, 0.0, 0.0), cloth_accel=(1.0, 0.0, 6.0))
    base = hc.save_run(p, sha256(f), pane, out_no, **kwargs)
    info = hc.save_run(p, sha256(f), pane, out, backing_record=raw, **kwargs)
    hc.verify(out)
    assert info["cloth_sha256"] == base["cloth_sha256"]
    assert info["frames"][0]["cloth_sha256"] == base["frames"][0]["cloth_sha256"]
    assert info["frames"][-1]["backstop_max_violation_m"] == 0
    assert sum(r["backstop_hits"] for r in info["frames"]) > 0
    final = np.asarray(hc.read_json(out / "cloth-003.json")["vertices_m"])
    other = np.asarray(hc.read_json(out_no / "cloth-003.json")["vertices_m"])
    assert np.max(other[:, 2] - final[:, 2]) > 0.005
    assert np.max(np.abs(vertices[:, 0] - final[:, 0])) > 0.001
    bad = out / "backstop.json"
    bad.write_bytes(bad.read_bytes() + b" ")
    with pytest.raises(ValueError, match="changed cloth backstop"):
        hc.verify(out)


def test_cpp_contact_search_preserves_moving_faces_and_impulses(monkeypatch):
    import os

    if os.environ.get("RUN_METAL_CONTACT") != "1":
        pytest.skip("requires the native contact projector")
    from astrally.surface.hair_cloth_gpu import Projector

    p = small()
    mesh = panel(p)

    def reference(_gpu, anchors, h, h0, c, c0, tri, cell, _mid, _radius, losses):
        for idx, a, _, found, best in hc.candidates(h, h0, c, c0, tri, anchors, cell):
            losses["candidates"] += len(found)
            if best is not None:
                yield idx, a, best

    with Projector() as gpu:

        def play():
            return list(
                hc.simulate(
                    p,
                    mesh,
                    frames=8,
                    substeps=2,
                    iterations=2,
                    cloth_accel=(0, 0, 1.0),
                    projector=gpu,
                )
            )

        actual = play()
        assert gpu.contacts > 0
        monkeypatch.setattr(hc, "_batch_contacts", reference)
        expected = play()
        for (hair, surface, metrics), (ref, cloth, stats) in zip(actual, expected, strict=True):
            assert metrics == stats
            np.testing.assert_array_equal(surface, cloth)
            np.testing.assert_array_equal(hair.sim_guides, ref.sim_guides)
            np.testing.assert_array_equal(hair.strands, ref.strands)
        with pytest.raises(ValueError, match="footprint"):
            gpu.scan(
                np.zeros((1, 3)),
                np.ones((1, 3)),
                np.array([0.002]),
                mesh.vertices[mesh.triangles],
                mesh.vertices[mesh.triangles],
                0.004,
            )
