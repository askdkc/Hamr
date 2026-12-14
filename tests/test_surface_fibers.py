"""Construction, reproducibility, per-shot LOD and real Blender save/reopen."""

import argparse
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.movie.project import read_json, sha256
from astrally.surface import (
    dynamics,
    fiber_cli,
    fiber_panel,
    fibers,
    garment_mesher,
    groom_ir,
    scalp,
    textures,
)

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/fiber/parting.json"


def command(*argv):
    parser = argparse.ArgumentParser()
    groom_ir.register(parser.add_subparsers())
    args = parser.parse_args([str(x) for x in argv])
    assert args.func(args) == 0


def test_lod_hysteresis_and_shot_lock():
    result = fibers.shot_lod([79, 81, 83, 92, 74, 65, 899, 795], [80, 200, 800])
    assert result["preview"] == ["far", "far", "far", "mid", "mid", "far", "macro", "macro"]
    assert result["locked"] == "macro"
    for values in ([], [0], [float("inf")], [float("nan")]):
        with pytest.raises(ValueError):
            fibers.shot_lod(values, [80, 200, 800])


def test_arc_coordinate_on_uneven_curve():
    points = np.array([[[0, 0, 0], [0, 1, 0], [3, 1, 0]]])
    np.testing.assert_array_equal(fibers.parameter(points), [[0, 0.25, 1]])
    with pytest.raises(ValueError):
        fibers.parameter(np.zeros((2, 3, 3)))


@pytest.mark.parametrize(
    ("kind", "repeat", "over"), [("plain", 2, 1), ("twill", 4, 2), ("satin", 5, 4)]
)
def test_adjacent_yarns_are_on_opposite_sides_of_crossings(kind, repeat, over):
    u, v = [fibers._yarns(kind, axis, repeat, repeat, [1, 1], 0.4, 0.2, 0, 1)[0] for axis in (0, 1)]
    a = u[:, 4::8]
    b = v[:, 4::8].transpose(1, 0, 2)
    np.testing.assert_allclose(a[..., :2], b[..., :2])
    np.testing.assert_allclose(a[..., 2], -b[..., 2])
    assert np.all((a[..., 2] > 0).sum(axis=0) == over)
    assert np.all((a[..., 2] > 0).sum(axis=1) == over)


@pytest.mark.parametrize("mat", ["silk_satin", "denim", "cotton", "knit"])
def test_explicit_artistic_construction_and_nested_detail(tmp_path, mat):
    src = tmp_path / mat
    fiber_panel.init(src, mat)
    with pytest.raises(ValueError, match="unsourced"):
        fiber_panel.compile_panel(src, strict=True)
    with pytest.raises(FileExistsError):
        fiber_panel.init(src, mat)
    for level in ("far", "mid"):
        assert fibers.textile(fiber_panel.compile_panel(src, level)) == []
    close = fibers.textile(fiber_panel.compile_panel(src, "near"))
    job = fiber_panel.compile_panel(src, "macro")
    full = fibers.textile(job)
    assert len(close) == 2
    for low, high in zip(close, full[:2], strict=True):
        np.testing.assert_array_equal(low.uv, high.uv)
    assert full[-1].role == "Fuzz"
    assert np.all(full[-1].radius_m[:, -1] < full[-1].radius_m[:, 0])
    np.testing.assert_array_equal(full[-1].uv, fibers.textile(job)[-1].uv)
    for batch in full:
        assert np.isfinite(batch.lift_m).all()
        assert np.all((batch.uv >= 0) & (batch.uv <= 1))
        assert (batch.along[:, 0] == 0).all() and (batch.along[:, -1] == 1).all()
    job["properties"]["warp_twist"] = 1e9
    with pytest.raises(ValueError, match="budget"):
        fibers.textile(job)


def test_bad_pitch_source_or_uv_never_reaches_blender(tmp_path):
    src = tmp_path / "seed"
    fiber_panel.init(src, "denim")
    path = src / "master.json"
    mat = read_json(path)
    spacing = mat["microstructure"]["warp_spacing"]
    for basis, value in (("unknown", None), ("artistic", 0), ("measured", 1)):
        spacing.update(basis=basis, value=value)
        path.write_text(json.dumps(mat))
        with pytest.raises(ValueError):
            fiber_cli.build(src, tmp_path / "failure")
        assert not (tmp_path / "failure").exists()


