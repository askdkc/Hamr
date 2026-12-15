"""Cycles selection and render evidence, including a reopened CPU-authored scene."""

import hashlib
import os
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrally.blender_bridge.runner import blender_worker, resolve_blender, verify_metal_traces
from astrally.direct.hybrid import Layout
from astrally.movie.project import sha256
from astrally.scripts import file_digest

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "astrally"


@pytest.fixture
def cycles(monkeypatch):
    def device(name, kind="METAL", supported=True):
        return SimpleNamespace(
            id=name, name=name, type=kind, use=True, meets_driver_requirement=supported
        )

    live = [device("gpu"), device("unsupported", supported=False), device("cpu", "CPU")]
    prefs = SimpleNamespace(
        devices=[*live, device("disconnected")],
        get_device_types=lambda context: [("METAL",)],
        get_devices_for_type=lambda kind: live,
        has_active_device=lambda: True,
    )
    addons = {"cycles": SimpleNamespace(preferences=prefs)}
    bpy = SimpleNamespace(context=SimpleNamespace(preferences=SimpleNamespace(addons=addons)))
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.delenv("ASTRALLY_CYCLES_DEVICE", raising=False)
    module = runpy.run_path(str(PACKAGE / "scripts/cycles_device.py"))
    scene = SimpleNamespace(render=SimpleNamespace(), cycles=SimpleNamespace(samples=256))
    return SimpleNamespace(**{k: module[k] for k in ("configure", "require_metal")}), prefs, scene


def test_only_live_supported_gpus_are_enabled(cycles, monkeypatch):
    api, prefs, scene = cycles
    assert api.configure(scene) == "metal"
    assert prefs.compute_device_type == "METAL"
    assert scene.render.engine == "CYCLES" and scene.cycles.device == "GPU"
    assert scene.cycles.denoising_use_gpu and scene.cycles.samples == 256
    assert [d.use for d in prefs.devices] == [True, False, False, False]
    monkeypatch.setenv("ASTRALLY_CYCLES_DEVICE", "cpu")
    assert api.configure(scene) == "cpu"
    assert scene.cycles.device == "CPU" and not scene.cycles.denoising_use_gpu
    assert api.require_metal(scene) == ["gpu"]


@pytest.mark.parametrize("failure", ["missing", "inactive", "unsupported"])
def test_auto_fallback_and_required_metal(cycles, failure, monkeypatch):
    api, prefs, scene = cycles
    if failure == "missing":
        prefs.get_device_types = lambda context: []
    elif failure == "inactive":
        prefs.has_active_device = lambda: False
    else:
        prefs.devices[0].meets_driver_requirement = False
    assert api.configure(scene) == "cpu"
    monkeypatch.setenv("ASTRALLY_CYCLES_DEVICE", "metal")
    with pytest.raises(RuntimeError, match="No usable"):
        api.configure(scene)
    assert api.configure(scene, "cpu") == "cpu"


def test_trace_check_rejects_missing_and_mixed_cpu_work(tmp_path):
    log = tmp_path / "cycles.log"
    metal = "Path tracing on: Apple GPU [METAL_1]\n"
    log.write_text(metal * 2)
    verify_metal_traces(log, 2)
    for extra in (
        "",
        "Denoising on: [METAL_1]",
        "Path tracing on: [CPU]",
        metal.rstrip() + " [CPU]",
    ):
        log.write_text(metal + extra)
        with pytest.raises(ValueError, match="Metal"):
            verify_metal_traces(log, 2)


