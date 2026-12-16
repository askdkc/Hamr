"""Synthetic images exercise review evidence only. No fixture makes an artistic decision."""

import argparse
import json
from types import SimpleNamespace

import pytest
from PIL import Image, PngImagePlugin
from test_turnaround import _design

from astrally.direct.shot import Asset
from astrally.docs.production import agent_context
from astrally.harness import cli as world_cli
from astrally.harness.runner import _art
from astrally.movie.project import sha256
from astrally.production import board, fit


def _pin(path):
    return dict(file=path.name, sha256=sha256(path))


def _save(path, data):
    path.write_text(json.dumps(data))
    return _pin(path)


def _cli(*args):
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    args = parser.parse_args(["board", *map(str, args)])
    return args.func(args)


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


def test_review_to_production(tmp_path, evidence, capsys):
    for name in ("master", "sheet"):
        assert _cli("schema", "--for", name) == 0
        assert "decision" in json.loads(capsys.readouterr().out)["required"]
        assert _cli("art-check", tmp_path / f"{name}.json") == 0
        result = json.loads(capsys.readouterr().out)
        assert result["evidence_valid"] and not result["art_approved"]
    assert _cli("lock", tmp_path / "board.json") == 0
    lock = tmp_path / "board.lock.json"
    assert board.handoff(lock, "shot")["character_art"] == evidence[2]["character_art"]
    source = tmp_path / "world.json"
    source.write_text("fixture")
    world = SimpleNamespace(board=Asset(**_pin(lock)), shots=["shot"])
    go = tmp_path / "go.json"
    _save(
        go,
        dict(
            version="astrally.board-go/1",
            board_sha256=board.checked(lock).digest,
            user="fixture",
            note="test",
            decision="go",
        ),
    )
    with pytest.raises(ValueError, match="missing character fit"):
        _art(source, world, False, go)
    folder = tmp_path / "world.json.fit"
    folder.mkdir()
    for key in evidence[2]["cast"]["lead"].values():
        with Image.open(tmp_path / f"{key}.png") as image:
            image.convert("RGBA").save(folder / f"{key}.png", compress_level=0)
    assert fit.measure(lock, source)["exact"]
    assert _art(source, world, False, go)["character_fit_sha256"]


def test_missing_review_is_diagnostic_only(tmp_path, evidence, capsys):
    spec = tmp_path / "board.json"
    del evidence[2]["character_art"]
    _save(spec, evidence[2])
    assert _cli("lock", spec) == 2
    assert "character_art" in capsys.readouterr().err
    assert not (tmp_path / "board.lock.json").exists()
    lock = board.freeze(spec, diagnostic=True)
    world = SimpleNamespace(board=Asset(**_pin(lock)), shots=["shot"])
    assert _art(spec, world, True, None)["technical_only"]
    go = tmp_path / "go.json"
    args = SimpleNamespace(op="go", lock=lock, user="fixture", note="test", out=go)
    assert world_cli.main(args) == 2
    assert "character_art" in capsys.readouterr().err
    assert not go.exists()


@pytest.mark.parametrize("change", ["single", "self", "reject", "copy", "scores"])
def test_master_gate(tmp_path, evidence, change):
    master = evidence[0]
    if change == "single":
        del master["candidates"]["a"]
    if change == "self":
        master["director"] = " MAKER "
    if change == "reject":
        master["decision"] = "reject"
    if change == "copy":
        path = tmp_path / "duplicate.png"
        info = PngImagePlugin.PngInfo()
        info.add_text("title", "Another candidate")
        with Image.open(tmp_path / "a-front.png") as image:
            image.save(path, pnginfo=info)
        master["candidates"]["b"]["front"] = _pin(path)
    if change == "scores":
        del master["identity"]
        master["ssim"] = 1.0
    _save(tmp_path / "master.json", master)
    assert _cli("art-check", tmp_path / "master.json") == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("azimuth", 44.9),
        ("projection", "perspective"),
        ("elevation", 5),
        ("roll", 1),
        ("scale", 1.1),
        ("target", [0, 1, 0]),
        ("model_sha256", "f" * 64),
        ("pose", "walk"),
    ],
)
def test_bad_orbit(tmp_path, evidence, key, value):
    sheet = evidence[1]
    sheet["views"]["front_right"][key] = value
    _save(tmp_path / "sheet.json", sheet)
    assert _cli("art-check", tmp_path / "sheet.json") == 2


@pytest.mark.parametrize(
    "change", ["creator", "director", "reject", "missing", "swap", "actor", "model"]
)
def test_sheet_gate(tmp_path, evidence, change):
    master, sheet, spec = evidence
    if change in ("creator", "director"):
        sheet["reviewer"] = master[change].upper()
    if change == "reject":
        sheet["decision"] = "reject"
    if change == "missing":
        del sheet["studies"]["body_base"]
    if change == "swap":
        slots = spec["cast"]["lead"]
        slots["left"], slots["right"] = slots["right"], slots["left"]
    if change == "actor":
        master["actor"] = "other"
        sheet["master"] = _save(tmp_path / "master.json", master)
    if change == "model":
        sheet["model"] = sheet["studies"]["eye_shape"]
    spec["character_art"]["lead"] = _save(tmp_path / "sheet.json", sheet)
    _save(tmp_path / "board.json", spec)
    assert _cli("lock", tmp_path / "board.json") == 2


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


def test_art_gate_reaches_agents():
    context = agent_context()
    for guide in (
        context["instructions"],
        *[
            context["skills"][key]
            for key in (
                "astrally-cg-production",
                "astrally-image-board",
                "japanimation-workflow",
                "astra-workflows",
            )
        ],
    ):
        assert "Character Art Quality Gate" in guide
    assert "art-check master.json" in context["skills"]["astrally-image-board"]