def test_import_regular_garment_island_excludes_tabs_and_rigid_pieces(tmp_path):
    ir = garment_mesher.build_ir("fantasy_knight", garment_mesher.Fit())
    path = tmp_path / "garment.json"
    fiber_panel.save(path, ir)
    panel = fiber_panel._patch(path, "cape", 0)
    assert panel.shape == (24, 55, 3)
    assert fiber_panel._patch(path, "cape", 1).shape == (12, 6, 3)
    with pytest.raises(ValueError, match="flexible"):
        fiber_panel._patch(path, "cuirass", 0)
    with pytest.raises(ValueError, match="missing"):
        fiber_panel._patch(path, "cape", 3)


def test_density_root_maps_and_guide_lineage_are_independent_of_render_count():
    data = read_json(EXAMPLE)
    profile = groom_ir.normalize_profile({})
    for root in data["scalp"]["roots"]:
        if root["part"] == 1:
            root["density"] = 0
    args = profile, data["positions_m"], data["scalp"], 24
    small, values, _ = scalp.generate(*args, 90)
    large, extra, patch = scalp.generate(*args, 5500)
    np.testing.assert_array_equal(large.strands[:90], small.strands)
    np.testing.assert_array_equal(extra[:90], values)
    assert not values[:, 2].any()
    faces = np.asarray(patch.triangles)[values[:, 7].astype(int)]
    weights = np.column_stack((values[:, 8:], 1 - values[:, 8:].sum(axis=1)))
    xyz = np.einsum("ij,ijk->ik", weights, small.styles[faces, 0, :3])
    np.testing.assert_allclose(xyz, small.strands[:, 0, :3], atol=2e-8)
    for pose in dynamics.frames(small, count=3, rest_strength=0.9):
        np.testing.assert_array_equal(small.strands[:, 0], pose.strands[:, 0])
    data["scalp"]["triangles"][0][0] = 7
    with pytest.raises(ValueError, match="parting"):
        scalp.generate(*args, 90)


def test_mapped_packet_rejects_edited_sidecar(tmp_path):
    out = tmp_path / "groom"
    command("groom", "generate", out, "--guides", EXAMPLE)
    before, _, _ = groom_ir.verified(out)
    assert before["authored_guides_sha256"] == sha256(EXAMPLE)
    path = out / "roots.f32"
    path.write_bytes(path.read_bytes()[:-1] + b"\xff")
    with pytest.raises(ValueError, match="scalp"):
        groom_ir.verified(out)


def test_quality_metrics_react_to_fine_details_and_reject_empty():
    a = np.ones((8, 8, 4), dtype=np.uint8) * 255
    b = a.copy()
    b[1::2, :, :3] = 0
    result = fiber_cli.compare(b, a)
    assert result["rgb_mae"] == 0.5
    assert result["raw_laplacian"] > result["denoised_laplacian"]
    with pytest.raises(ValueError):
        fiber_cli.compare(b, np.zeros_like(a))


@pytest.mark.blender
def test_three_mesh_binding_and_numeric_maps_reopen(tmp_path):
    src = tmp_path / "source"
    out = tmp_path / "panel"
    fiber_panel.init(src, "cotton")
    proof = fiber_cli.build(src, out, projected_widths=[10, 460, 420])
    assert proof["lod"] == "macro"
    assert proof["curves"]["Warp"] and proof["curves"]["Weft"]
    assert proof["reopened"] and not proof["approved"]
    assert max(x["max_offset_error_m"] for x in proof["frames"]) < 3e-6
    assert proof["meshes"]["Input"] < proof["meshes"]["Simulation"] < proof["meshes"]["Render"]
    assert fiber_cli.verify(out, proof["receipt_sha256"], src)["verified_files"] == 3
    numeric = tmp_path / "channel.png"
    Image.new("L", (10, 10), color=70).save(numeric)
    maps = {
        name: dict(file=numeric.name, sha256=sha256(numeric))
        for name in ("opacity", "direction", "transmission", "fuzz_density", "strain", "wear")
    }
    fiber_panel.save(tmp_path / "maps.json", dict(version="astrally.surface-maps/1", maps=maps))
    result = textures.apply(
        out / "panel.blend",
        "Render",
        0,
        "cotton",
        tmp_path / "maps.json",
        tmp_path / "textured",
        "Pattern",
        (18, 14),
    )
    assert all(x["intent"] == "Non-Color" for x in result["channels"].values())
    assert result["reopened"]
    with pytest.raises(ValueError, match="receipt"):
        fiber_cli.verify(out, "a" * 64)
    (out / "observed.json").write_text("{}")
    with pytest.raises(ValueError, match="artifact"):
        fiber_cli.verify(out)


