"""Automatic costume meshes must have authored negative space and real scale controls."""

import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from astrally.blender_bridge.runner import resolve_blender
from astrally.movie.project import fingerprint, read_json
from astrally.surface.catalog import templates
from astrally.surface.garment_mesher import Fit, Mesh, build_ir, contact_patch, panel

ALL = [r["id"] for r in templates("garment")]


def part(ir, key):
    return next(p for p in ir["pieces"] if p["id"] == key)


@pytest.mark.parametrize("ident", ALL)
def test_actual_fitted_mesh_for_all_twenty_three_masters(ident):
    raw = build_ir(ident, Fit())
    assert raw["version"] == "astrally.garment-construction/1"
    assert len(raw["pieces"]) >= 4
    assert len({p["id"] for p in raw["pieces"]}) == len(raw["pieces"])
    for record in raw["pieces"]:
        vs = np.asarray(record["vertices"])
        fs = np.asarray(record["faces"])
        uvs = np.asarray(record["uvs"])
        assert fs.shape[1:] == (4,) and vs.shape[1:] == (3,)
        assert uvs.shape == (len(fs), 4, 2)
        assert len(fs) > 100
        assert set(np.unique(fs)) == set(range(len(vs)))
        assert np.isfinite(vs).all()
        assert record["thickness_m"] > 0.0
        assert uvs.min() == 0.0
        assert len(np.unique(vs[:, 0])) > 10
        if record["binding"] == "rigid":
            assert record["bevel_m"] > 0.0
            owners = []
            for span in record["bone_spans"]:
                assert span["bone"] in raw["bones"]
                start, stop = span["start_vertex"], span["stop_vertex"]
                assert start == len(owners) and start < stop <= len(vs)
                owners.extend([span["bone"]] * (stop - start))
            assert len(owners) == len(vs)
            assert all(len({owners[i] for i in face}) == 1 for face in fs)
        else:
            assert "bone_spans" not in record


def test_fit_values_are_geometric_and_byte_reproducible():
    standard = Fit()
    b = build_ir("kimono", standard)
    assert fingerprint(b) == fingerprint(build_ir("kimono", standard))
    altered = Fit(height_m=1.84, shoulder_width_m=0.47, waist_width_m=0.30, sleeve_scale=0.84)
    c = build_ir("kimono", altered)
    assert fingerprint(b) != fingerprint(c)
    bp, cp = (np.asarray(part(ir, "body-panels")["vertices"]) for ir in (b, c))
    assert np.max(cp[:, 2]) > np.max(bp[:, 2]) + 0.10
    assert np.ptp(cp[:, 0]) > np.ptp(bp[:, 0]) + 0.028
    bs, cs = (np.asarray(part(ir, "sleeves")["vertices"]) for ir in (b, c))
    assert not np.allclose(bs, cs)
    with pytest.raises(ValueError, match="opening_side"):
        Fit(opening_side="mirrored")


def test_side_slits_and_asymmetric_closure_are_missing_faces_not_materials():
    f = Fit()
    raw = build_ir("qipao", f)
    piece = part(raw, "body-panels")
    basic = Mesh()
    panel(basic, f, 0.285, 0.815, 0.005, vneck=0.009, shoulder=True, flare=0.124)
    assert len(piece["faces"]) <= len(basic.faces) - 25
    vs = np.asarray(piece["vertices"])
    faces = np.asarray(piece["faces"])
    q = vs[faces].mean(axis=1)
    # At the side-slit height neither bank bridges the real exposed opening.
    band = (q[:, 2] < 0.62) & (np.abs(q[:, 0]) > 0.20)
    assert not np.any(np.abs(q[band, 1]) < 0.011)
    a = np.asarray(part(raw, "asymmetric-opening")["vertices"])
    mirror = build_ir("qipao", Fit(opening_side="left"))
    b = np.asarray(part(mirror, "asymmetric-opening")["vertices"])
    assert np.mean(a[:, 0]) < -0.03 < 0 < 0.03 < np.mean(b[:, 0])


def test_wrap_layer_really_crosses_and_stretch_crotch_is_a_narrow_bridge():
    raw = build_ir("kimono", Fit())
    assert part(raw, "overlap")["layer"] > part(raw, "body-panels")["layer"]
    u = np.asarray(part(raw, "overlap")["vertices"])
    front = u[(u[:, 2] > 1.0) & (u[:, 2] < 1.07)]
    assert front[:, 0].max() > 0.11 and front[:, 1].min() < -0.12
    w = build_ir("onepiece_swim", Fit())
    v = np.asarray(part(w, "front-panel")["vertices"])
    b = v[(v[:, 2] < 0.421 * 1.69)]
    assert np.min(b[:, 1]) < -0.07 and np.max(b[:, 1]) > 0.07
    assert np.max(np.abs(b[:, 0])) < 0.065


