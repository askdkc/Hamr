"""Exercise native sampling and the saved Blender > inspection > render boundary."""

import argparse
import json
import os
import shutil

import numpy as np
import pytest
from PIL import Image
from test_mechanism import BUILD, inputs

from astrally.blender_bridge.runner import resolve_blender, run_blender_script
from astrally.direct.shot import Recipe
from astrally.movie.project import read_json, sha256
from astrally.production import board, eye_traces, motion
from astrally.production.inbetween import Track, sample_controls

REST = (
    BUILD.split("for i in range(3):")[0]
    + """
lever.location = (30, 0, 0)
rod.location = (-20, 20, 0)
bpy.ops.object.camera_add(location=(0, 8, 165))
scene.camera = bpy.context.object
scene.camera.name = "Travel"
front = cube("Near")
front.location = (-26, 0, 35)
back = cube("Far")
back.location = (32, 31, -28)
back.shape_key_add(name='Basis')
blink = back.shape_key_add(name='Blink',from_mix=False)
blink.value = 0
for vertex in blink.data:
    vertex.co.y *= 0.1
scene.world = bpy.data.worlds.new("World")
scene.world.color = (0.06, 0.11, 0.17)
bpy.ops.wm.save_as_mainfile(filepath=str(root / 'rest.blend'))
"""
)


def plan_for(root):
    lock, rig, data = inputs(root)
    data.update(first_frame=11, last_frame=19)
    rig.write_text(json.dumps(data))
    plan = dict(
        version="astrally.motion/1",
        board_sha256=data["board_sha256"],
        scene_sha256=sha256(root / "rest.blend"),
        shot="wide",
        first_frame=11,
        edit_start=96,
        fps=24,
        frames=9,
        width=320,
        height=192,
        camera="Travel",
        anchors=dict(foreground="Near", subject="Lever", background="Far"),
        mechanism=dict(file=rig.name, sha256=sha256(rig)),
        channels=["x", "rz", "lens_mm", "focus_m", "joint.lever", "joint.piston"],
        keys=[
            dict(frame=0, values=[-5, 0, 42, 0.13, 0, 0]),
            dict(frame=4, values=[0, 3, 48, 0.165, -40, 15], cue="Focus shifts"),
            dict(frame=8, values=[5, 0, 52, 0.19, -90, 40]),
        ],
    )
    return lock, plan


def invoke(root, plan, take="baked", *options):
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    filename = root / f"{take}.json"
    filename.write_text(json.dumps(plan))
    cmd = parser.parse_args(
        [
            "board",
            "motion",
            str(root / "board.lock.json"),
            str(filename),
            str(root / "rest.blend"),
            str(root / take),
            "--recipe",
            str(root / f"{take}.shot.json"),
            *options,
        ]
    )
    return cmd.func(cmd)


def test_native_controls():
    keys = [
        dict(frame=0, values=[0, 1], velocity=[1, 0]),
        dict(frame=4, values=[2, 3], hold=True),
        dict(frame=7, values=[1, 0]),
        dict(frame=8, values=[-30, 3]),
    ]
    track = Track(9, keys, [0, 8])
    np.testing.assert_allclose(sample_controls(track), list(track.scalar()), atol=1e-6)
    assert track.out[6].tolist() == [2, 3]
    with pytest.raises(ValueError, match="both sides"):
        Track(9, keys, [0, 7])


def test_preflight(tmp_path):
    (tmp_path / "rest.blend").write_bytes(b"placeholder")
    lock, plan = plan_for(tmp_path)
    with pytest.raises(ValueError, match="duplicate motion"):
        motion.Motion.model_validate({**plan, "channels": ["x"] * 6})
    bad = {**plan, "scene_sha256": "0" * 64}
    assert invoke(tmp_path, bad) == 2
    plan["channels"][-1] = "eval"
    assert invoke(tmp_path, plan) == 2
    assert not (tmp_path / "baked").exists()
    assert board.checked(lock).digest == plan["board_sha256"]


def mock_source(root, monkeypatch):
    row = eye_traces.records()[0]
    img = root / "source.png"
    Image.new("RGB", row["source"]["dimensions"], "green").save(img)
    row["source"].update(local_evidence_path=img.name, sha256=sha256(img))
    monkeypatch.setattr(eye_traces, "records", lambda: [row])
    return row["id"]


def test_evidence(tmp_path, monkeypatch):
    trace = mock_source(tmp_path, monkeypatch)
    assert eye_traces.verify_sources(tmp_path)[trace]["side"] == "right"
    (tmp_path / "source.png").write_bytes(b"modified")
    with pytest.raises(ValueError, match="stale"):
        eye_traces.verify_sources(tmp_path)
    with pytest.raises(ValueError, match="unknown"):
        eye_traces.verify_sources(tmp_path, ["missing"])


