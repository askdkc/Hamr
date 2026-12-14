"""Optical controls and absolute frame selection in the editable world."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageChops

from astrally.blender_bridge.runner import resolve_blender
from astrally.harness import runner
from astrally.harness.contracts import Camera, Finish, Material, Model, World


def _scene() -> dict[str, Any]:
    return {
        "version": "astrally.world/1",
        "brief": "Technical control for a focus pull on a rotating lamp.",
        "width": 128,
        "height": 80,
        "samples": 3,
        "fps": 12,
        "wind": dict(direction=[0, 0, 1], start=0, peak=3, end=6),
        "finish": dict(exposure=0.25, bloom=0.7, contrast=True, denoise=True),
        "materials": {
            "amber": dict(color=[1, 0.5, 0.1], emission=6, coat=0.25, transmission=0.15),
        },
        "models": {
            "lamp": dict(
                material="amber",
                position=[0, 0, 0],
                scale=[0.48, 0.22, 0.26],
                rotation_degrees=[0, 0, 10],
                spin_degrees_s=[0, 0, 180],
                velocity_m_s=[0.24, 0, 0],
                bevel_mm=12,
                smooth=True,
            ),
            "flag": dict(
                material="amber",
                geometry="sheet",
                position=[8, 0, 0],
                scale=[0.2, 0.4, 0.5],
                spin_degrees_s=[720, 0, 0],
                wind_mode="flutter",
                wind=0.1,
                bevel_mm=1,
            ),
        },
        "lights": {
            "key": dict(
                kind="area", position=[1, -1, 2], target=[0, 0, 0], color=[1, 1, 1], power=12
            )
        },
        "cameras": {
            "opening": dict(position=[0, -4, 0], target=[0, 0, 0], f_stop=4),
            "track": dict(
                position=[-1, -4, 0],
                position_end=[1, -4, 0],
                target=[0, 0, 0],
                f_stop=2,
                focus_m=3,
                end_focus_m=5,
                ease=True,
            ),
        },
        "shots": {
            "first": dict(start=0, end=2, camera="opening", intent="Hold"),
            "second": dict(start=2, end=7, camera="track", intent="Travel"),
        },
    }


def test_defaults_and_explicit_flat_shading() -> None:
    """Keep legacy target focus, sphere and cloth shading unless explicitly overridden."""
    data = json.loads((Path(__file__).parents[1] / "examples/world/terrace.json").read_text())
    world = World.model_validate(data)
    assert world.finish == Finish(exposure=0, bloom=0, contrast=False, denoise=False)
    assert not world.cameras["wide"].ease and world.cameras["wide"].focus_m is None
    assert world.models["orb"].smooth and world.models["banner"].smooth
    assert not world.models["beam"].smooth and not world.models["basin"].smooth
    assert not Model.model_validate({**data["models"]["orb"], "smooth": False}).smooth
    assert World.model_validate(world.model_dump()) == world


@pytest.mark.parametrize("control", ["emission", "coat", "transmission"])
def test_material_controls(control: str) -> None:
    """An atlas owns its full shader. The new sockets apply to simple materials."""
    with pytest.raises(ValueError, match="atlas"):
        Material.model_validate({"catalog": "brushed_steel", control: 0.5})
    for value in (-0.01, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            Material.model_validate({"color": [0, 1, 1], control: value})
    if control != "emission":
        with pytest.raises(ValueError):
            Material.model_validate({"color": [0, 1, 1], control: 1.01})


def test_optics_boundaries() -> None:
    """Reject ambiguous focus, non-physical distances and invalid transform controls."""
    lamp = _scene()["models"]["lamp"]
    for field, value in (("bevel_mm", -1), ("smooth", 1), ("spin_degrees_s", [0, 1])):
        with pytest.raises(ValueError):
            Model.model_validate({**lamp, field: value})
    camera = _scene()["cameras"]["track"]
    for field, value in (("focus_m", 0), ("end_focus_m", -2), ("ease", 1), ("f_stop", 0)):
        with pytest.raises(ValueError):
            Camera.model_validate({**camera, field: value})
    for field, invalid in (("exposure", 33), ("bloom", -0.1), ("bloom", 1.01), ("denoise", 1)):
        with pytest.raises(ValueError):
            Finish.model_validate({field: invalid})


def _plan(tmp: Path, bloom: float) -> dict[str, Any]:
    source = tmp / "world.json"
    data = _scene()
    data["finish"]["bloom"] = bloom
    source.write_text(json.dumps(data))
    tools = dict(ffmpeg="test", ffprobe="test", numpy="test")
    _, _, world, _ = runner.plan(source, True, None, lambda: ("unused", tools))
    return dict(world)


@pytest.mark.blender
def test_reopened_world(tmp_path: Path) -> None:
    """Open the saved blend independently and inspect evaluated data at a cut and mid-shot."""
    world = _plan(tmp_path, 0.7)
    scene = tmp_path / "test.blend"
    blender = resolve_blender()
    runner._worker(blender, tmp_path, world, scene, True, [], {}, tmp_path / "worker.log")
    script = """
