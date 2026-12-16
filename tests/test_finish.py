"""Independent diagnostic plates. No film assets or review status are inferred."""

import json
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("cv2")

from astrally.finish import composite, delivery, paint, render, timeline
from astrally.finish.storage import Assets, write


def paint_recipe(tmp_path):
    ink = np.zeros((24, 32), "B")
    ink[3:21, [3, 28]] = 255
    ink[[3, 20], 3:29] = 255
    ink[4:20, 16] = 180
    ink[8, 16] = 0
    Image.fromarray(ink).save(tmp_path / "ink.png")
    recipe = dict(
        line="ink.png",
        end=2,
        gap=1,
        palette={"a": "#aa0000", "b": "#223344", "ink": "#112244"},
        regions={
            "hair": dict(id=300, fill="a", ink="ink", seeds={"0": [6, 7]}),
            "coat": dict(id=1, fill="b", ink="ink", seeds={"0": [20, 10]}),
        },
        script=[
            dict(start=0, name="day", intent="daylight"),
            dict(start=1, name="sunset", intent="warm", overrides={"a": "#bb3300"}),
        ],
    )
    return recipe


def test_gaps_repaint_and_tracking(tmp_path):
    recipe = paint_recipe(tmp_path)
    src = tmp_path / "paint.json"
    write(src, recipe)
    out = tmp_path / "one"
    assert paint.run(src, out)["bridged_pixels"] == 2
    p = np.asarray(Image.open(out / "frame-000001.png"))
    assert np.all(p[4:20, 4:28, 3] == 255) and tuple(p[6, 6]) == (187, 51, 0, 255)
    assert np.load(out / "indices/frame-000001.npz")["labels"][6, 6] == 300
    recipe["palette"]["b"] = "#abcdef"
    write(src, recipe)
    assert paint.run(src, tmp_path / "two", out)["reused"] == 2
    assert Image.open(tmp_path / "two/frame-000001.png").getpixel((19, 6)) == (171, 205, 239, 255)
    recipe["regions"]["hair"]["seeds"]["1"] = [20, 10]
    recipe["regions"]["coat"]["seeds"]["1"] = [6, 7]
    write(src, recipe)
    with pytest.raises(ValueError, match="Temporal"):
        paint.run(src, tmp_path / "three", out)
    assert not (tmp_path / "three").exists()


def test_leak_shadow_and_wrong_reference(tmp_path):
    spec = paint_recipe(tmp_path)
    src = tmp_path / "paint.json"
    write(src, dict(spec, gap=0))
    with pytest.raises(ValueError, match="conflicting"):
        paint.run(src, tmp_path / "bad")
    write(src, dict(spec, reference="ink.png"))
    with pytest.raises(ValueError, match="discrepancy"):
        paint.run(src, tmp_path / "bad")
    spec["regions"]["hair"]["shades"] = {"b": "ink.png"}
    write(src, spec)
    with pytest.raises(ValueError, match="shadow"):
        paint.run(src, tmp_path / "bad")


@pytest.mark.parametrize(
    "op",
    [
        "diffusion",
        "transmission",
        "bloom",
        "halation",
        "rays",
        "fog",
        "focus",
        "motion",
        "contact",
        "grade",
        "grain",
        "rim",
        "flare",
    ],
)
def test_masked_linear_processing(tmp_path, op):
    p = np.zeros((32, 32, 4), "f")
    p[..., 3] = 1
    p[4:28, 8:24, :3] = 1
    paths = {}
    for name, x in [("mask", 16), ("protect", 0)]:
        m = np.zeros((32, 32), "B")
        m[4:28, x : x + 8] = 255
        if name == "protect":
            m[:, :8] = 255
        paths[name] = tmp_path / (name + ".png")
        Image.fromarray(m).save(paths[name])
    paths["field"] = tmp_path / "pass.npy"
    np.save(paths["field"], np.ones((32, 32, 2) if op == "motion" else (32, 32)) * 3)
    node = composite.Node(id="check", op=op, center=[0.25, 0.5], strength=0.3, rgb=[0.2, 0.4, 0.6])
    a = composite.effect(node, p, paths, None, 2, "cpu")
    assert np.array_equal(p[:, 0:8], a[:, 0:8])
    assert np.array_equal(a[..., 3], p[..., 3])
    assert np.isfinite(a).all() and not np.array_equal(a, p)