@pytest.mark.blender
@pytest.mark.skipif(not shutil.which(resolve_blender()), reason="Blender required")
def test_saved_motion(tmp_path, capsys):
    script = tmp_path / "rest.py"
    script.write_text(REST)
    result = run_blender_script(
        script, script_args=[str(tmp_path)], blender_args=["--factory-startup"]
    )
    assert result.success, result.stderr + result.stdout
    lock, plan = plan_for(tmp_path)
    code = invoke(tmp_path, plan)
    assert code == 0, capsys.readouterr()
    folder = tmp_path / "baked"
    spec = tmp_path / "baked.shot.json"
    recipe = Recipe.model_validate(read_json(spec))
    assert recipe.inputs(tmp_path) == [folder / "motion.blend"]
    assert sha256(tmp_path / "rest.blend") == plan["scene_sha256"]
    assert board.check_recipe(recipe, tmp_path, lock, "wide")["art_approved"] is False
    frames = read_json(folder / "camera.json")["frames"]
    assert [r["edit_frame"] for r in frames] == list(range(96, 105))
    assert frames[4]["sample_48k"] == 200000
    assert frames[4]["values"]["lens_mm"] == 48
    assert frames[4]["values"]["focus_m"] == pytest.approx(0.165)
    assert frames[0]["anchors"]["foreground"]["uv"] != frames[-1]["anchors"]["foreground"]["uv"]
    assert read_json(folder / "mechanism/measurements.json")["frames"][4]["joints"]["piston"][
        "travel"
    ] == pytest.approx(15)
    if os.getenv("RUN_MOTION_METAL") == "1":
        take = tmp_path / "film"
        board.render(lock, "wide", spec, take)
        assert board.verify(lock, "wide", take)["art_approved"] is False
    plan["subject_frames"] = [4]
    plan["keys"][1]["values"][0] = 500
    assert invoke(tmp_path, plan, "lost") == 1
    assert read_json(tmp_path / "lost/report.json")["failures"][0]["frame"] == 15
    assert not (tmp_path / "lost.shot.json").exists()
    plan["keys"][1]["values"][0] = 0
    plan["keys"][1]["values"][-1] = 55
    assert invoke(tmp_path, plan, "past", "--previous", str(folder)) == 1
    assert not (tmp_path / "past.shot.json").exists()
    assert read_json(tmp_path / "past/report.json")["failures"]
    camera = folder / "camera.json"
    saved = camera.read_bytes()
    try:
        camera.write_text("{}")
        with pytest.raises(ValueError, match="stale"):
            recipe.inputs(tmp_path)
    finally:
        camera.write_bytes(saved)


def test_custom_channels_and_limits(tmp_path):
    (tmp_path / "rest.blend").write_bytes(b"test")
    _, plan = plan_for(tmp_path)
    plan.pop("mechanism")
    plan.update(channels=["x"], keys=[dict(frame=0, values=[1]), dict(frame=8, values=[2])])
    assert motion.Motion.model_validate(plan).sample(None)[4]["x"] == 1.5
    plan["keys"][1]["frame"] = 7
    with pytest.raises(ValueError, match="both ends"):
        motion.Motion.model_validate(plan).sample(None)
    plan["keys"][1]["frame"] = 8
    plan["keys"][1]["velocity"] = [12]
    plan["channels"] = ["lens_mm"]
    with pytest.raises(ValueError, match="positive"):
        motion.Motion.model_validate(plan).sample(None)
    plan.update(
        channels=["blink.lid"],
        eyes={"lid": dict(actor="test", trace="test", side="left", mesh="Eye", shape="Blink")},
    )
    with pytest.raises(ValueError, match="blink outside"):
        motion.Motion.model_validate(plan).sample(None)