@pytest.mark.blender
@pytest.mark.parametrize("model", ["CHIANG", "HUANG"])
def test_mapped_groom_reopens_with_matching_material(tmp_path, model):
    root, scene = tmp_path / "hair", tmp_path / model
    command("groom", "generate", root, "--guides", EXAMPLE)
    command("groom", "blender", root, scene, "--model", model, "--projected-widths", 71, 240)
    assert read_json(scene / "worker.json")["lodge"] == "near"
    assert (scene / "groom.blend").stat().st_size > 0


def test_neural_reflection_is_reciprocal_and_rejects_holdout_leakage(tmp_path):
    from astrally.surface import fiber_scattering as fit
    from astrally.surface import master

    rng = np.random.default_rng(12)
    samples = rng.normal(size=(400, 2, 3))
    samples[:, :, 2] = abs(samples[:, :, 2])
    samples /= np.linalg.norm(samples, axis=-1, keepdims=True)
    linear = (1 + samples[:, 0, :1] * samples[:, 1, :1]) * np.array([0.09, 0.04, 0.02])
    rows = np.column_stack((samples.reshape(-1, 6), linear)).tolist()
    doc = dict(
        version="astrally.angular-reflection/1",
        basis="synthetic_test",
        unit="sr^-1",
        training=rows[:320],
        holdout=rows[320:],
    )
    source = tmp_path / "source.json"
    mat = master.template("cotton")
    path = tmp_path / "master.json"

    def write():
        source.write_text(json.dumps(doc))
        mat.sources["scan"] = master.Evidence(
            file=source.name, sha256=sha256(source), conditions="analytic test, not measured"
        )
        path.write_text(mat.model_dump_json())

    write()
    out = tmp_path / "net.json"
    evidence = fit.fit(path, "scan", out)
    assert evidence["holdout_rmse"] < 0.02
    assert not evidence["approved"] and not evidence["sampled_energy_excess"]
    model = read_json(out)
    x, y = samples[:, 0], samples[:, 1]
    np.testing.assert_array_equal(fit.predict(model, x, y), fit.predict(model, y, x))
    assert np.all(fit.predict(model, x, y) >= 0)
    doc["holdout"][0] = rows[0][3:6] + rows[0][:3] + rows[0][6:]
    write()
    with pytest.raises(ValueError, match="holdout"):
        fit.fit(path, "scan", tmp_path / "bad.json")


@pytest.mark.blender
def test_guide_cache_reopens_at_reduced_lod_and_rejects_tampering(tmp_path):
    root, cache, scene = (tmp_path / name for name in ("groom", "motion", "hair"))
    command("groom", "generate", root, "--guides", EXAMPLE)
    parser = argparse.ArgumentParser()
    dynamics.register(parser.add_subparsers())
    args = parser.parse_args(
        ["motion", "simulate", str(root), str(cache), "--frames", "4", "--guides-only"]
    )
    manifest = dynamics.run(args)
    source, packet, _ = groom_ir.verified(root)
    path = cache / "guide-offsets.f32"
    manifest["path"] = str(path)
    offsets = groom_ir.guide_offsets(packet, source["sha256"], manifest)
    assert offsets[1:].any() and not offsets[:, :, :2].any()
    assert path.stat().st_size == 4 * packet.sim_guides[..., :3].nbytes
    for delta, pose in zip(offsets, dynamics.frames(packet, count=4), strict=True):
        expected = packet.strands[..., :3] + delta[packet.render_parent]
        np.testing.assert_allclose(expected, pose.strands[..., :3], atol=1e-7)
    command("groom", "blender", root, scene, "--motion", cache, "--lod", "far")
    check = read_json(scene / "motion-check.json")
    assert check["strands"] == len(groom_ir.lod(packet, "far"))
    assert [row["frame"] for row in check["inspected"]] == [1, 2, 3, 4]
    assert not any(row["max_root_axis_error_m"] for row in check["inspected"])
    with pytest.raises(ValueError, match="for this groom"):
        groom_ir.guide_offsets(packet, "f" * 64, manifest)
    path.write_bytes(bytes(offsets.nbytes))
    with pytest.raises(ValueError, match="digest"):
        groom_ir.guide_offsets(packet, source["sha256"], manifest)