def test_motion_does_not_leak_transparent_rgb(tmp_path):
    p = np.zeros((16, 16, 4), "f")
    p[..., 1] = 1
    p[:, 8] = [1, 0, 0, 1]
    Image.new("L", (16, 16), 255).save(tmp_path / "mask.png")
    np.save(tmp_path / "v.npy", np.ones((16, 16, 2), "f") * 8)
    paths = dict(mask=tmp_path / "mask.png", field=tmp_path / "v.npy")
    q = composite.effect(composite.Node(id="blur", op="motion"), p, paths, None, 0, "cpu")
    np.testing.assert_array_equal(q[:, 8], p[:, 8])


def test_changed_lut(tmp_path):
    pytest.importorskip("PyOpenColorIO")
    src = tmp_path / "recipe.json"
    write(src, {})
    lut = tmp_path / "test.cube"
    p = np.ones((20, 20, 4), "f")
    for value in (0, 1):
        lut.write_text(f"LUT_1D_SIZE 2\n0 0 0\n{value} {value} {value}\n")
        assets = Assets(src, tmp_path)
        n = composite.Node(id="lut", op="lut", base="edit", field="test.cube")
        result = composite.graph([n], assets, 0, [20, 20], False, "cpu", p)
        assert np.all(result[..., :3] == value)


def test_rational_clock_speed_and_dip():
    clip = timeline.Clip(
        start=7,
        end=14,
        id="one",
        speed="-1/2",
        first=12,
        transition="dip",
        nodes=[composite.Node(op="source", id="image", source="image.png")],
    )
    assert [clip.source_frame(f) for f in range(7, 14)] == [12, 11, 11, 10, 10, 9, 9]
    p = np.ones((16, 16, 4), "f")
    assert not timeline.transition(p, p, clip, 1, 3)[..., :3].any()
    edit = timeline.Edit(fps="30000/1001", size=[16, 16], clips=[clip])
    assert edit.tick(30000) == 48048000
    with pytest.raises(ValueError, match="Gap"):
        edit.check()


def fixture(root, fps="24000/1001"):
    pytest.importorskip("OpenEXR")
    pytest.importorskip("opentimelineio")
    src = root / "edit.json"
    for i in range(9):
        image = np.zeros((180, 320, 3), "B")
        image[:] = [30, 50, 128]
        image[10:90, 20 + i * 8 : 70 + i * 8] = [222, 170, 100]
        Image.fromarray(image).save(root / f"{i}.png")
    with wave.open(str(root / "tone.wav"), "wb") as out:
        out.setparams((1, 2, 48000, 24000, "NONE", ""))
        samples = np.zeros(24000, "<i2")
        samples[5] = 8192
        out.writeframes(samples.tobytes())
    nodes = [dict(id="plate", op="source", source="{frame}.png")]
    recipe = dict(
        fps=fps,
        size=[320, 180],
        clips=[
            dict(id="a", start=0, end=8, nodes=nodes),
            dict(id="b", start=5, end=12, nodes=nodes, transition="wipe"),
        ],
        audio=[dict(start=2, end=8, stem="fx", path="tone.wav", offset=5, delay=7)],
        titles=[dict(text="検査", ruby="けんさ", start=1, end=5, burn=False)],
    )
    write(src, recipe)
    return src


def test_conform_and_reuse(tmp_path):
    src = fixture(tmp_path)
    first = tmp_path / "first"
    report = render.run(src, first)
    assert report["unexpected"] == []
    assert report["audio"]["samples"] == 24024
    with wave.open(str(first / "fx.wav"), "rb") as audio:
        data = timeline.pcm(audio, 24024)
        assert data[4011, 0] == 0.25 and np.count_nonzero(data) == 2
    for ext in ("srt", "vtt", "ass"):
        assert "検査" in (first / f"subtitles.{ext}").read_text()
    log = json.loads((first / "frames.json").read_bytes())
    assert log[6]["sources"] == {"a": 6, "b": 1}
    assert render.run(src, tmp_path / "second", first)["reused"] == 15
    Image.new("RGB", (320, 180), "red").save(tmp_path / "1.png")
    assert render.run(src, tmp_path / "third", first)["reused"] == 13
    with pytest.raises(FileExistsError):
        render.run(src, first)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg"
)
@pytest.mark.parametrize("fps", ["24000/1001", "60", "120"])
def test_master_decode_and_tamper(tmp_path, fps):
    src = fixture(tmp_path, fps)
    out = tmp_path / "first"
    render.run(src, out)
    stats = delivery.run(out, tmp_path / "delivery", ["ffv1"])
    assert stats["profiles"]["ffv1"]["frames"] == 12
    assert delivery.verify(out, tmp_path / "delivery")["profiles"] == stats["profiles"]
    movie = tmp_path / "delivery" / "ffv1.mkv"
    with movie.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="Changed delivery"):
        delivery.verify(out, tmp_path / "delivery")
    (out / "subtitles.srt").write_text("")
    with pytest.raises(ValueError, match="Changed"):
        delivery.checked(out)


