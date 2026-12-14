import hashlib
import json
from html.parser import HTMLParser

import numpy as np
import pytest

from astrally.surface import catalog, dynamics, groom_ir, prepare, report


def dump(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_catalog_and_references_fail_closed():
    census = catalog.validate()
    assert census["templates"] == {"garment": 23, "groom": 20, "material": 26}
    assert census["research_profiles"] == 8
    bad = catalog.atlas()
    bad["templates"].append(bad["templates"][0])
    with pytest.raises(ValueError, match="duplicate"):
        catalog.validate(bad)
    bad = catalog.atlas()
    row = next(t for t in bad["templates"] if t["category"] == "garment")
    row["material_ids"] = ["ringlet"]
    with pytest.raises(ValueError, match="material refs"):
        catalog.validate(bad)


def test_plan_locks_ref_and_derives_units_and_color(tmp_path):
    p = tmp_path / "source.png"
    p.write_bytes(b"test reference fixture")
    brief = catalog.example()
    brief["references"] = [
        {"file": p.name, "view": "front", "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    ]
    f = dump(tmp_path / "brief.json", brief)
    rendered = catalog.plan(f)
    assert rendered["layers"][1]["parameters_si"]["base_color_linear"] == catalog.srgb_linear(
        "#8476af"
    )
    assert rendered["layers"][2]["parameters_si"]["length_m"] == pytest.approx(0.18)
    assert not rendered["checks"]["needs_reference"]
    p.write_bytes(b"same name changed")
    with pytest.raises(ValueError, match="digest mismatch"):
        catalog.plan(f)
    assert catalog.runtime_parameters(
        {
            "density_curves_cm2": 25,
            "diameter_mm": 0.11,
        }
    )["root_radius_m"] == pytest.approx(0.000055)


def test_prepares_full_shared_ir_without_inventing_a_fitted_garment(tmp_path):
    t = catalog.example()
    f = dump(tmp_path / "brief.json", t)
    curve = [[[i * 0.003, 0.05 - j * 0.01, 0.005 + j * 0.001] for j in range(12)] for i in range(5)]
    guide = dump(tmp_path / "guides.json", {"positions_m": curve})
    out = tmp_path / "asset"
    result = prepare.prepare(f, out, {"groom": guide})
    assert [x["status"] for x in result["products"]] == [
        "needs_fitted_geometry",
        "recipe",
        "shared_curve_packet",
    ]
    assert json.loads((out / "fabric" / "material.json").read_text())["parameters"][
        "base_color_linear"
    ] == (catalog.srgb_linear("#8476af"))
    manifest, groom, _ = groom_ir.verified(out / "groom" / "shared")
    assert manifest["profile"]["length_mm"] == 180
    assert np.allclose(groom.styles[..., :3], curve)
    assert not result["approved"]


def test_motion_has_fixed_roots_stable_ids_and_only_guide_displacement():
    p = groom_ir.generate(groom_ir.normalize_profile(catalog.get("ringlet")), 4, 12, 30)
    a = list(dynamics.frames(p, count=12, fps=30))
    assert np.array_equal(a[0].strands, p.strands)
    q = a[-1]
    assert np.array_equal(q.strand_ids, p.strand_ids)
    assert np.array_equal(q.sim_guides[:, :2], p.sim_guides[:, :2])
    assert np.array_equal(q.strands[:, :2], p.strands[:, :2])
    assert np.allclose(
        (q.strands - p.strands)[..., :3], (q.sim_guides - p.sim_guides)[q.render_parent][..., :3]
    )
    assert np.max(np.abs(q.sim_guides - p.sim_guides)) > 1e-4
    assert np.array_equal(q.strands, list(dynamics.frames(p, count=12, fps=30))[-1].strands)
    with pytest.raises(ValueError, match="pinned guide"):
        list(dynamics.frames(p, count=2, sphere=(0.0, 0.0, 0.0, 1.0)))


def test_offline_report_is_complete(tmp_path):
    class Images(HTMLParser):
        def __init__(self):
            super().__init__()
            self.images = []

        def handle_starttag(self, tag, attrs):
            if tag == "img":
                self.images.append(dict(attrs)["src"])

    out = tmp_path / "report"
    report.build(out)
    parser = Images()
    parser.feed((out / "index.html").read_text())
    assert len(parser.images) == 69
    assert all((out / p).stat().st_size > 100 for p in parser.images)
