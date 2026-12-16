import copy
import json
from pathlib import Path

import pytest
from PIL import Image

from astrally.movie.project import sha256
from astrally.surface.catalog import atlas
from astrally.surface.materials import build_materials, finish_for, material_recipes, recipe


def _catalog():
    return atlas()


def test_all_atlas_materials_have_distinct_compiled_input():
    rows = material_recipes(_catalog())
    assert len(rows) == len({r["id"] for r in rows}) == 26
    assert len({r["source_sha256"] for r in rows}) == 26
    by_id = {r["id"]: r for r in rows}
    assert by_id["silk_satin"]["parameters"]["anisotropy"] > 0.6
    assert by_id["latex_polished"]["parameters"]["weave"] == "smooth"
    assert by_id["latex_polished"]["parameters"]["coat_weight"] > 0
    assert by_id["lycra_shiny"]["parameters"]["weave"] == "knit"
    assert by_id["velvet"]["parameters"]["sheen_weight"] > 0.8
    assert by_id["fleece"]["parameters"]["weave"] == "pile"
    assert by_id["steel"]["finish"] == "metal"
    assert by_id["brocade"]["parameters"]["metallic"] == 0
    assert by_id["organza"]["parameters"]["thin_translucency_artist"] > 0


def test_exact_id_and_numeric_validation():
    data = _catalog()
    for ids in (["missing"], ["steel", "steel"], []):
        with pytest.raises(ValueError):
            material_recipes(data, ids)
    silk = next(r for r in data["templates"] if r["id"] == "silk_satin")
    bad = copy.deepcopy(silk)
    bad["parameters"]["anisotropy"] = float("nan")
    with pytest.raises(ValueError, match="anisotropy"):
        recipe(bad)
    bad["parameters"]["anisotropy"] = False
    with pytest.raises(ValueError, match="anisotropy"):
        recipe(bad)
    with pytest.raises(ValueError, match="span"):
        recipe(silk, uv_span=(0, 30))
    with pytest.raises(ValueError, match="strain"):
        recipe(silk, strain=(1, -0.1))
    with pytest.raises(ValueError, match="UV map"):
        recipe(silk, uv_map="x" * 64)
    assert recipe(silk, uv_span=(30, 35), strain=(0, 0.2), uv_map="Weave")["strain"] == [0.0, 0.2]


@pytest.mark.parametrize(
    ("ident", "expected"),
    [
        ("brush", "fabric"),
        ("silk_satin", "fabric"),
        ("leather", "leather"),
        ("patent", "leather"),
        ("steel", "metal"),
        ("painted_armor", "other"),
        ("latex_polished", "other"),
    ],
)
def test_costume_surface_expectation(ident, expected):
    assert finish_for(ident) == expected


def test_no_overwrite_or_invalid_scene_request(tmp_path):
    stale = tmp_path / "out"
    stale.mkdir()
    prior = stale / "keep"
    prior.write_text("original")
    with pytest.raises(FileExistsError):
        build_materials(_catalog(), ids=["steel"], out=stale)
    assert prior.read_text() == "original"
    with pytest.raises(ValueError, match="Pair"):
        build_materials(_catalog(), ids=["steel"], out=tmp_path / "new", object_name="Cube")
    assert not (tmp_path / "new").exists()


@pytest.mark.blender
def test_real_group_swatches_and_apply(tmp_path: Path):
    data = _catalog()
    mats = [
        "silk_satin",
        "latex_polished",
        "lycra_shiny",
        "velvet",
        "fleece",
        "brushed_steel",
        "brocade",
        "chiffon",
    ]
    swatch = tmp_path / "swatches"
    result = build_materials(
        data,
        ids=mats,
        out=swatch,
        render=True,
        backend="cpu",
        samples=8,
        resolution=96,
        uv_span=(28, 24),
    )
    assert result["backend"] == "cpu"
    assert result["reopened"]
    with Image.open(swatch / "swatches.png") as im:
        im.load()
        assert im.size == (576, 192)
        assert len(im.getcolors(maxcolors=im.width * im.height)) > 1000
    graphs = {g["id"]: set(g["features"]) for g in result["graphs"]}
    assert "microrelief" not in graphs["latex_polished"]
    assert "dielectric_coat" in graphs["latex_polished"]
    assert "satin_float" in graphs["silk_satin"]
    assert "knit_loop" in graphs["lycra_shiny"]
    assert "pile_sheen" in graphs["velvet"]
    assert "pile_sheen" in graphs["fleece"]
    assert "conductive_substrate" in graphs["brushed_steel"]
    assert "directional_microgroove" in graphs["brushed_steel"]
    assert "thin_diffuse_transmission" in graphs["chiffon"]
    assert "metal_thread_mask" in graphs["brocade"]
    scene = swatch / "materials.blend"
    before = sha256(scene)
    r = build_materials(
        data,
        ids=["silk_satin"],
        out=tmp_path / "applied",
        scene=scene,
        object_name="Swatch::fleece",
        uv_span=(28, 24),
    )
    assert r["applied"] == {
        "object": "Swatch::fleece",
        "material": "Astrally::silk_satin",
        "slot": 0,
    }
    assert r["reopened"] and sha256(scene) == before == r["source_blend_sha256"]
    assert sha256(tmp_path / "applied" / "materials.blend") == r["result_sha256"]
    assert (
        json.loads((tmp_path / "applied" / "manifest.json").read_bytes())["applied"] == r["applied"]
    )
    with pytest.raises(RuntimeError, match="not assigned"):
        build_materials(
            data,
            ids=["silk_satin"],
            out=tmp_path / "out-of-slot",
            scene=scene,
            object_name="Swatch::fleece",
            slot=1,
            uv_span=(28, 24),
        )
    assert not (tmp_path / "out-of-slot").exists()