def test_title_bounds():
    font = Path("/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc")
    if not font.exists():
        pytest.skip("Japanese system font")
    title = timeline.Title(start=0, end=4, text="演出監督", vertical=True)
    with pytest.raises(ValueError, match="outside"):
        timeline.title_layer(title, font, [320, 180], 1, 0)
    title.size = 24
    title.y = 0.5
    title.ruby = "えんしゅつかんとく"
    assert timeline.title_layer(title, font, [320, 180], 1, 1)[..., 3].max() == 1


def test_cpl_duration(tmp_path):
    from astrally.finish.cinema import check_cpl

    (tmp_path / "CPL.xml").write_text(
        "<CPL><Reel><AssetList>"
        + "".join(
            f"<{kind}><EditRate>24 1</EditRate><IntrinsicDuration>120</IntrinsicDuration>"
            f"<Duration>120</Duration></{kind}>"
            for kind in ("MainPicture", "MainSound")
        )
        + "</AssetList></Reel></CPL>"
    )
    check_cpl(tmp_path, 24, 120)
    with pytest.raises(ValueError, match="length"):
        check_cpl(tmp_path, 24, 121)
    cpl = tmp_path / "CPL.xml"
    cpl.write_text(cpl.read_text().replace("<Duration>120", "<Duration>100", 1))
    with pytest.raises(ValueError, match="mismatch"):
        check_cpl(tmp_path, 24, 120)


def test_frame_edits_preserve_handles_and_linked_cues(tmp_path):
    from astrally.finish import revise
    from astrally.movie.project import read_json

    src = tmp_path / "edit.json"
    nodes = [dict(id="src", op="source", source="plate-{frame}.png")]
    write(
        src,
        dict(
            fps="24",
            size=[320, 180],
            clips=[
                dict(id=k, start=i * 10, end=i * 10 + 10, first=20, nodes=nodes)
                for i, k in enumerate(("a", "b", "c"))
            ],
            titles=[dict(text="確認", burn=False, start=20, end=22)],
        ),
    )
    actions = tmp_path / "changes.json"
    write(
        actions,
        dict(
            changes=[
                dict(op="slide", clip="b", frames=1),
                dict(op="roll", clip="a", frames=-1),
                dict(op="slip", clip="b", frames=4),
                dict(op="ripple", clip="a", frames=3),
                dict(op="trim", clip="c", frames=-1),
                dict(op="split", clip="b", right="new", frames=18),
            ]
        ),
    )
    out = tmp_path / "edit-2.json"
    assert revise.run(src, out, actions)["frames"] == 32
    edit = timeline.Edit.model_validate(read_json(out))
    edit.check()
    assert edit.titles[0].start == 23
    assert [(c.id, c.first, c.start, c.end) for c in edit.clips] == [
        ("a", 20, 0, 13),
        ("b", 23, 13, 18),
        ("new", 28, 18, 24),
        ("c", 21, 24, 32),
    ]
    assert len(read_json(src)["clips"]) == 3


def test_proxy_and_non_destructive_grade(tmp_path):
    src = fixture(tmp_path, "60")
    recipe = json.loads(src.read_text())
    recipe["proxy_size"] = [160, 90]
    for i in range(9):
        with Image.open(tmp_path / f"{i}.png") as master:
            master.resize((160, 90)).save(tmp_path / f"proxy-{i}.png")
    for c in recipe["clips"]:
        c["nodes"][0]["proxy"] = "proxy-{frame}.png"
    write(src, recipe)
    low = tmp_path / "low"
    render.run(src, low, proxy=True)
    with pytest.raises(ValueError, match="full-resolution"):
        delivery.checked(low)
    full = tmp_path / "full"
    assert render.run(src, full, low)["reused"] == 0
    recipe["grade"] = [dict(id="balance", base="edit", op="grade", rgb=[0.5, 1.0, 1.0])]
    write(src, recipe)
    revised = tmp_path / "revised"
    assert render.run(src, revised, full)["reused"] == 15
    before, after = [
        composite.read(folder / "master/frame-000000.exr") for folder in (full, revised)
    ]
    np.testing.assert_array_equal(before[..., 0] / 2, after[..., 0])
    np.testing.assert_array_equal(before[..., 1:], after[..., 1:])


