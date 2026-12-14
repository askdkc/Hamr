from astrally import catalog


def test_catalogue_data_sources_are_distinct():
    rows = catalog.inventory()
    counts = {key: sum(r["collection"] == key for r in rows) for key in catalog.COLLECTIONS}
    assert counts == {
        "surface": 69,
        "pixar-research": 8,
        "eye-design": 26,
        "eye-observation": 37,
        "eye-trace": 10,
    }
    assert catalog.detail("A01")["evidence"] == "authored_approximation_not_measured"
    assert catalog.detail("GI-KEQING-L")["record"]["source"]["anatomical_side"] == "left"
    assert catalog.detail("fiber_bsdf")["category"] == "research"


def test_search_intersects_category_and_localized_words():
    results = list(catalog.select(collection="surface", category="material", query="絹 サテン"))
    assert results[0]["id"] == "silk_satin"
    assert all(x["category"] == "material" for x in results)
    assert catalog.detail("ＳＩＬＫ＿ＳＡＴＩＮ")["id"] == "silk_satin"
    assert list(catalog.select(collection="eye-trace", category="material")) == []


def test_discovery_does_not_present_mesh_seeds_as_curve_commands():
    assert catalog.detail("anime_clump")["entry_point"][:3] == ["astrally", "surface", "show"]
    assert catalog.detail("ringlet")["entry_point"][:4] == [
        "astrally",
        "surface",
        "groom",
        "generate",
    ]
