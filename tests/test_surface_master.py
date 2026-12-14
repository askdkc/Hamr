"""Material provenance, technical evidence and the two renderer handoffs."""

import json
import subprocess
import sys
from xml.etree import ElementTree as ET

import pytest

from astrally.movie.project import sha256
from astrally.surface import catalog, master, materials


def surface(*args, success=True):
    run = subprocess.run(
        [sys.executable, "-m", "astrally.cli", "surface", *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == (0 if success else 2), run.stdout + run.stderr
    return json.loads(run.stdout) if success else run.stdout + run.stderr


def write_record(root, body):
    path = root / "master.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_all_seeds_keep_existing_blender_values_and_distinct_provenance(tmp_path):
    for row in catalog.templates("material"):
        mat = master.template(row["id"])
        mat.check(tmp_path)
        assert mat.mechanical["areal_density"].value is None
        assert {p.basis for _, p in mat.properties()} == {"artist_seed", "unknown"}
        actual = materials.recipe(mat.blender_record(mat.id))
        assert actual["parameters"] == materials.recipe(row)["parameters"]
        assert actual["master"]["master_sha256"] == mat.digest
        assert "thickness_mm" in actual["master"]["unmapped"]
        assert not mat.report()["approved"]
    with pytest.raises(ValueError, match="material template"):
        master.template("ringlet")
    assert "drape" in master.template("denim").checks
    assert "drape" not in master.template("carbon").checks


@pytest.mark.parametrize(
    "key,override",
    [
        ("roughness", {"value": 0.8}),
        ("roughness", {"value": None}),
        ("roughness", {"basis": "unknown"}),
        ("roughness", {"value": 1.5, "basis": "artistic", "note": "test"}),
        ("ior", {"basis": "artistic", "note": " "}),
        ("ior", {"basis": "measured"}),
        ("ior", {"basis": "calibrated", "source": "missing"}),
        ("ior", {"basis": "reference", "source": "missing"}),
        ("ior", {"value": True}),
        ("ior", {"unit": "mm"}),
        ("ior", {"value": float("nan")}),
        ("base_color_linear", {"value": [0, 1], "basis": "artistic", "note": "test"}),
    ],
)
def test_invalid_values_and_false_provenance(tmp_path, key, override):
    body = master.template("silk_satin").model_dump()
    body["optical"][key].update(override)
    with pytest.raises(ValueError):
        master.load(write_record(tmp_path, body))


def test_source_measurement_and_revision_bound_observation(tmp_path):
    body = master.template("silk_satin").model_dump()
    data = tmp_path / "fixture.csv"
    data.write_text("mass_per_area_kg_m2\n0.2\n")
    body["sources"]["test"] = dict(file=data.name, sha256=sha256(data), conditions="fixture")
    body["mechanical"]["areal_density"].update(value=0.2, basis="measured", source="test")
    key = master.load(write_record(tmp_path, body)).digest
    observation = tmp_path / "inspection.txt"
    observation.write_text("Fold clips the shoulder at frame 12")
    body["results"]["contact"] = dict(
        master_sha256=key,
        outcome="defect",
        observation=observation.read_text(),
        conditions="right shoulder, raised arm",
        file=observation.name,
        sha256=sha256(observation),
    )
    report = master.load(write_record(tmp_path, body)).report()
    assert report["checks"]["contact"] == "defect"
    assert report["checks"]["drape"] == "unobserved"
    assert report["master_sha256"] == key
    assert not report["approved"]
    body["construction"] += " changed"
    with pytest.raises(ValueError, match="stale evidence"):
        master.load(write_record(tmp_path, body))
    body["results"].clear()
    data.write_text("replaced")
    with pytest.raises(ValueError, match="digest mismatch"):
        master.load(write_record(tmp_path, body))
    body["sources"]["test"]["file"] = "../fixture.csv"
    with pytest.raises(ValueError, match="inside"):
        master.load(write_record(tmp_path, body))


def test_cli_round_trip_and_mapping(tmp_path):
    path, out = tmp_path / "master.json", tmp_path / "satin.mtlx"
    first = surface("master", "init", "silk_satin", path)
    surface("master", "init", "steel", path, success=False)
    assert surface("master", "check", path)["master_sha256"] == first["master_sha256"]
    body = json.loads(path.read_text())
    body["optical"]["roughness"].update(value=0.4, basis="artistic", note="broader reflection")
    write_record(tmp_path, body)
    result = surface("master", "mtlx", path, out)
    assert result["master_sha256"] != first["master_sha256"]
    assert result["sha256"] == sha256(out)
    assert "weave_pitch_mm" in result["unmapped"]
    root = ET.parse(out).getroot()
    shader = root.find("open_pbr_surface")
    assert root.find("surfacematerial/input").get("nodename") == shader.get("name")
    assert shader.find("input[@name='specular_roughness']").get("value") == "0.4"
    assert shader.find("input[@name='base_color']").get("type") == "color3"
    assert shader.find("input[@name='specular_roughness_anisotropy']") is not None
    surface("master", "mtlx", path, out, success=False)
    assert sha256(out) == result["sha256"]
    with pytest.raises(ValueError, match="matching"):
        master.load(path).blender_record("steel")


def test_custom_only_maps_declared_inputs(tmp_path):
    mat = master.template("window_glass", custom=True)
    mat.check(tmp_path)
    out = tmp_path / "glass.mtlx"
    with pytest.raises(ValueError, match="no known"):
        master.export_mtlx(mat, out)
    assert not out.exists()
    mat.optical["transmission_weight"] = master.Property(
        basis="artistic", value=1, unit="1", note="clear window"
    )
    mat.check(tmp_path)
    receipt = master.export_mtlx(mat, out)
    assert receipt["mapped"] == {"transmission_weight": "transmission_weight"}
    assert "ior" in receipt["unknown"]
    with pytest.raises(ValueError, match="matching"):
        mat.blender_record(mat.id)


@pytest.mark.blender
def test_master_reaches_editable_graph(tmp_path):
    body = master.template("silk_satin").model_dump()
    body["optical"]["roughness"].update(value=0.41, basis="artistic", note="soft highlight")
    path = write_record(tmp_path, body)
    out = tmp_path / "graph"
    result = surface("material", "silk_satin", out, "--master", path)
    expected = master.load(path)
    assert result["reopened"]
    assert result["master"]["master_sha256"] == expected.digest
    assert result["result_sha256"] == sha256(out / "materials.blend")
    assert result["master"]["basis"]["roughness"] == "artistic"
    assert materials.recipe(expected.blender_record(expected.id))["parameters"]["roughness"] == 0.41
