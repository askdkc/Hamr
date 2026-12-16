"""Exercise the CLI on a synthetic three-frame mechanism, including the middle pose."""

import argparse
import json
import shutil

import pytest
from PIL import Image

from astrally.blender_bridge.runner import resolve_blender, run_blender_script
from astrally.movie.project import read_json, sha256
from astrally.production import board, mechanism


def inputs(root):
    panels = []
    for key, role, color in (("wide", "shot", "green"), ("bearing", "detail", "blue")):
        image = root / f"{key}.png"
        Image.new("RGBA", (128, 96), color).save(image)
        panels.append(
            dict(
                id=key,
                role=role,
                image=dict(file=image.name, sha256=sha256(image)),
                direction="Looking down",
                preserve=["Bearing outline"],
            )
        )
    spec = root / "board.json"
    spec.write_text(
        json.dumps(
            dict(
                version="astrally.image-board/3",
                request="Joint study",
                author="Astra",
                cast={},
                panels=panels,
            )
        )
    )
    lock = board.freeze(spec)
    plan = dict(
        version="astrally.mechanism/1",
        board_sha256=board.checked(lock).digest,
        first_frame=1,
        last_frame=3,
        cameras={"bearing": "Camera"},
        guards=["Stop"],
        joints=dict(
            lever=dict(
                kind="hinge",
                parent="Base",
                child="Lever",
                axis=[0, 0, 1],
                pivot_mm=[10, 0, 0],
                degrees=-90,
                panel="bearing",
            ),
            piston=dict(
                kind="slider",
                parent="Base",
                child="Rod",
                axis=[1, 0, 0],
                millimeters=40,
                panel="bearing",
            ),
        ),
    )
    recipe = root / "plan.json"
    recipe.write_text(json.dumps(plan))
    return lock, recipe, plan


@pytest.mark.parametrize(
    "change",
    [
        {"axis": [0, 0, 0]},
        {"degrees": 180},
        {"degrees": 0},
        {"child": "Base"},
        {"panel": "wide"},
        {"degrees": float("nan")},
        {"millimeters": 20},
    ],
)
def test_joint_validation(tmp_path, change):
    _, _, plan = inputs(tmp_path)
    plan["joints"]["lever"].update(change)
    with pytest.raises(ValueError):
        mechanism.Plan.model_validate(plan)


def test_reject_wrong_board_or_plan_before_blender(tmp_path):
    lock, recipe, plan = inputs(tmp_path)
    scene = tmp_path / "demo.blend"
    scene.write_bytes(b"unused")
    out = tmp_path / "out"
    plan["cameras"]["wide"] = "Other"
    recipe.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="detail panel"):
        mechanism.inspect(lock, recipe, scene, out)
    plan["board_sha256"] = "0" * 64
    recipe.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="pinned"):
        mechanism.inspect(lock, recipe, scene, out)
    assert not out.exists()


BUILD = """
import bpy, sys, math
from pathlib import Path
root = Path(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 0.001
def cube(name, parent=None):
    bpy.ops.mesh.primitive_cube_add(size=6)
    obj = bpy.context.object
    obj.name = name
    obj.parent = parent
    return obj
base = cube("Base")
lever = cube("Lever", base)
rod = cube("Rod", base)
stop = cube("Stop", base)
stop.location = (0, 40, 0)
bpy.ops.object.camera_add(location=(0, 0, 150))
camera = bpy.context.object
camera.data.type = "ORTHO"
camera.data.ortho_scale = 150
scene.camera = camera
bpy.ops.object.light_add(type='SUN')
for i in range(3):
    base.location.x = i * 4
    base.rotation_euler.z = i * 0.1
    theta = -math.pi * i / 4
    lever.rotation_euler.z = theta
    lever.location = (10 + 20*math.cos(theta), 20*math.sin(theta), 0)
    rod.location = (-20 + i*20, 20, 0)
    for obj in [base, rod, lever]:
        obj.keyframe_insert(data_path="location", frame=i+1)
        obj.keyframe_insert(data_path="rotation_euler", frame=i+1)
def save(name):
    bpy.ops.wm.save_as_mainfile(filepath=str(root / (name + ".blend")))
save("clean")
camera.location.x = 1
save("shifted")
camera.location.x = 80
save("cropped")
camera.location.x = 0
rod.location = (28, 22, 0)
rod.rotation_euler.x = 0.1
rod.keyframe_insert(data_path="location", frame=2)
rod.keyframe_insert(data_path="rotation_euler", frame=2)
save("overshoot")
rod.location = (0, 20, 0)
rod.rotation_euler.x = 0
rod.keyframe_insert(data_path="location", frame=2)
rod.keyframe_insert(data_path="rotation_euler", frame=2)
stop.location = (1, 21, 1)
save("collision")
stop.data = rod.data
save("linked")
"""


