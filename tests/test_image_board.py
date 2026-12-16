import argparse
import json
from pathlib import Path

import pytest
from PIL import Image

from astrally.direct import shot
from astrally.movie.project import sha256
from astrally.production import board, overlay


def setup_board(tmp_path):
    for name in ("hero.png", "eyes.png"):
        Image.new("RGB", (32, 32), "blue").save(tmp_path / name)
    data = {
        "version": "astrally.image-board/2",
        "cast": {},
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


def test_handoff_routes_only_the_selected_panel(tmp_path):
    spec, data = setup_board(tmp_path)
    data["request"] = "夜の会話から風景へ"
    data["panels"][0]["direction"] = "二人の会話"
    data["panels"][1].update(role="shot", direction="海岸の風景")
    spec.write_text(json.dumps(data))
    lock = board.freeze(spec)
    before = lock.read_bytes()
    assert board.handoff(lock, "hero")["scene_skills"]["shots"] == {"hero": ["dialogue"]}
    assert board.handoff(lock, "eyes")["scene_skills"]["shots"] == {"eyes": ["landscape"]}
    assert lock.read_bytes() == before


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


def add_character(root, data, name):
    sheets = data["cast"][name] = {}
    for view in (
        "front",
        "front_three_quarter",
        "side",
        "back_three_quarter",
        "back",
        "body_base",
        "hair_texture",
        "eye_shape",
        "nose_shape",
        "mouth_shape",
    ):
        panel_id = sheets[view] = f"{name}-{view}"
        path = root / f"{panel_id}.png"
        Image.new("RGB", (32, 32), (len(data["panels"]), 0, 0)).save(path)
        data["panels"].append(
            dict(
                data["panels"][0],
                id=panel_id,
                role="character" if len(sheets) <= 6 else "detail",
                image={"file": path.name, "sha256": sha256(path)},
            )
        )


def test_every_character_requires_complete_distinct_artwork(tmp_path):
    spec, data = setup_board(tmp_path)
    add_character(tmp_path, data, "one")
    add_character(tmp_path, data, "two")
    sheets = data["cast"]["two"]
    for view, panel in list(sheets.items()):
        del sheets[view]
        spec.write_text(json.dumps(data))
        with pytest.raises(ValueError, match=f"cast.two.{view}"):
            board.freeze(spec)
        sheets[view] = panel

    for invalid, message in [
        ("one-front", "distinct image"),
        ("hero", "character panel"),
        ("missing", "character panel"),
    ]:
        sheets["front"] = invalid
        spec.write_text(json.dumps(data))
        with pytest.raises(ValueError, match=message):
            board.freeze(spec)
    sheets["front"] = "two-front"
    spec.write_text(json.dumps(data))
    lock = board.freeze(spec, diagnostic=True)
    assert board.handoff(lock, "hero")["cast"] == data["cast"]
    (tmp_path / "two-mouth_shape.png").unlink()
    with pytest.raises(ValueError, match="stale or missing"):
        board.checked(lock)


def test_empty_cast_cannot_include_character_panels(tmp_path):
    spec, data = setup_board(tmp_path)
    data["panels"][1]["role"] = "character"
    spec.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="require a cast"):
        board.freeze(spec)


def test_legacy_locks_remain_readable_only(tmp_path):
    from astrally.movie.project import fingerprint

    spec, data = setup_board(tmp_path)
    del data["cast"]
    spec.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="cast"):
        board.freeze(spec)
    data["version"] = "astrally.image-board/1"
    spec.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="new locks"):
        board.freeze(spec)
    lock = tmp_path / "existing.lock.json"
    lock.write_text(json.dumps({"board": data, "digest": fingerprint(data)}))
    assert board.checked(lock).digest == fingerprint(data)


@pytest.mark.parametrize("pixel", [(2, 0, 1, 255), (2, 0, 0, 254)])
def test_fit_repair_loop_and_world_gate(tmp_path, capsys, pixel):
    from types import SimpleNamespace

    from astrally.harness.runner import _art
    from astrally.production.fit import require_fit

    spec, data = setup_board(tmp_path)
    add_character(tmp_path, data, "lead")
    spec.write_text(json.dumps(data))
    lock = board.freeze(spec, diagnostic=True)
    state = board.checked(lock)
    world = SimpleNamespace(board=shot.Asset(file=lock.name, sha256=sha256(lock)), shots=["hero"])
    go = tmp_path / "go.json"
    go.write_text(
        json.dumps(
            dict(
                version="astrally.board-go/1",
                board_sha256=state.digest,
                user="Test",
                note="test",
                decision="go",
            )
        )
    )
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    for i in (1, 2):
        source = tmp_path / f"world-{i}.json"
        source.write_text(str(i))
        folder = tmp_path / (source.name + ".fit")
        folder.mkdir()
        args = parser.parse_args(["board", "fit", str(lock), str(source)])
        assert args.func(args) == 2
        assert not (folder / "review").exists()
        assert _art(source, world, True, None)["technical_only"]
        with pytest.raises(ValueError, match="missing character fit"):
            _art(source, world, False, go)
        for key in data["cast"]["lead"].values():
            with Image.open(tmp_path / f"{key}.png") as art:
                cg = art.convert("RGBA")
            if i == 1 and key == "lead-front":
                cg.putpixel((7, 9), pixel)
            cg.save(folder / f"{key}.png")
        assert args.func(args) == (1 if i == 1 else 0)
        report = json.loads(capsys.readouterr().out)
        assert len(report["panels"]) == 10 and not report["art_approved"]
        row = report["panels"]["lead-front"]
        if i == 1:
            assert row["different_pixels"] == 1 and row["bounds"] == [7, 9, 8, 10]
            with Image.open(folder / "review/lead-front/difference.png") as mask:
                assert mask.getpixel((7, 9)) == 255
            with pytest.raises(ValueError, match="repair"):
                _art(source, world, False, go)
        else:
            assert report["exact"] and require_fit(state, tmp_path, source)["character_fit_sha256"]
            # A legacy exact fit remains inspectable but cannot replace art review.
            with pytest.raises(ValueError, match="character_art"):
                _art(source, world, False, go)
            source.write_text("changed")
            with pytest.raises(ValueError, match="stale"):
                require_fit(state, tmp_path, source)
            source.write_text(str(i))
            cg.save(folder / "lead-front.png")
            with pytest.raises(ValueError, match="repair"):
                require_fit(state, tmp_path, source)


def test_initial_fit_requires_every_view_of_every_character(tmp_path):
    from astrally.production.fit import measure

    spec, data = setup_board(tmp_path)
    for name in ("one", "two"):
        add_character(tmp_path, data, name)
    spec.write_text(json.dumps(data))
    lock = board.freeze(spec, diagnostic=True)
    for i in (1, 2):
        source = tmp_path / f"model-{i}.blend"
        source.write_text(str(i))
        folder = tmp_path / (source.name + ".fit")
        folder.mkdir()
        for sheets in data["cast"].values():
            for key in sheets.values():
                with Image.open(tmp_path / f"{key}.png") as im:
                    cg = im.convert("RGBA")
                if key == "two-back":
                    cg.putalpha(229 if i == 1 else 230)
                cg.save(folder / f"{key}.png")
        report = measure(lock, source)
        stage = report["initial_fit"]
        assert len(report["panels"]) == 20
        assert stage["weakest"] == "two-back"
        assert stage["passed"] == (i == 2)
        assert stage["below_target"] == (["two-back"] if i == 1 else [])
        assert not report["exact"]
