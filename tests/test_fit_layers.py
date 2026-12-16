"""Layered diagnostics leave independent reconstruction gates intact."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from PIL import Image

from astrally.movie.project import read_json, sha256
from astrally.production import board, fit

spec = spec_from_file_location("fit_layers", Path(__file__).parents[1] / "tools" / "fit_layers.py")
layers = module_from_spec(spec)
spec.loader.exec_module(layers)


def asset(path):
    return dict(file=path.name, sha256=sha256(path))


def inputs(root):
    views, panels, refs, cast = {}, [], {}, {}
    marks = dict(baseline=[[16, 10], [32, 10]], points={"marker": [25, 11]})
    for i, key in enumerate([*board.TurnaroundSheets.model_fields, "shot"]):
        crop = key.endswith(("_texture", "_shape"))
        im = Image.new("RGBA", (48, 48))
        rgb = (140, 42 + i, 10, 255)
        if crop:
            im.paste(rgb, (0, 0, 48, 48))
        else:
            im.paste(rgb, (19, 5, 29, 16))
            im.paste(rgb, (18, 16, 30, 43) if key == "body_base" else (13, 16, 35, 43))
        path = root / f"{key}.png"
        im.save(path)
        role = "shot" if key == "shot" else "detail" if crop else "character"
        panels.append(dict(id=key, image=asset(path), role=role, direction=key, preserve=["size"]))
        if key == "shot":
            continue
        cast[key] = key
        views[key] = dict(
            azimuth=board.TURNAROUND.get(key, 0),
            width=0.15 if crop else 1,
            target=[0.0, 0.0, 0.28 if crop else 0.0],
            crop=crop,
        )
        if key in board.TURNAROUND:
            refs[key] = dict(face=marks, accessories=marks, crops={"portrait": [19, 6, 28, 14]})
            for field, box in (("body", (19, 5, 29, 16)), ("costume", (13, 16, 35, 43))):
                mask = Image.new("L", (48, 48))
                mask.paste(255, box)
                path = root / f"{key}-{field}.png"
                mask.save(path)
                refs[key][field] = asset(path)
    camera = root / "cameras.json"
    board.write_once(
        camera, dict(version="astrally.reconstruct/1", subjects={"actor": dict(views=views)})
    )
    plan = root / "quality.json"
    board.write_once(
        plan,
        dict(
            version="astrally.quality-plan/1",
            cameras_sha256=sha256(camera),
            lighting="neutral",
            display_transform="sRGB",
            panels=refs,
        ),
    )
    path = root / "board.json"
    board.write_once(
        path,
        dict(
            version="astrally.image-board/3",
            author="Astra",
            request="fixture",
            panels=panels,
            cast={"actor": cast},
            quality=asset(plan),
        ),
    )
    lock = board.freeze(path, diagnostic=True)
    board.write_once(
        root / "go.json",
        dict(
            version="astrally.board-go/1",
            board_sha256=board.checked(lock).digest,
            user="test",
            note="fixture",
            decision="go",
        ),
    )
    return lock, camera


def test_reopen_every_panel(tmp_path):
    lock, camera = inputs(tmp_path)
    out = tmp_path / "revision"
    result = layers.run(lock, camera, out, resolution=32)
    assert len(result["panels"]) == 13
    proxy = read_json(out / "proxy" / "diagnostic.json")
    assert len(proxy["masks"]) == 8 and proxy["detail"] == "proxy"
    assert proxy["source_sha256"] == result["source_sha256"]
    assert "marker" in proxy["fitted_vertex_proxies"]
    assert not (out / "model.json.fit" / "observations.json").exists()
    assert not result["quality"]["passed"] and not result["exact"]
    assert result["source_sha256"] == sha256(out / "model.json")
    assert result["initial_fit"]["threshold"] == fit.INITIAL_TARGET
    turn = read_json(out / "turnaround" / "report.json")
    assert turn["source_sha256"] == result["source_sha256"]
    assert len(turn["subjects"]["actor"]["views"]) == 8
    for key, row in result["panels"].items():
        path = out / "model.json.fit" / f"{key}.png"
        assert sha256(path) == row["capture_sha256"]
        with Image.open(path) as im:
            assert im.size == (48, 48)
            assert im.info["mesh_sha256"] == sha256(out / "layered.mesh.json")
    settings = read_json(out / "layers.json")
    mesh = read_json(out / "layered.mesh.json")
    body = layers.undress(mesh, settings["split"])
    assert len(body["faces"]) < len(mesh["faces"])
    with pytest.raises(ValueError, match="separate component"):
        layers.undress(mesh, (1, 1))
    with pytest.raises(FileExistsError):
        layers.run(lock, camera, out, resolution=32)


def test_pinned_camera(tmp_path):
    lock, camera = inputs(tmp_path)
    camera.write_text(camera.read_text() + "\n")
    with pytest.raises(ValueError, match="registered cameras"):
        layers.inputs(lock, camera)


def test_author_cannot_approve(tmp_path):
    lock, camera = inputs(tmp_path)
    path = tmp_path / "go.json"
    path.write_text(path.read_text().replace('"test"', '"aStRa"'))
    with pytest.raises(ValueError, match="Astra"):
        layers.inputs(lock, camera)


def test_opposite_landmark_bound_in_native_pixels(tmp_path):
    lock, camera = inputs(tmp_path)
    _, _, _, subject, _, art, *_ = layers.inputs(lock, camera)
    plan = layers.quality.Plan.model_validate(read_json(tmp_path / "quality.json"))
    # Right and reflected left are 25 and 23 on a 48 px plate. Each baseline is 16.
    rows = layers.opposed_landmarks(plan, subject.views, art)
    row = next(item for item in rows if item["panels"] == ["right", "left"])
    assert row["conflict"] and row["distance_px"] == 2
    assert row["allowed_px"] == pytest.approx(0.64)
    assert row["upper_bound"] == pytest.approx(0.9375)
    plan.panels["left"].face.points["marker"] = [23, 11]
    rows = layers.opposed_landmarks(plan, subject.views, art)
    row = next(
        item for item in rows if item["panels"] == ["right", "left"] and item["group"] == "face"
    )
    assert not row["conflict"] and row["upper_bound"] == 1
