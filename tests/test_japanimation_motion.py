"""Geometric registration targets, independent of any production character."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from astrally.direct import cli, motion
from astrally.direct.pose import Key, Rig, breakdowns, poses, sample
from astrally.movie.project import read_json, sha256


def fixture(root: Path):
    def layer(name, length, color, z):
        image = Image.new("RGBA", (length + 16, 16), (0, 255, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (1, 1, length + 14, 14), radius=7, fill=color, outline="#111827", width=2
        )
        draw.ellipse((length + 5, 5, length + 10, 10), fill="white")
        path = root / f"{name}.png"
        image.save(path)
        cel = dict(
            frame=10, path=path.name, sha256=sha256(path), approved_by="fixture", pivot=[8, 8], z=z
        )
        return dict(name=name, length=length, cels=[cel])

    upper = layer("upper", 60, "#009BB8", 1)
    upper["ik"] = dict(child="lower", x=132, y=120, bend="positive")
    lower = dict(layer("lower", 50, "#EF8844", 2), parent="upper")
    tail = dict(
        layer("tail", 36, "#8464CC", 0), parent="upper", angle=-80, spring=dict(hz=3, damping=0.5)
    )
    return dict(
        character="lead",
        size=[200, 160],
        fps=60,
        start=10,
        endExclusive=70,
        x=[dict(frame=10, value=58), dict(frame=45, value=112)],
        y=60,
        bones=[upper, lower, tail],
        breakdown_px=1,
    )


def run(root, recipe, *extra):
    path = root / "motion.json"
    path.write_text(json.dumps(recipe))
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    args = parser.parse_args(["direct", "motion", str(path), str(root / "take"), *extra])
    return motion.command(args)


def test_native_pose_and_saved_contact(tmp_path):
    recipe = fixture(tmp_path)
    result = run(tmp_path, recipe)
    assert result["frames"] == 60 and result["review"] == "pending"
    report = read_json(Path(result["report"]))
    assert report["guide_sha256"] == sha256(tmp_path / "take/motion.json")
    qc = report["quality"]
    assert qc["max_length_error_px"] < 1e-10 and qc["max_contact_error_px"] < 1e-10
    assert 2 < len(qc["review_frames"]) < 60 and qc["max_step_px"] > 0
    assert qc["updates_per_second"] >= 55
    for frame, row in enumerate(report["frames"], 10):
        assert row["frame"] == frame and row["kind"] == "rig"
        assert row["joints"]["lower"]["tip"] == pytest.approx([132, 120])
        assert row["joints"]["upper"]["tip"] == row["joints"]["lower"]["base"]
        path = tmp_path / f"take/frames/frame-{frame:06d}.png"
        assert sha256(path) == row["sha256"]
        with Image.open(path) as image:
            assert image.mode == "RGBA" and image.size == (200, 160)
            # Measure the white marker itself after rasterization, including edge pixels.
            rgba = np.asarray(image.crop((126, 114, 138, 126)), dtype=float)
            weight = np.maximum(0, rgba[:, :, 2] - 100) * rgba[:, :, 3]
            y, x = np.indices(weight.shape)
            assert weight.sum() > 0
            for axis in (x, y):
                assert np.average(axis + 0.5, weights=weight) == pytest.approx(6, abs=0.05)
            assert image.getpixel((0, 0))[3] == 0
    # Parent has landed while the secondary layer is still settling.
    rows = report["frames"]
    assert rows[35]["joints"]["upper"] == rows[-1]["joints"]["upper"]
    assert rows[35]["joints"]["tail"] != rows[-1]["joints"]["tail"]
    with pytest.raises(FileExistsError):
        run(tmp_path, recipe)


def test_hermite_and_adaptive_breakdowns():
    keys = [Key(frame=0, value=0), Key(frame=10, value=10)]
    assert sample(keys, 2.5, 60) == 1.5625
    assert sample(keys, -2, 60) == 0 and sample(keys, 12, 60) == 10
    for key in keys:
        key.velocity = 60
    assert sample(keys, 2.5, 60) == pytest.approx(2.5)
    assert breakdowns([[complex(i)] for i in range(6)], {0, 5}, 0.1) == [0, 5]
    assert breakdowns([[0j], [2j], [0j]], {0, 2}, 1) == [0, 1, 2]


def test_depth_swap_and_intentional_hold(tmp_path):
    recipe = fixture(tmp_path)
    a, b, _ = recipe["bones"]
    del a["ik"], b["parent"]
    a["cels"].append(dict(a["cels"][0], frame=12, z=4))
    recipe.update(bones=[a, b], x=50, endExclusive=15)
    qc = run(tmp_path, recipe)["quality"]
    assert qc["repeated_frames"] == [11, 13, 14]
    assert qc["updates_per_second"] == 24 and qc["max_contact_error_px"] is None
    assert qc["review_frames"] == [10, 11, 12, 14]
    for n, color in [(11, (239, 136, 68)), (12, (0, 155, 184))]:
        with Image.open(tmp_path / f"take/frames/frame-{n:06d}.png") as image:
            assert image.getpixel((70, 60))[:3] == color


def test_local_rotation_arc_and_spring_reset(tmp_path):
    data = fixture(tmp_path)
    a, b, c = data["bones"]
    del a["ik"]
    a["angle"] = [dict(frame=10, value=0), dict(frame=30, value=180)]
    rig = Rig.model_validate(data)
    sequence = list(poses(rig))
    assert sequence == list(poses(rig))
    middle = sequence[10][1]
    assert middle["upper"].angle == pytest.approx(math.pi / 2)
    assert middle["lower"].tip.imag == pytest.approx(170)
    assert middle["tail"].angle < math.radians(10)


@pytest.mark.parametrize(
    "fault",
    [
        "hash",
        "order",
        "cycle",
        "length",
        "target",
        "conflict",
        "empty",
        "fps",
        "nonfinite",
        "first",
        "opaque",
    ],
)
def test_invalid_take_is_not_published(tmp_path, fault):
    data = fixture(tmp_path)
    a, b, c = data["bones"]
    cel = a["cels"][0]
    if fault == "hash":
        cel["sha256"] = "f" * 64
    if fault == "order":
        data["x"].reverse()
    if fault == "cycle":
        a["parent"] = "lower"
    if fault == "length":
        b["length"] = 0
    if fault == "target":
        a["ik"]["x"] = 500
    if fault == "conflict":
        b["angle"] = 50
    if fault == "empty":
        data["endExclusive"] = 10
    if fault == "fps":
        data["fps"] = 23
    if fault == "nonfinite":
        a["ik"]["y"] = math.inf
    if fault == "first":
        cel["frame"] = 12
    if fault == "opaque":
        path = tmp_path / cel["path"]
        Image.new("RGB", (16, 16), "white").save(path)
        cel["sha256"] = sha256(path)
    with pytest.raises(ValueError):
        run(tmp_path, data)
    assert not (tmp_path / "take").exists()


def test_continuous_skin_and_fold_detection(tmp_path):
    pytest.importorskip("cv2")
    data = fixture(tmp_path)
    a, b, c = data["bones"]
    del a["ik"], b["cels"]
    a["length"] = 30
    b["length"] = 30
    b["angle"] = [dict(frame=10, value=0), dict(frame=20, value=60)]
    a["cels"][0]["skin"] = dict(child="lower", radius=16)
    data.update(x=50, bones=[a, b], endExclusive=21)
    run(tmp_path, data)
    for i in range(11):
        with Image.open(tmp_path / f"take/frames/frame-{10 + i:06d}.png") as image:
            assert image.getpixel((80, 60))[3] == 255
            assert image.getpixel((52, 60))[3] == 255
            if i == 0:
                assert image.getpixel((110, 60))[:3] == (255, 255, 255)
            if i == 10:
                assert image.getpixel((95, 86))[3] == 255
                assert image.getpixel((110, 60))[3] == 0
    (tmp_path / "take").rename(tmp_path / "previous")
    b["angle"] = 180
    with pytest.raises(ValueError, match="Folded skin"):
        run(tmp_path, data)
    assert not (tmp_path / "take").exists()


def test_edit_clock_cast_and_cut(tmp_path):
    recipe = fixture(tmp_path)
    movie = tmp_path / "movie"
    movie.write_bytes(b"pinned")
    pin = dict(file=movie.name, sha256=sha256(movie))
    camera = tmp_path / "camera.json"
    frames = [dict(frame=i, shot=1) for i in range(70)]
    edit = tmp_path / "cut.json"
    plan = dict(
        original_video=pin,
        camera=camera.name,
        start=10,
        endExclusive=70,
        fps=60,
        castByShot={"1": ["lead"], "2": ["lead"]},
    )
    options = ["--edit", str(edit), "--project", str(tmp_path)]
    for rate, shot, actor in [(30, 1, "lead"), (60, 2, "lead"), (60, 1, "other"), (60, 1, "lead")]:
        frames[-1]["shot"] = shot
        camera.write_text(json.dumps(dict(original_video=pin, frames=frames)))
        plan["castByShot"]["1"] = [actor]
        edit.write_text(json.dumps(dict(plan, fps=rate)))
        if (rate, shot, actor) == (60, 1, "lead"):
            result = run(tmp_path, recipe, *options)
            assert read_json(Path(result["report"]))["edit"]["edit_sha256"] == sha256(edit)
        else:
            with pytest.raises(ValueError, match="one shot"):
                run(tmp_path, recipe, *options)
