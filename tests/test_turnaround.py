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
    lock = board.freeze(spec)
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
