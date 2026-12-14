import numpy as np
import pytest

from astrally.production import catalog_eyes as metal
from astrally.production.eye_traces import records, template


def test_provenance_separate_from_generic_catalog():
    rows = records()
    assert {"GI-KEQING-R", "GI-KEQING-L", "GI-NAHIDA-R", "GI-NAHIDA-L"} <= {r["id"] for r in rows}
    assert not ({r["id"] for r in rows} & {r["id"] for r in metal.entries()})
    for row in rows:
        data = template(row)
        assert data["reference"] == row["source"]
        up, low = (metal.ledge(data["aperture"], k) for k in ("upper", "lower"))
        assert max(low - up) > 0.15
        assert not np.allclose(up, -low)


def test_lower_lash_evidence_distinct_from_lid_line():
    samples = {r["id"]: r for r in records()}
    data = template(samples["GI-NAHIDA-R"])
    assert len(data["eyeliner"]["lower_lashes"]) == 1
    other = template(samples["GI-NAHIDA-L"])
    assert other["eyeliner"]["lower_lash_state"] == "unresolved"
    assert other["eyeliner"]["lower_lashes"] == []
    assert any(w for _, w in other["eyeliner"]["lower_stroke"])


def test_no_ink_bridge_across_nasal_gap(monkeypatch):
    row = next(r for r in records() if r["id"] == "GI-NAHIDA-R")
    data = template(row)
    mesh = metal.Mesh()
    original = mesh.strip
    found = []

    def capture(x, y0, y1, z, *args):
        if z == 0.061:
            found.append((x, y1 - y0))
        original(x, y0, y1, z, *args)

    monkeypatch.setattr(mesh, "strip", capture)
    metal.add_eye(mesh, data)
    [(x, ink)] = found
    assert np.all(ink[x < 0.12] == 0)
    assert np.max(ink[x > 0.65]) > 0.035


def test_closed_trace_requires_consistent_corner_coordinates():
    row = records()[0]
    row["lower"][0][1] += 1
    with pytest.raises(ValueError, match="shared corners"):
        template(row)


def test_mask_insert_is_behind_a_geometric_opening_not_pre_clipped():
    entry = template(next(row for row in records() if row["id"] == "GI-KEQING-L"))
    scene = metal.Mesh()
    metal.add_eye(scene, entry, mask_insert=True)
    pts = np.asarray(scene.points)
    assert min(pts[:, 2]) < -0.18
    assert max(pts[:, 2]) > 0.0
    a, b = (metal.ledge(entry["aperture"], k) for k in ("upper", "lower"))

    def at_plane(z_limit):
        # Skin is precisely tagged by the authored shell colour, not the iris layers.
        faces = np.asarray(scene.faces)[:, :3]
        rgb = np.asarray(scene.colors)[:, 0]
        take = np.all(np.isclose(rgb, metal.rgb("#e8c2b6")), axis=1)
        return pts[faces[take]].reshape(-1, 3)

    shell = at_plane(0.012)
    middle = shell[(shell[:, 0] > 0.2) & (shell[:, 0] < 0.8)]
    top = np.interp(middle[:, 0], metal.U, a)
    bottom = np.interp(middle[:, 0], metal.U, b)
    assert len(middle) > 100
    assert not np.any((middle[:, 1] > top + 1e-8) & (middle[:, 1] < bottom - 1e-8))
    plate = pts[(np.abs(pts[:, 0] - 0.5) < 0.02) & (pts[:, 2] < -0.17)]
    assert np.min(plate[:, 1]) < np.min(a)
    assert np.max(plate[:, 1]) > np.max(b)


def test_archive_has_all_requested_works_and_unique_records():
    sources = records()
    assert len({r["id"] for r in sources}) == len(sources)
    assert {r["source"]["work"] for r in sources} >= {
        "原神",
        "薬屋のひとりごと",
        "シャングリラ・フロンティア",
    }
    assert any("重騎士" in r["source"]["work"] for r in sources)
