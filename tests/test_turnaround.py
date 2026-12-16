"""Eight independent full-body checks with one shared, reopenable mesh."""

import argparse
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.movie.project import read_json, sha256
from astrally.production import board, reconstruct
from astrally.production.turnaround import check_views, verify_turnaround
from astrally.production.volume import View


def _design(root):
    slots = {}
    panels = []
    for i, (role, az) in enumerate(
        {
            **board.TURNAROUND,
            "body_base": 25,
            "hair_texture": 80,
            "eye_shape": 120,
            "nose_shape": 55,
            "mouth_shape": 150,
        }.items()
    ):
        detail = i >= 9
        camera = View(
            azimuth=az,
            elevation=([10, 15, 20, -10, -35][i - 8] if i >= 8 else 0),
            width=0.56 if detail else 1.0,
            target=[0, 0, 0.12] if detail else [0, 0, 0],
        )
        grid = (np.mgrid[:96, :96][::-1].transpose(1, 2, 0) - 47.5) * camera.width / 96
        axes = camera.axes()
        cov = axes @ np.diag([0.305**2, 0.2**2, 0.405**2]) @ axes.T
        dx = grid + axes @ (np.array(camera.target) - [0.037, 0.014, 0])
        mask = ((dx @ np.linalg.inv(cov)) * dx).sum(axis=2) < 1
        im = Image.new("RGBA", (96, 96), (240, 150, 60))
        im.putalpha(Image.fromarray((mask * 255).astype("uint8")))
        key = "lead-" + role
        slots[role] = key
        f = root / f"{key}.png"
        im.save(f)
        panels.append(
            dict(
                id=key,
                role="detail" if detail else "character",
                image=dict(file=f.name, sha256=sha256(f)),
                direction=role,
                preserve=["Silhouette"],
            )
        )
    shot = root / "shot.png"
    Image.new("RGB", (96, 96), "white").save(shot)
    panels.append(
        dict(panels[0], id="shot", role="shot", image=dict(file=shot.name, sha256=sha256(shot)))
    )
    return dict(
        version="astrally.image-board/3",
        cast=dict(lead=slots),
        author="Astra",
        request="Turnaround test",
        panels=panels,
    )


def test_eight_directions_required(tmp_path):
    data = _design(tmp_path)
    spec = tmp_path / "board.json"
    sheets = data["cast"]["lead"]
    for role in board.TURNAROUND:
        key = sheets.pop(role)
        spec.write_text(json.dumps(data))
        with pytest.raises(ValueError, match=role):
            board.freeze(spec)
        sheets[role] = key
    sheets["left"] = sheets["right"]
    spec.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="distinct"):
        board.freeze(spec)


def test_all_directions_reopened(tmp_path, monkeypatch, capsys):
    spec = tmp_path / "board.json"
    board.write_once(spec, _design(tmp_path))
    lock = board.freeze(spec, diagnostic=True)
    original = reconstruct._candidate

    def limited(*args):
        assert args[3] < 12
        return original(*args)

    monkeypatch.setattr(reconstruct, "_candidate", limited)
    result = reconstruct.reconstruct(lock, None, tmp_path / "work")
    report = result["turnaround"]
    assert report["passed"] and not report["art_approved"]
    subject = report["subjects"]["lead"]
    assert subject["minimum"] >= 0.90
    assert len(subject["views"]) == 8
    assert (Path(report["report"]).parent / subject["sheet"]).is_file()
    assert len(result["subjects"]["lead"]["scores"]) == 13
    assert reconstruct.reconstruct(lock, None, tmp_path / "work") == result
    source = Path(result["assembly"])
    model = read_json(source)
    part = model["subjects"]["lead"]
    for role, angle in board.TURNAROUND.items():
        assert subject["views"][role]["azimuth"] == angle
    sheets = board.checked(lock).board.cast["lead"]
    views = {k: View.model_validate(v) for k, v in part["views"].items()}
    views[sheets.left] = views[sheets.right]
    with pytest.raises(ValueError, match="lead.left"):
        check_views("lead", sheets, views)
    # Compress only in depth. Frontal pixels must stay unchanged, profiles must fail.
    path = source.parent / part["mesh"]["file"]
    mesh = read_json(path)
    for v in mesh["vertices"]:
        v[1] *= 0.5
    path.write_text(json.dumps(mesh))
    with pytest.raises(ValueError, match="stale"):
        verify_turnaround(lock, source, tmp_path / "stale")
    part["mesh"]["sha256"] = sha256(path)
    source.write_text(json.dumps(model))
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    args = parser.parse_args(
        ["board", "turnaround", str(lock), str(source), str(tmp_path / "check")]
    )
    assert args.func(args) == 1
    failed = json.loads(capsys.readouterr().out)
    assert not failed["passed"]
    rows = failed["subjects"]["lead"]["views"]
    assert rows["front"]["passed"] and rows["back"]["passed"]
    assert not rows["left"]["passed"] and not rows["right"]["passed"]