@pytest.mark.blender
@pytest.mark.skipif(not shutil.which(resolve_blender()), reason="Blender required")
def test_blink_and_cast_fit(tmp_path, monkeypatch, capsys):
    """Synthetic independent test files, never production fit receipts."""
    from astrally.production import fit

    script = tmp_path / "rest.py"
    script.write_text(REST)
    built = run_blender_script(
        script, script_args=[str(tmp_path)], blender_args=["--factory-startup"]
    )
    assert built.success, built.stdout + built.stderr
    actor = {}
    panels = []
    source = tmp_path / "rest.blend"
    folder = tmp_path / "rest.blend.fit"
    folder.mkdir()
    for i, view in enumerate(["wide", *board.TurnaroundSheets.model_fields]):
        if i:
            actor[view] = view
        art = tmp_path / (view + ".png")
        image = Image.new("RGB", (32, 32), (70 + i, 110, 240))
        image.save(art)
        if i:
            image.convert("RGBA").save(folder / art.name)
        role = "shot" if not i else ("character" if i <= 9 else "detail")
        panels.append(
            dict(
                id=view,
                role=role,
                direction="Test",
                preserve=["Outline"],
                image=dict(file=art.name, sha256=sha256(art)),
            )
        )
    spec = tmp_path / "board.json"
    from test_character_art import add_test_reviews

    add_test_reviews(
        tmp_path,
        dict(
            version="astrally.image-board/3",
            cast={"test": actor},
            author="Astra",
            request="Control test",
            panels=panels,
        ),
    )
    lock = board.freeze(spec)
    trace = mock_source(tmp_path, monkeypatch)
    plan = dict(
        version="astrally.motion/1",
        scene_sha256=sha256(source),
        board_sha256=board.checked(lock).digest,
        shot="wide",
        frames=5,
        width=160,
        height=120,
        fps=24,
        camera="Travel",
        anchors=dict(foreground="Near", subject="Far", background="Base"),
        channels=["blink.right"],
        eyes={"right": dict(actor="test", trace=trace, side="right", mesh="Far", shape="Blink")},
        keys=[dict(frame=0, values=[0]), dict(frame=2, values=[1]), dict(frame=4, values=[0])],
    )
    args = ["--evidence-root", str(tmp_path)]
    assert invoke(tmp_path, plan, "unfit", *args) == 2
    assert "missing character fit" in capsys.readouterr().err
    fit.measure(lock, source)
    plan["eyes"]["right"]["side"] = "left"
    assert invoke(tmp_path, plan, "wrong", *args) == 2
    assert "anatomical side" in capsys.readouterr().err
    plan["eyes"]["right"]["side"] = "right"
    assert invoke(tmp_path, plan, "eyes", *args) == 0, capsys.readouterr()
    rows = read_json(tmp_path / "eyes/camera.json")["frames"]
    assert [r["values"]["blink.right"] for r in rows] == [0, 0.5, 1, 0.5, 0]
    assert read_json(tmp_path / "eyes/motion.json")["eye_panels"] == {"right": "eye_shape"}
    with pytest.raises(ValueError, match="missing character fit"):
        board.render(lock, "wide", tmp_path / "eyes.shot.json", tmp_path / "no-fit")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_timed_comparison(tmp_path):
    import subprocess

    from astrally.direct.shot import _compare_motion
    from astrally.harness.comparison import MismatchError

    def clip(name, pattern, frames):
        path = tmp_path / name
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                pattern,
                "-frames:v",
                str(frames),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(path),
            ],
            check=True,
        )
        return dict(file=name, sha256=sha256(path))

    original = clip(
        "original.mp4", "color=c=white:s=128x96:r=24,drawbox=color=black:t=fill:enable='lt(n,2)'", 5
    )
    clip("movie.mp4", "color=c=white:s=128x96:r=24", 3)

    def pin(name, data):
        path = tmp_path / name
        board.write_once(path, data)
        return dict(file=name, sha256=sha256(path))

    pin("job.json", dict(input=str(tmp_path / "test.json")))
    camera = pin(
        "camera.json",
        dict(
            camera="C",
            frames=[
                dict(frame=i, world=[], projection=[], values=dict(lens_mm=40, focus_m=2))
                for i in [1, 2, 3]
            ],
        ),
    )
    for offset in (2, 0):
        folder = tmp_path / str(offset)
        folder.mkdir()
        shutil.copyfile(tmp_path / "camera.json", folder / "camera.json")
        plan = dict(
            camera="C",
            shot="wide",
            board_sha256="a" * 64,
            width=128,
            height=96,
            fps=24,
            frames=3,
            first_frame=1,
            edit_start=offset,
            original_video=original,
        )
        motion_pin = pin(f"{offset}/motion.json", dict(plan=plan))
        report = pin(
            f"{offset}/report.json",
            dict(
                version="astrally.motion-report/1",
                passed=True,
                failures=[],
                scene_sha256="b" * 64,
                shot="wide",
                board_sha256="a" * 64,
                files={"camera.json": camera["sha256"], "motion.json": motion_pin["sha256"]},
            ),
        )
        recipe = Recipe.model_validate(
            dict(
                version="astrally.render/1",
                reference=original,
                origin="test",
                direction="test",
                width=128,
                height=96,
                fps=24,
                pivot=[0, 0, 0],
                yaw=[0] * 3,
                source=dict(
                    kind="blend", scene=dict(file="test.blend", sha256="b" * 64), motion=report
                ),
            )
        )
        if offset:
            files = _compare_motion(recipe, tmp_path, capture=True)
            assert read_json(files[0])["original_frames"] == [2, 3, 4]
            assert _compare_motion(recipe, tmp_path, capture=False) == files
        else:
            with pytest.raises(MismatchError):
                _compare_motion(recipe, tmp_path, capture=True)


def test_long_take_keeps_orbit_limit_and_pixel_budget(tmp_path):
    (tmp_path / "rest.blend").write_bytes(b"test")
    lock, plan = plan_for(tmp_path)
    plan.update(frames=120, width=640, height=360)
    target = board._target(lock, "wide")
    shot = motion._recipe(
        motion.Motion.model_validate(plan), target, tmp_path / "take", tmp_path, "0" * 64, "1" * 64
    )
    assert len(shot.yaw) == 120
    raw = shot.model_dump()
    raw["yaw"][1] = 10
    with pytest.raises(ValueError, match="combined with yaw"):
        Recipe.model_validate(raw)
    raw["source"].pop("motion")
    with pytest.raises(ValueError, match="48 frames"):
        Recipe.model_validate(raw)
    plan["width"] = 1280
    with pytest.raises(ValueError, match="megapixel"):
        motion._recipe(
            motion.Motion.model_validate(plan),
            target,
            tmp_path / "take",
            tmp_path,
            "0" * 64,
            "1" * 64,
        )
