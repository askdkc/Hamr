import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from astrally.harness.contracts import World
from astrally.harness.runner import _cached, _seal, plan, review
from astrally.movie.project import fingerprint, sha256
from astrally.production.board import freeze

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "world"


def setup_source(tmp_path):
    for f in EXAMPLE.iterdir():
        shutil.copyfile(f, tmp_path / f.name)
    return tmp_path / "terrace.json"


def save(path, data):
    path.write_text(json.dumps(data))


def mock_runtime():
    return "/not-executed", {"numpy": "testing", "ffmpeg": "testing", "ffprobe": "testing"}


def compiled(src, technical=True, approval=None):
    return plan(src, technical, approval, mock_runtime)[3]


def keys(data):
    return {r["id"]: r["key"] for r in data["shots"]}


def test_dependency_keys_separate_art_camera_lighting_and_wind(tmp_path):
    source = setup_source(tmp_path)
    raw = json.loads(source.read_text())
    ref = compiled(source)
    raw["shots"]["wide"]["intent"] = "Changed creative notes"
    save(source, raw)
    assert keys(compiled(source)) == keys(ref)
    raw["cameras"]["close"]["lens_mm"] += 5
    save(source, raw)
    alternate = compiled(source)
    assert keys(alternate)["wide"] == keys(ref)["wide"]
    assert keys(alternate)["close"] != keys(ref)["close"]
    assert alternate["models"] == ref["models"] and alternate["audio_key"] == ref["audio_key"]
    raw["wind"]["intensity"] = 0.25
    save(source, raw)
    moved = compiled(source)
    assert keys(moved)["wide"] != keys(alternate)["wide"]
    assert keys(moved)["close"] == keys(alternate)["close"]
    assert moved["audio_key"] != alternate["audio_key"]
    raw["lights"]["sunset"]["power"] += 0.2
    save(source, raw)
    assert all(keys(compiled(source))[n] != v for n, v in keys(moved).items())
    assert compiled(source)["audio_key"] == moved["audio_key"]


def test_texture_changed_at_same_path_is_rejected_or_invalidates_users_only(tmp_path):
    source = setup_source(tmp_path)
    data = json.loads(source.read_text())
    first = compiled(source)
    im = source.parent / "banner.jpg"
    Image.new("RGB", (8, 8), "red").save(im)
    with pytest.raises(ValueError, match="stale or missing"):
        compiled(source)
    data["materials"]["cloth"]["albedo"]["sha256"] = sha256(im)
    save(source, data)
    second = compiled(source)
    assert first["materials"]["cloth"] != second["materials"]["cloth"]
    assert keys(first)["wide"] != keys(second)["wide"]
    assert keys(first)["close"] == keys(second)["close"]


def test_go_is_required_and_no_longer_valid_after_art_changes(tmp_path):
    source = setup_source(tmp_path)
    raw = json.loads(source.read_text())
    with pytest.raises(ValueError, match="explicit user GO"):
        compiled(source, False)
    pic = tmp_path / "board.png"
    Image.new("RGB", (24, 24), "tan").save(pic)
    board = tmp_path / "board.json"
    board_raw = {
        "version": "astrally.image-board/2",
        "cast": {},
        "author": "Astra",
        "request": "fixture data",
        "panels": [
            {
                "id": name,
                "role": "shot",
                "image": {"file": pic.name, "sha256": sha256(pic)},
                "direction": "match glow",
                "preserve": ["silhouette"],
            }
            for name in raw["shots"]
        ],
    }
    save(board, board_raw)
    lock = freeze(board)
    raw["board"] = {"file": lock.name, "sha256": sha256(lock)}
    save(source, raw)
    go = tmp_path / "go.json"
    save(
        go,
        {
            "version": "astrally.board-go/1",
            "board_sha256": fingerprint(board_raw),
            "user": "Test owner",
            "note": "test GO",
            "decision": "go",
        },
    )
    assert not compiled(source, False, go)["art"]["technical_only"]
    Image.new("RGB", (24, 24), "blue").save(pic)
    with pytest.raises(ValueError, match="stale or missing"):
        compiled(source, False, go)


def test_two_actual_review_records_must_pin_present_cut_and_board(tmp_path):
    files = [tmp_path / "astra.json", tmp_path / "user.json"]
    target = {
        "art": {"technical_only": False, "board_sha256": "1" * 64, "user_go": {"user": "Owner"}},
        "cut_sha256": "2" * 64,
        "review_target_sha256": "3" * 64,
        "intent": {"wide": "Blue-hour light"},
    }
    data = dict(
        version="astrally.world-review/1",
        board_sha256="1" * 64,
        cut_sha256="2" * 64,
        review_target_sha256="3" * 64,
        verdict="accept",
        observations={"wide": "The approved rim is visible."},
    )
    save(files[0], dict(**data, role="astra", reviewer="Astra"))
    save(files[1], dict(**data, role="user", reviewer="Owner"))
    assert review(target, *files)["status"] == "accepted"
    save(files[0], {**data, "role": "astra", "reviewer": "Astra", "verdict": "revise"})
    assert review(target, *files)["status"] == "revise"
    target["review_target_sha256"] = "4" * 64
    with pytest.raises(ValueError, match="each review"):
        review(target, *files)


def test_cache_rejects_replaced_frames(tmp_path):
    png = tmp_path / "frame.png"
    png.write_bytes(b"first")
    _seal(tmp_path, "key", ["frame.png"], {"captured": True})
    assert _cached(tmp_path, "key", ["frame.png"])["captured"]
    png.write_bytes(b"other")
    with pytest.raises(ValueError, match="cache bytes"):
        _cached(tmp_path, "key", ["frame.png"])


def test_camera_crossing_target_and_wrong_members_fail(tmp_path):
    raw = json.loads(setup_source(tmp_path).read_text())
    raw["cameras"]["close"].update(position=[0, 1, 0], position_end=[0, -1, 0], target=[0, 0, 0])
    with pytest.raises(ValueError, match="look point"):
        World.model_validate(raw)