@pytest.mark.blender
@pytest.mark.skipif(not shutil.which(resolve_blender()), reason="Blender required")
def test_reopen_and_check_every_frame(tmp_path, capsys):
    lock, recipe, plan = inputs(tmp_path)
    script = tmp_path / "build.py"
    script.write_text(BUILD)
    built = run_blender_script(
        script, script_args=[str(tmp_path)], blender_args=["--factory-startup"]
    )
    assert built.success, built.stdout + built.stderr
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())

    def run(scene, out, *args):
        cmd = parser.parse_args(
            [
                "board",
                "mechanism",
                str(lock),
                str(recipe),
                str(tmp_path / f"{scene}.blend"),
                str(tmp_path / out),
                *args,
            ]
        )
        code = cmd.func(cmd)
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    clean = tmp_path / "good"
    before = sha256(tmp_path / "clean.blend")
    code, output = run("clean", "good")
    assert code == 0, output
    result = read_json(clean / "report.json")
    assert result["mechanics_passed"] and not result["art_approved"]
    assert result["end_travel"]["lever"]["travel"] == pytest.approx(-90, abs=0.001)
    assert result["end_travel"]["piston"]["travel"] == pytest.approx(40, abs=0.001)
    assert sha256(tmp_path / "clean.blend") == before == result["scene_sha256"]
    assert (clean / "bearing/review/overlay-50.png").is_file()
    assert (clean / "bearing/review/difference.png").is_file()
    assert (clean / "bearing/review/sheet.png").is_file()
    assert run("clean", "good")[0] == 2
    code, output = run("shifted", "moved", "--previous", str(clean))
    assert code == 2 and "camera registration changed" in output, output
    code, output = run("cropped", "outside")
    assert code == 2 and "outside camera" in output, output
    code, output = run("overshoot", "bad-stroke")
    assert code == 1 and "outside travel" in output, output
    assert "off-axis rotation" in output and "lateral drift" in output

    code, output = run("collision", "bad", "--previous", str(clean))
    assert code == 1, output
    failed = read_json(tmp_path / "bad/report.json")
    assert failed["failed_frames"] == [2] and failed["stress_frame"] == 2
    assert "Rod / Stop" in failed["first_failure"]["issues"][0]
    assert "similarity_delta" in failed["details"]["bearing"]
    code, output = run("linked", "invalid")
    assert code == 2 and "single-user" in output, output
    stale = tmp_path / "bad/bearing/rest.png"
    stale.write_bytes((clean / "bearing/end.png").read_bytes())
    code, output = run("clean", "reused", "--previous", str(tmp_path / "bad"))
    assert code == 2 and "previous comparison changed" in output, output
    plan["joints"]["piston"]["millimeters"] = 45
    plan["joints"]["lever"]["pivot_mm"] = [0, 0, 0]
    recipe.write_text(json.dumps(plan))
    assert run("clean", "different", "--previous", str(clean))[0] == 2
    code, output = run("clean", "drift")
    assert code == 1 and "pivot drift" in output, output
    assert "missed target" in (tmp_path / "drift/measurements.json").read_text()