def test_preflight_stops_before_solving(tmp_path, monkeypatch, capsys):
    data = _design(tmp_path)
    # A narrower reverse drawing with a different centre and field of view.
    key = "lead-back_right"
    path = tmp_path / f"{key}.png"
    with Image.open(path) as im:
        smaller = im.crop((2, 0, 94, 96))
    smaller.paste((0, 0, 0, 0), (0, 0, 46, 96))
    smaller.save(path)
    next(p for p in data["panels"] if p["id"] == key)["image"]["sha256"] = sha256(path)
    spec = tmp_path / "board.json"
    board.write_once(spec, data)
    lock = board.freeze(spec, diagnostic=True)
    views = {
        panel: dict(azimuth=board.TURNAROUND.get(role, 0))
        for role, panel in data["cast"]["lead"].items()
    }
    views[key]["width"] = 92 / 96
    setup = tmp_path / "cameras.json"
    board.write_once(
        setup, dict(version="astrally.reconstruct/1", subjects=dict(lead=dict(views=views)))
    )
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    out = tmp_path / "review"
    args = parser.parse_args(["board", "preflight", str(lock), str(setup), str(out)])
    assert args.func(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report == read_json(out / "report.json")
    assert report["conflicts"] == 1 and report["unmeasured"] == 0
    assert not report["art_approved"] and report["source_sha256"] == sha256(setup)
    pair = next(row for row in report["pairs"] if row["status"] == "conflict")
    assert pair["panels"] == ["lead-front_left", key]
    assert pair["weaker_iou_upper_bound"] < 0.90
    assert (out / pair["map"]).is_file()
    assert args.func(args) == 2
    monkeypatch.setattr(reconstruct, "_solve", lambda *_: pytest.fail("entered solver"))
    with pytest.raises(ValueError, match="lead-front_left / lead-back_right"):
        reconstruct.reconstruct(lock, setup, tmp_path / "run")


def test_preflight_registered_rays_and_missing_coverage():
    from astrally.production.preflight import _compare_pair

    a = View(azimuth=-45, width=6)
    b = View(azimuth=135, width=8, target=[0, 0, 1])
    first = np.zeros((8, 6))
    first[2:6, 1:4] = 1
    second = np.zeros((8, 8))
    second[3:7, 3:6] = 1
    assert _compare_pair(a, b, first, second, 0.95)["conflict_pixels"] == 0
    second[3, 3:5] = 0
    row = _compare_pair(a, b, first, second, 0.95)
    assert row["conflict_pixels"] == 2
    assert row["weaker_iou_upper_bound"] == pytest.approx(22 / 24)
    assert row["status"] == "conflict"
    assert _compare_pair(a, b, first, second, 0.90)["status"] == "no_conflict_detected"
    for change, reason in (
        (dict(azimuth=123), "non_opposing_axes"),
        (dict(width=8.1), "different_pixel_scales"),
        (dict(target=[0, 0, 0.25]), "subpixel_offset"),
        (dict(target=[0, 0, 10]), "disjoint_frames"),
    ):
        result = _compare_pair(a, b.model_copy(update=change), first, second, 0.95)
        assert result == dict(status="unmeasured", reason=reason)


def test_preflight_auto_and_assembly(tmp_path):
    from astrally.production.preflight import preflight

    spec = tmp_path / "board.json"
    board.write_once(spec, _design(tmp_path))
    lock = board.freeze(spec, diagnostic=True)
    out = tmp_path / "check"
    report = preflight(lock, None, out)
    assert report["conflicts"] == 0 and len(report["pairs"]) == 4
    setup = read_json(out / "registration/cameras.json")
    assembly = tmp_path / "model.json"
    part = setup["subjects"]["lead"]
    part.update(color=[0, 0, 0], mesh=dict(file="unneeded.json", sha256="0" * 64))
    setup.update(
        version="astrally.reconstructed-assembly/1",
        pin="1" * 64,
        board_sha256=report["board_sha256"],
    )
    board.write_once(assembly, setup)
    assert preflight(lock, assembly, tmp_path / "again")["pairs"] == report["pairs"]
    setup["board_sha256"] = "0" * 64
    assembly.write_text(json.dumps(setup))
    with pytest.raises(ValueError, match="another board"):
        preflight(lock, assembly, tmp_path / "wrong")
    for target in (0.89, 1.01, float("nan")):
        with pytest.raises(ValueError, match="target"):
            preflight(lock, None, tmp_path / "invalid", target)


def test_preflight_incomplete_is_not_a_pass(tmp_path, capsys):
    spec = tmp_path / "board.json"
    data = _design(tmp_path)
    board.write_once(spec, data)
    lock = board.freeze(spec, diagnostic=True)
    views = {data["cast"]["lead"][role]: dict(azimuth=az) for role, az in board.TURNAROUND.items()}
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    for angle, expected in ((45, 0), (33, 1)):
        views["lead-front_right"]["azimuth"] = angle
        setup = tmp_path / f"cameras-{angle}.json"
        board.write_once(
            setup, dict(version="astrally.reconstruct/1", subjects=dict(lead=dict(views=views)))
        )
        args = parser.parse_args(
            ["board", "preflight", str(lock), str(setup), str(tmp_path / str(angle))]
        )
        assert args.func(args) == expected
        report = json.loads(capsys.readouterr().out)
        assert report["conflicts"] == 0 and report["unmeasured"] == expected
        assert not report["art_approved"]