def test_connected_cape_patch_roundtrips_exact_original_indices():
    from astrally.surface.hair_cloth import cloth_data

    raw = build_ir("fantasy_knight", Fit())
    patch, mapping = contact_patch(raw, "cape", "back", limit=245, mapping=True)
    solver = cloth_data(patch)
    a = np.asarray(part(raw, "cape")["vertices"])[mapping["vertex_ordinals_to_mesh"]]
    observed = np.column_stack((a[:, 0], a[:, 2], -a[:, 1]))
    assert np.array_equal(observed, solver.vertices)
    assert mapping["blender_object"] == "Costume.cape"
    assert mapping["geometry_sha256"] == fingerprint(part(raw, "cape"))
    assert len(patch["pins"]) < len(solver.vertices)
    with pytest.raises(ValueError, match="deformable"):
        contact_patch(raw, "cuirass", "front")


def test_user_cli_saves_editable_actual_blend(tmp_path):
    cli = os.environ.get("ASTRALLY_TEST_CLI")
    if not cli or os.environ.get("RUN_BLENDER") != "1":
        pytest.skip("explicit installed CLI and Blender needed")
    out = tmp_path / "actual"
    proc = subprocess.run(
        [cli, "surface", "garment-mesh", "plate_full", "--output", str(out)],
        capture_output=True,
        text=True,
        timeout=100,
        check=True,
    )
    result = json.loads(proc.stdout)
    assert len(result["verified_pieces"]) == 16
    assert (out / "costume.blend").is_file() and (out / "garment.json").is_file()
    assert result["metal_devices"] == [] and result["frames"] == []
    assert len([p for p in result["verified_pieces"] if p["bone_groups"]]) == 14
    assert read_json(out / "evidence.json")["reopened"]
    # A second invocation must never replace an authored output.
    before = (out / "evidence.json").read_bytes()
    result = subprocess.run(
        [cli, "surface", "garment-mesh", "kimono", "-o", str(out)],
        capture_output=True,
        text=True,
        timeout=100,
    )
    assert result.returncode == 2
    assert (out / "evidence.json").read_bytes() == before


def test_cape_encounters_rear_camera_before_cuirass_at_same_screen_coordinates():
    raw = build_ir("fantasy_knight", Fit())

    def depth(row, x, z):
        p = np.asarray(row["vertices"])
        quad = np.asarray(row["faces"])
        tris = np.concatenate([quad[:, [0, 1, 2]], quad[:, [0, 2, 3]]])
        v = p[tris]
        m = np.stack(
            (v[:, 1][:, [0, 2]] - v[:, 0][:, [0, 2]], v[:, 2][:, [0, 2]] - v[:, 0][:, [0, 2]]),
            axis=2,
        )
        ok = np.abs(np.linalg.det(m)) > 1e-10
        pos = np.array([x, z]) - v[ok, 0][:, [0, 2]]
        a, b = np.linalg.solve(m[ok], pos[..., None])[..., 0].T
        hit = (a >= -1e-9) & (b >= -1e-9) & (a + b <= 1 + 1e-9)
        start = v[ok, 0, 1]
        y = start + a * (v[ok, 1, 1] - start) + b * (v[ok, 2, 1] - start)
        return y[hit].max()

    gaps = [
        depth(part(raw, "cape"), x, z) - depth(part(raw, "cuirass"), x, z)
        for z in (1.10, 1.16, 1.22, 1.28)
        for x in (-0.047, 0.0, 0.047)
    ]
    # >5 mm beyond both modifiers' combined outward envelopes (3.5 mm + fabric).
    assert min(gaps) > 0.013


def test_cross_center_plate_keeps_authored_side_and_segment():
    ir = build_ir("fantasy_knight", Fit())
    for part_id, bones in (
        ("arms", ("upper_arm.R", "upper_arm.L", "forearm.R", "forearm.L")),
        ("legs", ("thigh.R", "thigh.L", "shin.R", "shin.L")),
    ):
        record = part(ir, part_id)
        assert tuple(s["bone"] for s in record["bone_spans"]) == bones
    legs = part(ir, "legs")
    thigh = legs["bone_spans"][1]
    x = np.asarray(legs["vertices"])[thigh["start_vertex"] : thigh["stop_vertex"], 0]
    assert x.min() < 0.0 and x.max() > 0.0
    assert np.mean(x) > 0.0  # wearer-left plate includes a crossing but must move as one.


def test_saved_armor_moves_each_plate_rigidly_with_the_actual_segment(tmp_path):
    cli = os.environ.get("ASTRALLY_TEST_CLI")
    if not cli or os.environ.get("RUN_BLENDER") != "1":
        pytest.skip("explicit installed CLI and Blender needed")
    out = tmp_path / "armored"
    subprocess.run(
        [cli, "surface", "garment-mesh", "fantasy_knight", "-o", str(out)],
        capture_output=True,
        text=True,
        timeout=100,
        check=True,
    )
    receipt = out / "rig-readback.json"
    subprocess.run(
        [
            resolve_blender(),
            "-b",
            "--disable-autoexec",
            str(out / "costume.blend"),
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).parent / "helpers" / "inspect_garment_rig.py"),
            "--",
            str(receipt),
        ],
        capture_output=True,
        text=True,
        timeout=100,
        check=True,
    )
    observed = read_json(receipt)
    assert observed["combined"]["Costume.legs"]["max_edge_error_m"] < 2e-6
    assert observed["isolated"]["Costume.legs"]["shin.R"] > 0.02
    assert observed["isolated"]["Costume.arms"]["forearm.L"] > 0.02