def test_reject_unregistered_subtitles_and_incomplete_grades(tmp_path):
    src = fixture(tmp_path)
    recipe = json.loads(src.read_text())
    recipe["titles"][0]["ruby"] = "よみ\n\nはずれ"
    write(src, recipe)
    with pytest.raises(ValueError, match="ruby"):
        render.run(src, tmp_path / "bad")
    recipe["titles"] = []
    recipe["grade"] = [dict(op="diffusion", base="edit", id="glow")]
    write(src, recipe)
    with pytest.raises(ValueError, match="mask"):
        render.run(src, tmp_path / "bad")


def test_shadow_flicker_within_a_look(tmp_path):
    recipe = paint_recipe(tmp_path)
    recipe["script"] = recipe["script"][:1]
    recipe["regions"]["hair"]["shades"] = {"b": "shadow-{frame}.png"}
    for i in range(2):
        mask = np.zeros((24, 32), "B")
        mask[7:10, 8:12] = 255 * i
        Image.fromarray(mask).save(tmp_path / f"shadow-{i}.png")
    src = tmp_path / "paint.json"
    write(src, recipe)
    paint.run(src, tmp_path / "audit")
    metrics = json.loads((tmp_path / "audit/colors.json").read_bytes())
    assert metrics[1]["temporal"]["hair"]["changed"] == 12
    write(src, dict(recipe, max_color_delta=0))
    with pytest.raises(ValueError, match="Temporal color"):
        paint.run(src, tmp_path / "strict", tmp_path / "audit")


def test_interval_sweep_preserves_layers_and_detects_triples():
    def clip(name, track, a, b, transition="cut"):
        return dict(
            id=name,
            track=track,
            start=a,
            end=b,
            transition=transition,
            nodes=[dict(id="x", op="source", source="x.png")],
        )

    clips = [
        clip("fg", 1, 1, 16),
        clip("next", 0, 6, 20, "dip"),
        clip("base", 0, 0, 12),
        clip("new_fg", 1, 9, 17, "wipe"),
        clip("text", 3, 1, 5),
    ]
    edit = timeline.Edit.model_validate(dict(clips=clips, fps="60", size=[32, 18]))
    edit.check()
    assert list(edit.picture_frames()) == [
        (i, [c for c in edit.clips if c.start <= i < c.end]) for i in range(edit.frames)
    ]
    edit.clips.append(timeline.Clip.model_validate(clip("third", 0, 9, 24, "wipe")))
    with pytest.raises(ValueError, match="Triple"):
        edit.check()


def test_interrupted_checkpoint_repair_and_shared_source(tmp_path, monkeypatch):
    src = fixture(tmp_path)
    cache = tmp_path / "cache"
    out = tmp_path / "recovered"
    clean = tmp_path / "clean"
    original = render.graph

    def interrupt(nodes, assets, frame, *rest):
        if frame == 5:
            raise InterruptedError("stop")
        return original(nodes, assets, frame, *rest)

    with monkeypatch.context() as patch:
        patch.setattr(render, "graph", interrupt)
        with pytest.raises(InterruptedError):
            render.run(src, out, checkpoint=cache)
    assert not out.exists()
    assert len(list(cache.glob("*.exr"))) == 5
    next(cache.glob("*.exr")).write_bytes(b"broken")
    recovered = render.run(src, out, checkpoint=cache)
    # Shots a and b share source frames 0..6, even within the first run.
    assert recovered["checkpoint_hits"] == 11
    render.run(src, clean)
    for file in ["mix.wav", "fx.wav", "frames.json"]:
        assert (out / file).read_bytes() == (clean / file).read_bytes()
    for file in (out / "master").glob("*.exr"):
        np.testing.assert_array_equal(
            composite.read(file), composite.read(clean / "master" / file.name)
        )
    Image.new("RGB", (320, 180), "red").save(tmp_path / "1.png")
    assert render.run(src, tmp_path / "changed", checkpoint=cache)["checkpoint_hits"] == 14
    assert render.run(src, tmp_path / "next", checkpoint=cache)["checkpoint_hits"] == 15


def test_estimate_shared_volume_no_write(tmp_path, monkeypatch):
    src = fixture(tmp_path)
    out = tmp_path / "new"
    from types import SimpleNamespace

    monkeypatch.setattr(render, "disk_usage", lambda _: SimpleNamespace(free=1))
    result = render.estimate(src, out, checkpoint=tmp_path / "cache")
    (volume,) = result["uncompressed_bytes"]
    assert volume["bytes"] == (15 + 15 + 12) * 320 * 180 * 8 + 24024 * 2 * 6
    assert not volume["fits"] and not out.exists() and not (tmp_path / "cache").exists()
