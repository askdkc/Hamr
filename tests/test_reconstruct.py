"""Analytic projections independent of the solver and mesh renderer."""

import json
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.harness import runner
from astrally.movie.project import read_json, sha256
from astrally.production import board, reconstruct


def fixture(root, ring=True):
    y, x = (np.mgrid[:96, :96] - 47.5) / 96
    if ring:
        masks = dict(
            front=abs(np.hypot(y, x) - 0.275) < 0.11,
            side=np.hypot(np.maximum(abs(y) - 0.275, 0), x) < 0.11,
            top=np.hypot(np.maximum(abs(x) - 0.275, 0), y) < 0.11,
        )
    else:
        masks = dict(
            front=(x / 0.34) ** 2 + (y / 0.38) ** 2 < 1,
            side=(x / 0.21) ** 2 + (y / 0.38) ** 2 < 1,
            top=(x / 0.34) ** 2 + (y / 0.21) ** 2 < 1,
        )
    panels = []
    for key, mask in masks.items():
        image = Image.new("RGBA", (96, 96), (255, 150, 50))
        image.putalpha(Image.fromarray((mask * 255).astype("uint8")))
        path = root / f"{key}.png"
        image.save(path)
        panels.append(
            dict(
                id=key,
                role="detail",
                image=dict(file=path.name, sha256=sha256(path)),
                direction="Registered view",
                preserve=["Opening"],
            )
        )
    spec = root / "board.json"
    board.write_once(
        spec,
        dict(
            version="astrally.image-board/2",
            cast={},
            author="Astra",
            request="Shape test",
            panels=[*panels, dict(panels[0], id="shot", role="shot")],
        ),
    )
    setup = root / "setup.json"
    views = dict(front=dict(azimuth=0), side=dict(azimuth=90), top=dict(azimuth=0, elevation=90))
    board.write_once(
        setup, dict(version="astrally.reconstruct/1", subjects=dict(part=dict(views=views)))
    )
    return board.freeze(spec), setup, root / "work"


@pytest.mark.parametrize("ring", [True, False])
def test_shared_volume(tmp_path, monkeypatch, ring):
    args = fixture(tmp_path, ring)
    original = reconstruct._candidate

    def probe(*args):
        assert args[3] < 15
        return original(*args)

    monkeypatch.setattr(reconstruct, "_candidate", probe)
    result = reconstruct.reconstruct(*args)
    part = result["subjects"]["part"]
    assert min(part["scores"].values()) >= 0.90
    assert not result["art_approved"]
    assert part["revisions"] > 1
    if ring:
        assert part["revisions"] == 5
        fresh = read_json(args[2] / "part/r000004/report.json")
        assert fresh["method"] == "independent volume 96"
        assert fresh["previous"] is None and fresh["accepted"]
    path = Path(part["mesh"])
    runner._mesh(path)
    mesh = read_json(path)
    assert len(mesh["colors_srgb"]) == len(mesh["vertices"])
    edges = Counter(tuple(sorted((f[i - 1], j))) for f in mesh["faces"] for i, j in enumerate(f))
    assert set(edges.values()) == {2}
    assert len(mesh["vertices"]) - len(edges) + len(mesh["faces"]) == (0 if ring else 2)
    for key in part["scores"]:
        with Image.open(path.parent / f"{key}.png") as capture:
            assert capture.info["mesh_sha256"] == sha256(path)
        assert (path.parent / key / "difference.png").is_file()
    assert reconstruct.reconstruct(*args) == result
    path.write_text("{}")
    with pytest.raises(ValueError, match="checkpoint"):
        reconstruct.reconstruct(*args)


def test_failed_independent_volume_stays_blocked_on_resume(tmp_path, monkeypatch):
    args = fixture(tmp_path)
    folder = args[2] / "part"
    calls = []

    def rebuild(views, masks, center, span):
        calls.append(1)
        return reconstruct.fuse(views, masks, center, span, 20, {}), "independent test"

    monkeypatch.setattr(reconstruct, "_rebuild", rebuild)
    for _ in range(2):
        with pytest.raises(ValueError, match="reconstruction_required"):
            reconstruct.reconstruct(*args)
    assert calls == [1]
    state = read_json(folder / "state.json")
    assert state["iteration"] == 5 and state["best"] == "r000003"
    brief = read_json(folder / "reconstruction.json")
    assert brief["facts"]["scores"] == state["scores"]
    assert brief["facts"]["required_score_per_panel"] == 0.9
    assert "mesh" not in brief["facts"] and "method" not in brief["facts"]


def test_depth_registration_and_no_regression(tmp_path):
    args = fixture(tmp_path)
    setup = read_json(args[1])
    views = setup["subjects"]["part"]["views"]
    views.pop("top")
    views["side"]["azimuth"] = 180
    args[1].write_text(json.dumps(setup))
    with pytest.raises(ValueError, match="nonparallel"):
        reconstruct.reconstruct(*args)
    assert not reconstruct._improved({"a": 0.89, "b": 0.89}, {"a": 0.9, "b": 0.55})


