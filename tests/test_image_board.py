import argparse
import json
from pathlib import Path

import pytest
from PIL import Image

from hamr.direct import shot
from hamr.movie.project import sha256
from hamr.production import board, overlay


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
    assert "astrally-cinematic-review" in data["agent_context"]["skills"]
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


def subject(path, size=(32, 32), color=(255, 0, 0, 255)):
    image = Image.new("RGBA", size)
    image.putpixel((1, 1), color)
    image.putpixel((2, 1), (255, 0, 0, 128))
    image.save(path)
    return path


def test_overlay_cli_preserves_coverage_and_does_not_grant_approval(tmp_path, capsys):
    art = tmp_path / "art.png"
    Image.new("RGB", (32, 32), "blue").save(art)
    cg = subject(tmp_path / "cg.png")
    before = (sha256(art), sha256(cg))
    out = tmp_path / "r01"
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    args = parser.parse_args(["board", "overlay", str(art), str(cg), str(out)])
    assert args.func(args) == 0
    info = json.loads(capsys.readouterr().out)
    assert Path(info["viewer"]).is_file()
    assert info["target"] == {"reference_sha256": before[0]}
    assert info["render_sha256"] == sha256(out / "render.png") == before[1]
    assert not info["art_approved"] and info["previous_sha256"] is None
    with Image.open(out / "overlay-50.png") as half:
        assert half.size == (32, 32)
        assert half.getpixel((0, 0)) == (0, 0, 255, 255)
        assert half.getpixel((1, 1)) == (128, 0, 127, 255)
        assert half.getpixel((2, 1)) == (64, 0, 191, 255)
    assert args.func(args) == 2  # cannot overwrite a revision
    assert (sha256(art), sha256(cg)) == before


def test_overlay_matches_previous_to_exact_panel_and_render(tmp_path):
    spec, data = setup_board(tmp_path)
    data["panels"][1]["preserve"] = ["<script>bad()</script>"]
    spec.write_text(json.dumps(data))
    lock = board.freeze(spec)
    first = subject(tmp_path / "a.png")
    second = subject(tmp_path / "b.png", color=(0, 255, 0, 255))
    old = tmp_path / "r01"
    new = tmp_path / "r02"
    overlay.compare(lock, first, old, "eyes")
    result = overlay.compare(lock, second, new, "eyes", old)
    assert result["target"]["board_sha256"] == board.checked(lock).digest
    assert result["previous_sha256"] == sha256(new / "previous.png") == sha256(first)
    assert result["render_sha256"] == sha256(second)
    assert "&lt;script&gt;bad()" in (new / "index.html").read_text()
    with pytest.raises(ValueError, match="different target"):
        overlay.compare(lock, second, tmp_path / "bad", "hero", old)
    with pytest.raises(ValueError, match="unknown board panel"):
        overlay.compare(lock, second, tmp_path / "bad", "missing")
    (old / "render.png").write_bytes(second.read_bytes())
    with pytest.raises(ValueError, match="previous render changed"):
        overlay.compare(lock, second, tmp_path / "bad", "eyes", old)
    (tmp_path / "eyes.png").write_bytes(second.read_bytes())
    with pytest.raises(ValueError, match="stale or missing"):
        overlay.compare(lock, second, tmp_path / "bad", "eyes")


def test_overlay_refuses_invalid_registration(tmp_path):
    art = tmp_path / "art.png"
    Image.new("RGB", (32, 32), "blue").save(art)
    out = tmp_path / "bad"
    file = tmp_path / "subject.png"
    with pytest.raises(ValueError, match="equal pixel dimensions"):
        overlay.compare(art, subject(file, size=(32, 33)), out)
    with pytest.raises(ValueError, match="own reference"):
        overlay.compare(file, file, out)
    Image.new("RGB", (32, 32), "green").save(file)
    with pytest.raises(ValueError, match="RGBA"):
        overlay.compare(art, file, out)
    for alpha in (0, 128, 255):
        Image.new("RGBA", (32, 32), (255, 0, 0, alpha)).save(file)
        with pytest.raises(ValueError, match="clear background"):
            overlay.compare(art, file, out)
    assert not out.exists()
