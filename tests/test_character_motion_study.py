"""The independent character study must preserve the existing rendering contract."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from astrally.movie.project import sha256

TOOLS = Path(__file__).resolve().parents[1] / "tools" / "japanimation"


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    import joint_space

    return joint_space


def test_catalog_limits_periodicity_and_examples(study):
    source = json.loads((TOOLS / "joint_catalog.json").read_text())
    model = study.Catalog(source)
    for pose, target in source["examples"]:
        np.testing.assert_allclose(list(model.evaluate(pose).values()), target, atol=2.0e-6)
    q1 = model.evaluate([77, 26, 180, 8])
    q2 = model.evaluate([77, 26, -180, 8])
    np.testing.assert_allclose(list(q1.values()), list(q2.values()), atol=1e-9)
    assert q1["wrist"] < 0
    for bad in ([np.nan, 0, 0, 0], [181, 0, 0, 0], [0, 0, 0]):
        with pytest.raises(ValueError):
            model.evaluate(bad)
    source["bandwidth_degrees"][0] = 0
    with pytest.raises(ValueError):
        study.Catalog(source)


def test_rest_shape_invariance_and_cuff(study):
    phase = np.linspace(0, np.pi * 2, 20, endpoint=False)
    points = np.vstack(
        [
            np.column_stack([np.cos(phase), np.sin(phase), np.full(20, z)])
            for z in (0, 0.5, 1, 1, 0.5, 0)
        ]
    )
    elbow = np.zeros(3)
    wrist = np.array([0.0, 0.0, 1.0])
    for part in ("arm", "sleeve", "palm", "index"):
        base = study.basis(points, part, elbow, wrist)
        shifted = study.basis(points * 2 + 5, part, elbow * 2 + 5, wrist * 2 + 5)
        for k in base:
            np.testing.assert_allclose(base[k] * 2, shifted[k], atol=1e-12)
    with pytest.raises(ValueError):
        study.basis(points[:-1], "arm", elbow, wrist)
    with pytest.raises(ValueError):
        study.basis(points, "arm", elbow, elbow)


def test_key_exclusion_and_pin(tmp_path, study):
    from study_keys import EXTRA, SHOTS, stage

    for name, keys in (SHOTS | EXTRA).items():
        src = tmp_path / "art/cels" / name
        src.mkdir(parents=True)
        ideals = []
        for tick in keys:
            path = src / f"frame-{tick:06d}.png"
            path.write_bytes(str(tick).encode())
            ideals.append(
                dict(path=path.name, frame=tick, sha256=sha256(path), approved_by="fixture")
            )
        (src / "character.json").write_text(json.dumps(dict(character=name, ideals=ideals)))
    stage(tmp_path / "art", tmp_path / "study")
    for name, keys in (SHOTS | EXTRA).items():
        folder = tmp_path / "study/inputs/hold" / name
        assert len(list(folder.glob("*.png"))) == 2
        assert not (folder / f"frame-{keys[1]:06d}.png").exists()
    (tmp_path / "art/cels/action/frame-000240.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Unpinned"):
        stage(tmp_path / "art", tmp_path / "other")


def test_matched_motion_and_coverage(study):
    pytest.importorskip("cv2")
    from independent_motion import held_metrics, residual
    from study_material import hair_layers

    image = np.zeros((32, 32, 4), np.uint8)
    image[3:27, 4:30] = [210, 110, 73, 255]
    image[8, 7:21, :3] = 40
    image[20, 7:21, :3] = 247
    labels = (image[:, :, 3] > 0).astype(np.uint32)
    data = hair_layers(image, labels, np.array([0, 1], np.uint8), labels)
    rgb = data["base"].astype(np.int16) + data["shadow"] + data["ink"] + data["highlight"]
    np.testing.assert_array_equal(rgb, image[:, :, :3])
    assert held_metrics(image, image, {})["silhouette_iou"] == 1
    assert residual(image, image)["mae"] == 0


def test_depth_rejection(study, monkeypatch):
    pytest.importorskip("cv2")
    import study_material

    uv = np.zeros((4, 4, 2), np.float32)
    prob = np.full((4, 4), 0.5, np.float32)
    monkeypatch.setattr(study_material, "unpack", lambda _: (uv, uv, prob))
    valid = np.zeros_like(prob, dtype=bool)
    valid[2] = True
    x, y, w = study_material.combined((uv + 2, uv + 2, prob + 0.3, valid, valid), None)
    np.testing.assert_array_equal(x[~valid], 0)
    assert (x[valid] > 0).all() and (w[valid] > 0.5).all()
    np.testing.assert_array_equal(x, y)


def test_native_pigment_boundaries(tmp_path, study):
    pytest.importorskip("cv2")
    import shutil

    if not shutil.which("c++"):
        pytest.skip("needs C++20")
    from study_material import Paint, build

    lib = tmp_path / "study.so"
    build(lib)
    renderer = Paint(lib, np.array([0, 1, 0], np.uint8))
    tex = np.zeros((832, 832, 4), np.uint8)
    ids = np.zeros(tex.shape[:2], np.uint32)
    tex[3, 3] = [240, 40, 10, 128]
    ids[3, 3] = 1
    tex[3, 4] = [0, 0, 255, 255]
    ids[3, 4] = 2
    k = SimpleNamespace(textures={"all": (tex, ids)})
    uv = np.zeros((832, 832, 2), np.float32)
    uv[3, 3, 0] = 0.15
    out, labels, _, stats = renderer.render(k, k, uv, uv, np.ones(ids.shape))
    assert labels[3, 3] == 1
    np.testing.assert_array_equal(out[3, 3, :3], tex[3, 3, :3])
    assert stats["rejected_filter_taps"] > 0
    with pytest.raises(ValueError, match="Incompatible"):
        renderer.render(k, k, uv, uv[:-1], np.zeros(ids.shape))
    uv[0, 0, 0] = np.nan
    with pytest.raises(ValueError, match="Invalid"):
        renderer.render(k, k, uv, uv, np.ones(ids.shape))


def test_missing_material_cannot_add_a_detached_silhouette(study):
    pytest.importorskip("cv2")
    from visibility_study import connected_transport

    labels = np.zeros((8, 12), np.uint32)
    labels[:, 5:10] = 1
    image = np.zeros((8, 12, 4), np.uint8)
    image[labels == 1] = [120, 80, 40, 255]
    donor = np.zeros_like(labels)
    donor[:, 1:6] = 1
    donor[:, 1] = 2
    source = np.full_like(image, 255)
    alpha = image[:, :, 3].copy()
    count = connected_transport((image, labels), (source, donor), 2, 1, 0.75)
    assert 0 < count < 8
    np.testing.assert_array_equal(image[:, :, 3], alpha)
    assert not labels[:, :5].any()