import bpy, math, runpy, sys
select = runpy.run_path(sys.argv[-1])["requested_frames"]
shot = {"start": 2, "end": 7}
assert list(select(shot)) == [2, 3, 4, 5, 6]
assert select(dict(shot, frames=[6, 3])) == [6, 3]
for invalid in ([], [2, 2], [1], [7], [3.0], None):
    try:
        select(dict(shot, frames=invalid))
    except ValueError:
        continue
    raise AssertionError(invalid)
s = bpy.context.scene
assert s.cycles.device == 'GPU' and s.cycles.use_denoising
assert s.view_settings.look == 'AgX - Medium High Contrast'
assert s.view_settings.exposure == 0.25
tree = s.compositor_effects[0].node_group
glow = next(n for n in tree.nodes if n.bl_idname == 'CompositorNodeGlare')
assert glow.inputs['Type'].default_value == 'Bloom'
assert glow.inputs['Threshold'].default_value > 1 and glow.outputs['Image'].is_linked
lamp = s.objects["lamp"]
assert all(p.use_smooth for p in lamp.data.polygons)
assert tuple(lamp.scale) == (1, 1, 1) and abs(lamp.modifiers[0].width - 0.012) < 1e-6
inputs = lamp.active_material.node_tree.nodes["Principled BSDF"].inputs
assert inputs["Emission Strength"].default_value == 6
assert list(inputs["Emission Color"].default_value) == list(inputs["Base Color"].default_value)
assert inputs["Coat Weight"].default_value == 0.25
assert abs(inputs["Transmission Weight"].default_value - 0.15) < 1e-6
s.frame_set(1)
assert abs(s.camera.data.dof.focus_distance - 4) < 1e-6
for f, u in [(6, 1), (2, 0), (3, 53/512)]:
    s.frame_set(f+1)
    assert abs(lamp.location.x - 0.24*f/12) < 1e-6
    assert abs(math.degrees(lamp.rotation_euler.z) - (10 + 180*f/12)) < 1e-4
    assert abs(s.camera.location.x - (-1+2*u)) < 1e-6
    assert abs(s.camera.data.dof.focus_distance - (3+2*u)) < 1e-6
