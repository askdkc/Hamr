import json
from pathlib import Path

import pytest
from PIL import Image

from hamr.direct import shot
from hamr.movie.project import sha256
from hamr.production import board


def setup_board(tmp_path):
    for name in ("hero.png", "eyes.png"):
        Image.new("RGB", (32, 32), "blue").save(tmp_path / name)
    data = {
        "version": "astrally.image-board/1",
        "author": "Astra",
        "request": "Make a moonlit short",
        "panels": [
            dict(
                id=id_,
                role=role,
                image=dict(file=f, sha256=sha256(tmp_path / f)),
                direction="Moon from screen left",
                preserve=["Outer lash taper"],
            )
            for id_, role, f in [("hero", "shot", "hero.png"), ("eyes", "detail", "eyes.png")]
        ],
    }
    spec = tmp_path / "board.json"
    spec.write_text(json.dumps(data))
    return spec, data


def test_board_lock_handoff_and_stale_input(tmp_path):
    spec, _ = setup_board(tmp_path)
    lock = board.freeze(spec)
    with pytest.raises(FileExistsError):
        board.freeze(spec)
    data = board.handoff(lock, "hero")
    assert data["request"] == "Make a moonlit short"
    assert data["supporting_panels"][0]["id"] == "eyes"
    assert not data["art_approved"]
    with pytest.raises(ValueError, match="unknown shot"):
        board.handoff(lock, "eyes")
    Image.new("RGB", (32, 32), "red").save(tmp_path / "eyes.png")
    with pytest.raises(ValueError, match="stale or missing"):
        board.handoff(lock, "hero")


def test_reject_non_image_and_tampered_lock(tmp_path):
    spec, data = setup_board(tmp_path)
    lock = board.freeze(spec)
    state = json.loads(lock.read_text())
    state["board"]["request"] = "A replacement"
    lock.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="locked digest"):
        board.handoff(lock, "hero")
    fake = tmp_path / "fake.png"
    fake.write_text("not an image")
    data["panels"][0]["image"] = {"file": fake.name, "sha256": sha256(fake)}
    invalid = tmp_path / "bad.json"
    invalid.write_text(json.dumps(data))
    with pytest.raises(OSError):
        board.freeze(invalid)


def test_render_refuses_wrong_panel_even_when_bytes_match(tmp_path, monkeypatch):
    spec, data = setup_board(tmp_path)
    lock = board.freeze(spec)
    recipe = tmp_path / "shot.json"
    recipe.write_text(
        json.dumps(
            dict(
                version="astrally.render/1",
                backend="blender",
                width=64,
                height=64,
                fps=12,
                pivot=[0, 0, 0],
                yaw=[0],
                direction="Test",
                origin="Test",
                reference=data["panels"][1]["image"],
                source={"kind": "blend", "scene": {"file": "test.blend", "sha256": "0" * 64}},
            )
        )
    )
    monkeypatch.setattr(shot, "render", lambda *a, **kw: pytest.fail("renderer ran"))
    with pytest.raises(ValueError, match="selected locked board panel"):
        board.render(lock, "hero", recipe, Path("unused"))
