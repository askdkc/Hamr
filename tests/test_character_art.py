"""Synthetic images exercise review evidence only. No fixture makes an artistic decision."""

import json

import pytest
from PIL import Image
from test_turnaround import _design

from astrally.movie.project import sha256
from astrally.production import board


def _pin(path):
    return dict(file=path.name, sha256=sha256(path))


def _save(path, data):
    path.write_text(json.dumps(data))
    return _pin(path)


@pytest.fixture
def evidence(tmp_path):
    return add_test_reviews(tmp_path, _design(tmp_path))


def add_test_reviews(tmp_path, spec):
    (actor,) = spec["cast"]
    images = {p["id"]: p["image"] for p in spec["panels"]}
    model = tmp_path / "design.blend"
    model.write_bytes(b"synthetic model fixture")
    candidates = {}
    for i, key in enumerate(("a", "b")):
        candidate = dict(critique=["Tucked chin", "Raised chin"][i])
        for j, view in enumerate(("front", "three_quarter")):
            path = tmp_path / f"{key}-{view}.png"
            Image.new("RGB", (64, 64), (40, i, j)).save(path)
            candidate[view] = _pin(path)
        candidates[key] = candidate
    master = dict(
        version="astrally.character-master/1",
        actor=actor,
        creator="maker",
        director="director",
        candidates=candidates,
        selected="a",
        identity="Quiet lean",
        face_and_expression="Soft lids",
        silhouette_and_costume="Offset collar",
        line_and_color="Warm shadows",
        decision="accept",
    )
    sheet = dict(
        version="astrally.character-sheet/1",
        master=_save(tmp_path / "master.json", master),
        model=_pin(model),
        views={},
        studies={},
        reviewer="qa",
        decision="accept",
        identity_and_appeal="Lean preserved",
        face_consistency="Eye corners align",
        hair_construction="Part visible",
        garment_construction="Cuff seams visible",
        body_alignment="Shoulder overlay",
        editability="Collar edit",
        native_detail="Lashes visible",
    )
    for key, panel in spec["cast"][actor].items():
        if key in board.TURNAROUND:
            sheet["views"][key] = dict(
                image=images[panel],
                model_sha256=sha256(model),
                pose="rest",
                projection="orthographic",
                azimuth=board.TURNAROUND[key] % 360,
                elevation=0,
                roll=0,
                scale=1,
                target=[0, 0, 0],
            )
        else:
            sheet["studies"][key] = images[panel]
    spec["character_art"] = {actor: _save(tmp_path / "sheet.json", sheet)}
    _save(tmp_path / "board.json", spec)
    return master, sheet, spec


@pytest.mark.parametrize("file", ["design.blend", "a-front.png", "master.json", "sheet.json"])
def test_review_chain_rechecked(tmp_path, evidence, file):
    lock = board.freeze(tmp_path / "board.json")
    with (tmp_path / file).open("ab") as changed:
        changed.write(b" ")
    with pytest.raises(ValueError, match="stale or missing"):
        board.checked(lock)


def test_archive_reopens_without_originals(tmp_path, evidence):
    from astrally.procedural.compiler import copy_assets

    lock = board.freeze(tmp_path / "board.json")
    digest = board.checked(lock).digest
    go = _save(
        tmp_path / "go.json",
        dict(
            version="astrally.board-go/1",
            board_sha256=digest,
            user="fixture",
            note="test",
            decision="go",
        ),
    )
    world = dict(
        version="astrally.world/2",
        duration=2,
        seed=1,
        board=_pin(lock),
        go=go,
        generators=dict(prop=dict(type="physics.body", mode="dynamic", size_m=[1, 1, 1])),
        cameras=dict(shot=dict(position=[0, -5, 1], target=[0, 0, 1])),
    )
    target = tmp_path / "archive"
    copy_assets(world, tmp_path, target)
    (tmp_path / "design.blend").write_bytes(b"changed")
    assert board.checked(target / lock.name).digest == digest