@pytest.mark.blender
def test_reconstructed_geometry_opens_in_blender(tmp_path):
    part = reconstruct.reconstruct(*fixture(tmp_path))["subjects"]["part"]
    example = Path(__file__).resolve().parents[1] / "examples/world/terrace.json"
    data = read_json(example)
    data["models"]["orb"].update(
        geometry="mesh",
        mesh=dict(file=str(Path(part["mesh"]).relative_to(tmp_path)), sha256=part["sha256"]),
    )
    shutil.copytree(example.parent, tmp_path, dirs_exist_ok=True)
    spec = tmp_path / "test.json"
    runner.write(spec, data)
    blender, assets, w, _ = runner.plan(spec, True, None)
    runner._worker(
        blender, tmp_path, w, tmp_path / "model.blend", True, [], assets, tmp_path / "worker.log"
    )
    assert read_json(tmp_path / "world-audit.json")["reopened"]


@pytest.mark.parametrize("automatic", [False, True])
def test_ten_registered_views_with_crops(tmp_path, monkeypatch, automatic):
    """Project an asymmetric ellipsoid analytically through ten registered cameras."""
    from astrally.production.volume import View

    views, cast, panels = {}, {}, []
    for i, key in enumerate(board.CharacterSheets.model_fields):
        label = "lead-" + key
        v = View(
            azimuth=[0, 45, 90, 135, 180, 25, 80, 120, 55, 150][i],
            elevation=[0, 0, 0, 0, 0, 10, 15, 20, -10, -35][i],
            width=1 if i < 6 else 0.56,
            crop=i >= 6,
            target=[0, 0, 0] if i < 6 else [0, 0, 0.12],
        )
        views[label] = v.model_dump()
        cast[key] = label
        grid = (np.mgrid[:96, :96][::-1].transpose(1, 2, 0) - 47.5) * v.width / 96
        axes = v.axes()
        cov = axes @ np.diag([0.305**2, 0.2**2, 0.405**2]) @ axes.T
        dx = grid + axes @ (np.array(v.target) - [0.037, 0, 0])
        mask = ((dx @ np.linalg.inv(cov)) * dx).sum(axis=2) < 1
        im = Image.new("RGBA", (96, 96), (240, 150, 60))
        im.putalpha(Image.fromarray((mask * 255).astype("uint8")))
        f = tmp_path / f"{label}.png"
        im.save(f)
        panels.append(
            dict(
                id=label,
                role="character" if i < 6 else "detail",
                image=dict(file=f.name, sha256=sha256(f)),
                direction="Test",
                preserve=["Boundary"],
            )
        )
    shot = tmp_path / "shot.png"
    Image.new("RGB", (96, 96), "white").save(shot)
    panels.append(
        dict(panels[0], id="shot", role="shot", image=dict(file=shot.name, sha256=sha256(shot)))
    )
    board.write_once(
        tmp_path / "board.json",
        dict(
            version="astrally.image-board/2",
            cast=dict(lead=cast),
            author="Astra",
            request="Test",
            panels=panels,
        ),
    )
    lock = board.freeze(tmp_path / "board.json", diagnostic=True)
    recipe = tmp_path / "setup.json"
    board.write_once(
        recipe, dict(version="astrally.reconstruct/1", subjects=dict(lead=dict(views=views)))
    )
    original = reconstruct._candidate

    def probe(*args):
        assert args[3] < 10
        if args[3] == 1 and not (tmp_path / "resumed").exists():
            (tmp_path / "resumed").touch()
            raise InterruptedError
        return original(*args)

    monkeypatch.setattr(reconstruct, "_candidate", probe)
    args = (lock, None if automatic else recipe, tmp_path / "run")
    with pytest.raises(InterruptedError):
        reconstruct.reconstruct(*args)
    result = reconstruct.reconstruct(*args)
    path = Path(result["assembly"])
    report = read_json(path.parent / "model.json.fit/review/fit.json")
    assert report["initial_fit"]["passed"] and not report["exact"]
    assert len(report["panels"]) == 10
    if automatic:
        poses = read_json(Path(result["registration"]))["poses"]["lead"]
        assert len(poses) == 10
        oblique = poses["lead-body_base"]
        assert oblique["azimuth"] == pytest.approx(25, abs=2)
        assert oblique["elevation"] == pytest.approx(10, abs=2)
        assert poses["lead-eye_shape"]["width"] / poses["lead-front"]["width"] == pytest.approx(
            0.56, abs=0.02
        )
    assert sha256(path.parent / "lead.mesh.json") == result["subjects"]["lead"]["sha256"]
    assert result["subjects"]["lead"]["revisions"] > 1
    assert reconstruct.reconstruct(*args) == result