# At f=3 the wind peaks, while the sheet has turned a half revolution.
flag = s.objects["flag"]
assert abs(math.degrees(flag.rotation_euler.x) - 180) < 1e-4
bow = flag.data.shape_keys.key_blocks["Wind bow"]
assert abs(bow.value + 1) < 1e-6
assert abs(max(v.co.z for v in bow.data) - 0.1) < 1e-6
"""
    command = [blender, "-b", "--factory-startup", "--disable-autoexec", str(scene)]
    command += ["--python-exit-code", "1", "--python-expr", script, "--"]
    subprocess.run([*command, runner.HERE / "blender_world.py"], check=True, timeout=60)


@pytest.mark.blender
@pytest.mark.skipif(os.getenv("RUN_WORLD_METAL") != "1", reason="requires Cycles Metal")
def test_sparse_metal_frames_and_bloom(tmp_path: Path) -> None:
    """Render the same absolute times twice, changing only composited highlight diffusion."""
    images = []
    for bloom in (0.0, 0.7):
        work = tmp_path / str(bloom)
        out = work / "frames"
        out.mkdir(parents=True)
        world = _plan(work, bloom)
        job = {**world["shots"][1], "frames": [6, 3]}
        runner._worker(
            resolve_blender(),
            work,
            world,
            work / "render.blend",
            True,
            [(job, str(out))],
            {},
            work / "worker.log",
        )
        proof = json.loads((out / "device.json").read_text())
        assert proof["engine"] == "CYCLES_METAL" and proof["device"]
        assert [v["frame"] for v in proof["samples"]] == [6, 3]
        assert sorted(f.name for f in out.glob("*.png")) == ["000001.png", "000004.png"]
        with Image.open(out / "000001.png") as im:
            images.append(im.convert("RGB"))
    diff = ImageChops.subtract(images[1], images[0]).convert("L")
    assert sum(diff.histogram()[2:]) > 20


@pytest.mark.blender
@pytest.mark.skipif(os.getenv("RUN_WORLD_METAL") != "1", reason="requires Cycles Metal")
def test_automatic_exposure_repair(tmp_path, monkeypatch):
    """Use a synthetic reference with known exposure, then perturb the editable world."""
    from astrally.movie.project import read_json, sha256

    spec = tmp_path / "scene.json"
    data = _scene()
    data["finish"]["bloom"] = 0.0
    runner.write(spec, data)
    fixture = runner.execute(spec, tmp_path / "fixture", True, None)
    original = Path(fixture["cut"])
    data["original_video"] = dict(file=str(original.relative_to(tmp_path)), sha256=sha256(original))
    data["finish"]["exposure"] -= 2.0
    spec.write_text(json.dumps(data))
    render = runner._worker
    calls = []

    def track(*args):
        calls.append(args[2]["finish"]["exposure"])
        assert len(calls) < 12, calls
        render(*args)

    monkeypatch.setattr(runner, "_worker", track)
    result = runner.execute(spec, tmp_path / "cache", True, None)
    print(calls, [r["minimum"] for r in result["comparisons"]])
    assert calls[1] > calls[0]
    assert read_json(Path(result["repair"]["revision"]))["finish"]["exposure"] > -1.75
    assert min(r["minimum"] for r in result["comparisons"]) >= 0.95


def test_optical_zoom_and_pan_share_the_edit_clock():
    import numpy as np

    from astrally.harness import repair
    from astrally.harness.motion import camera_sample

    data = _scene()
    track = data["cameras"]["track"]
    track.update(lens_mm=36, end_lens_mm=72, target_end=[1, 0, 0])
    for value in (13, 251, float("nan"), True):
        with pytest.raises(ValueError):
            Camera.model_validate({**track, "end_lens_mm": value})
    world = World.model_validate(data)
    camera = world.cameras["track"].model_dump()
    for f, t in [(2, 0), (3, 53 / 512), (4, 0.5), (6, 1)]:
        pose = camera_sample(camera, 2, 7, f)
        assert pose["lens_mm"] == pytest.approx(36 + 36 * t)
        assert pose["target"][0] == pytest.approx(t)
        assert pose["focus_m"] == pytest.approx(3 + 2 * t)
    residual = dict(
        size=[128, 80],
        center_px=[64, 40],
        shift_px=[1, 0],
        rgb_delta=[0, 0, 0],
        exposure_delta=0,
        coverage=0.3,
    )
    shot = world.shots["second"]
    _, basis = repair._projection(world, shot, 6, residual)
    assert np.linalg.norm(basis[0]) == pytest.approx(1 / 256)
    paths = [path for path, _ in repair.edits(world, 6, residual, 1)]
    assert ("cameras", "track", "end_lens_mm") in paths
    assert ("cameras", "track", "target_end") in paths
    assert camera_sample({**camera, "lens_mm": 72, "end_lens_mm": 36}, 2, 7, 6)["lens_mm"] == 36


@pytest.mark.blender
@pytest.mark.skipif(os.getenv("RUN_WORLD_METAL") != "1", reason="requires Cycles Metal")
def test_pan_zoom_occlusion_and_parallax(tmp_path):
    """Check the actual rendered edges against independent perspective calculations."""
    import math

    import numpy as np

    data = _scene()
    data.pop("wind")
    data.update(width=256, height=144, finish={}, samples=4, sky_power=0.05)
    data["lights"]["key"]["power"] = 0
    data["materials"] = {
        "red": dict(color=[1, 0, 0], emission=1),
        "blue": dict(color=[0, 0, 1], emission=1),
    }
    data["models"] = {
        "near": dict(material="red", position=[-0.22, -2, 0], scale=[0.13, 0.004, 0.22]),
        "far": dict(material="blue", position=[0.42, 2, 0], scale=[0.55, 0.004, 0.85]),
    }
    data["cameras"] = dict(
        move=dict(
            position=[-0.54, -4, 0],
            position_end=[0.05, -4, 0],
            target=[-0.54, 0, 0],
            target_end=[0.21, 0, 0],
            lens_mm=32,
            end_lens_mm=52,
            ease=True,
        )
    )
    data["shots"] = dict(cross=dict(start=0, end=7, camera="move", intent="Reveal the blue panel"))
    src = tmp_path / "world.json"
    src.write_text(json.dumps(data))
    tools = dict(ffmpeg="test", ffprobe="test", numpy="test")
    _, assets, world, _ = runner.plan(src, True, None, lambda: ("unused", tools))
    out = tmp_path / "frames"
    out.mkdir()
    runner._worker(
        resolve_blender(),
        tmp_path,
        world,
        tmp_path / "scene.blend",
        True,
        [(world["shots"][0], str(out))],
        assets,
        tmp_path / "worker.log",
    )
    samples = json.loads((out / "device.json").read_text())["samples"]
    assert len(samples) == 7
    for f, sample in enumerate(samples):
        u = f / 6
        t = 10 * u**3 - 15 * u**4 + 6 * u**5
        lens = 32 + 20 * t
        assert sample["lens_mm"] == pytest.approx(lens)
        eye = -0.54 + 0.59 * t
        pan = math.atan2(0.16 * t, 4)

        def pixel(x, depth, lens=lens, eye=eye, pan=pan):
            return 128 + 256 * lens / 36 * math.tan(math.atan2(x - eye, depth) - pan)

        with Image.open(out / f"{f:06d}.png") as image:
            row = np.asarray(image.convert("RGB"), dtype=float)[72]
        red = np.flatnonzero(row[:, 0] - row[:, 2] > 40)
        blue = np.flatnonzero(row[:, 2] - row[:, 0] > 40)
        assert red[0] == pytest.approx(pixel(-0.35, 2), abs=2)
        assert red[-1] + 1 == pytest.approx(pixel(-0.09, 2), abs=2)
        assert blue[-1] + 1 == pytest.approx(pixel(0.97, 6), abs=2)
        for model in data["models"].values():
            x, y, z = model["position"]
            clip = np.asarray(sample["world_to_clip"]) @ [x, y, z, 1]
            assert 128 * (1 + clip[0] / clip[3]) == pytest.approx(pixel(x, y + 4), abs=0.01)
        far_center = round(pixel(0.42, 6))
        if f == 0:
            assert far_center in red
        if f == 6:
            assert far_center in blue and red[-1] < blue[0]