@pytest.mark.blender
@pytest.mark.skipif(os.getenv("RUN_WORLD_METAL") != "1", reason="requires Cycles Metal")
def test_hybrid_metal_on_reopened_cpu_scene(tmp_path):
    scene = tmp_path / "cpu.blend"
    output = tmp_path / "plates"
    command = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--debug-cycles",
        "--python-exit-code",
        "1",
    ]
    prepare = f"""
import bpy
s = bpy.context.scene
s.render.engine = "CYCLES"
s.cycles.device = "CPU"
s.render.resolution_x = s.render.resolution_y = 96
s.render.resolution_percentage = 100
s.frame_end = 2
s.view_layers[0].name = "背景.test"
s.cycles.samples = 4
s.cycles.use_denoising = True
s.cycles.denoising_use_gpu = False
bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})
"""
    subprocess.run([*command, "--python-expr", prepare], check=True, timeout=60)
    original = sha256(scene)
    script = PACKAGE / "direct/hybrid_blender.py"
    log = tmp_path / "cycles.log"
    with log.open("w") as stream:
        subprocess.run(
            [
                *command,
                scene,
                "-E",
                "CYCLES",
                "-P",
                script,
                "--",
                "--cycles-device",
                "METAL",
                output,
            ],
            env={**os.environ, "ASTRALLY_CYCLES_DEVICE": "auto"},
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=180,
        )
    verify_metal_traces(log, 2)
    denoise = [line for line in log.read_text().splitlines() if "Denoising on:" in line]
    assert len(denoise) == 2 and all("[METAL_" in line for line in denoise)
    layout = Layout.model_validate_json((output / "layout.json").read_text())
    assert layout.cycles_device == "metal" and layout.size == [96, 96]
    assert sha256(scene) == original == layout.scene_sha256
    check_depth = f"""
import OpenEXR, numpy as np
from pathlib import Path
for path in Path({str(output)!r}).glob("frame-*.exr"):
    image = OpenEXR.File(str(path), separate_channels=True)
    parts = {{part.name(): part for part in image.parts}}
    assert "Composite.Combined" in parts
    for key in ("Combined", "Depth", "Normal", "Vector"):
        assert "背景.test." + key in parts
    z = parts["背景.test.Depth"].channels["背景.test.Depth.Z"].pixels
    saved = np.load(path.with_suffix(".npy"), allow_pickle=False)
    assert saved.dtype == np.float32 and np.array_equal(z, saved)
"""
    subprocess.run(
        [*command, "--python-expr", check_depth, "--", "--cycles-device", "METAL"],
        check=True,
        timeout=60,
    )
    assert [row.frame for row in layout.frames] == [1, 2]
    for row in layout.frames:
        for suffix, digest in [("png", row.beauty), ("npy", row.depth), ("exr", row.exr)]:
            assert sha256(output / f"frame-{row.frame:06d}.{suffix}") == digest


@pytest.mark.parametrize("render", [True, False])
def test_headless_mac_arguments_and_script_isolation(monkeypatch, render):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("CODEX_SANDBOX", raising=False)
    monkeypatch.delenv("ASTRALLY_CYCLES_DEVICE", raising=False)
    args = ["試作 1.blend", "--camera", "Scene Camera"]
    flags = blender_worker("script.py", *args, render=render)
    assert flags[flags.index("--") :] == ["--", "--cycles-device", "METAL", *args]
    assert ("-E" in flags) == render
    if render:
        assert flags[:2] == ["-E", "CYCLES"]
    monkeypatch.setattr(sys, "argv", ["blender", "-b", *flags])
    monkeypatch.setenv("ASTRALLY_CYCLES_DEVICE", "auto")
    exec(flags[flags.index("--python-expr") + 1], {})
    assert sys.argv[sys.argv.index("--") + 1 :] == args
    assert os.environ["ASTRALLY_CYCLES_DEVICE"] == ("metal" if render else "auto")


def test_explicit_project_and_per_job_devices(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("CODEX_SANDBOX", raising=False)
    monkeypatch.setenv("ASTRALLY_CYCLES_DEVICE", "cpu")
    assert blender_worker("x.py", device="metal")[-2:] == ["--cycles-device", "METAL"]
    assert blender_worker("x.py")[-2:] == ["--cycles-device", "CPU"]
    assert blender_worker("x.py", env={"ASTRALLY_CYCLES_DEVICE": "auto"})[-1] == "METAL"
    with pytest.raises(ValueError, match="script arguments"):
        blender_worker("x.py", "--cycles-device", "CPU")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("ASTRALLY_CYCLES_DEVICE")
    assert "--cycles-device" not in blender_worker("x.py")


@pytest.mark.blender
@pytest.mark.skipif(os.getenv("RUN_WORLD_METAL") != "1", reason="requires Cycles Metal")
def test_cli_overrides_cpu_without_bpy_gpu_setup(tmp_path):
    script = tmp_path / "probe.py"
    script.write_text("""
import bpy, sys
assert sys.argv[sys.argv.index("--") + 1:] == ["試作 1", "--key", "value"]
scene = bpy.context.scene
assert scene.render.engine == "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 4
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 96
assert bpy.ops.render.render() == {"FINISHED"}
""")
    args = blender_worker(
        script, "試作 1", "--key", "value", render=True, env={"ASTRALLY_CYCLES_DEVICE": "auto"}
    )
    log = tmp_path / "probe.log"
    with log.open("w") as output:
        subprocess.run(
            [
                resolve_blender(),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--debug-cycles",
                "--python-exit-code",
                "1",
                *args,
            ],
            stdout=output,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=120,
        )
    verify_metal_traces(log, 1)


@pytest.mark.parametrize("size", [0, 63, 64, 65, 1 << 20, (2 << 20) + 11])
def test_blender_file_hash_matches_standard_sha256(tmp_path, size, monkeypatch):
    path = tmp_path / "確認.bin"
    data = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
    path.write_bytes(data)
    expected = hashlib.sha256(data).hexdigest()
    assert file_digest.file_sha256(path) == expected
    monkeypatch.setattr(file_digest, "_common_crypto", lambda: None)
    assert file_digest.file_sha256(str(path)) == expected
