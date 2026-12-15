"""Measure fresh CPU and Metal Cycles plate renders on the same saved Blender scene."""

import argparse
import json
import re
import subprocess
import time
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image

from astrally.blender_bridge.runner import (
    require_blender_access,
    resolve_blender,
    verify_metal_traces,
)
from astrally.direct.hybrid import Layout
from astrally.movie.project import sha256

WORKER = Path(__file__).resolve().parents[1] / "src/astrally/direct/hybrid_blender.py"
FIXTURE = """
import bpy, sys
s = bpy.context.scene
s.render.engine = "CYCLES"
s.cycles.device = "CPU"
s.render.resolution_x, s.render.resolution_y = 640, 360
s.render.resolution_percentage = 100
s.render.fps = 24
s.frame_end = 4
s.cycles.use_adaptive_sampling = False
s.cycles.use_denoising = True
s.cycles.samples, s.cycles.seed = 64, 42
cube = bpy.data.objects["Cube"]
for frame in range(1, 5):
    cube.rotation_euler.z = 0.12 * frame
    cube.keyframe_insert("rotation_euler", frame=frame)
bpy.ops.mesh.primitive_plane_add(size=24, location=(0, 0, -1))
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""
START_PROFILE = """
import bpy, cProfile
p = bpy.app.driver_namespace["profile"] = cProfile.Profile()
p.enable()
"""
END_PROFILE = """
import bpy, pstats
p = bpy.app.driver_namespace.pop("profile")
p.disable()
pstats.Stats(p).sort_stats('tottime').print_stats(25)
"""


def run(command, scene, output, device, profile=False):
    log = output.with_suffix(".log")
    cmd = [*command, str(scene), "-E", "CYCLES", "--debug-cycles"]
    if profile:
        cmd.extend(["--python-expr", START_PROFILE])
    cmd.extend(["-P", str(WORKER)])
    if profile:
        cmd.extend(["--python-expr", END_PROFILE])
    cmd.extend(["--", "--cycles-device", device, str(output)])
    with log.open("x") as stream:
        begin = time.perf_counter()
        subprocess.run(cmd, check=True, stdout=stream, stderr=subprocess.STDOUT, timeout=1800)
        wall = time.perf_counter() - begin
    layout = Layout.model_validate_json((output / "layout.json").read_bytes())
    n = len(layout.frames)
    if layout.cycles_device != device.lower() or layout.scene_sha256 != sha256(scene):
        raise ValueError(f"Device or input changed in {output}")
    if device == "METAL":
        verify_metal_traces(log, n)
    text = log.read_text()
    for label in ("Path tracing on:", "Denoising on:"):
        lines = [line for line in text.splitlines() if label in line]
        tag = "[METAL_" if device == "METAL" else "[CPU"
        if len(lines) != n or any(tag not in line for line in lines):
            raise ValueError(f"Expected {n} {device} records for {label} in {log}")

    def times(label):
        values = [float(v) for v in re.findall(r"\|\s+" + label + r"\s+([0-9.e+-]+)", text)]
        if len(values) != n:
            raise ValueError(f"Missing {label} timings in {log}")
        return values

    return dict(
        device=device,
        wall_s=wall,
        tracing_s=times("Path Tracing"),
        denoising_s=times("Denoiser"),
        cycles_s=times("Total render time:"),
        blender=layout.blender,
        output=output.name,
    )


def compare(left, right):
    differences = []
    files = sorted(left.glob("frame-*.png"))
    if not files or [p.name for p in files] != sorted(p.name for p in right.glob("frame-*.png")):
        raise ValueError("Frame sets differ")
    for a in files:
        b = right / a.name
        with Image.open(a) as cpu, Image.open(b) as gpu:
            if cpu.size != gpu.size or cpu.mode != gpu.mode:
                raise ValueError(f"Frame formats differ at {a.name}")
            delta = np.abs(np.asarray(cpu, dtype=np.int16) - np.asarray(gpu, dtype=np.int16))
        z = np.load(a.with_suffix(".npy")) - np.load(b.with_suffix(".npy"))
        differences.append(
            dict(
                frame=a.name,
                rgb_mae=float(delta.mean()),
                rgb_max=int(delta.max()),
                depth_max=float(np.abs(z).max()),
            )
        )
    return differences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene", type=Path, help="Saved single-layer plate scene with denoising")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("Provide a positive run count")
    require_blender_access()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    command = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
    ]
    scene = args.scene.resolve(strict=True) if args.scene else out / "fixture.blend"
    if not args.scene:
        subprocess.run(
            [*command, "--python-expr", FIXTURE, "--", "--cycles-device", "METAL", str(scene)],
            check=True,
            timeout=60,
        )
    pin = sha256(scene)
    devices = ["CPU", "METAL"]
    warmup = [run(command, scene, out / f"{d}-profile", d, profile=True) for d in devices]
    trials = []
    for i in range(args.runs):
        for d in devices if i % 2 == 0 else reversed(devices):
            trials.append(run(command, scene, out / f"{d}-{i}", d))
    if sha256(scene) != pin:
        raise ValueError("Scene changed during the benchmark")
    wall = {d: median(r["wall_s"] for r in trials if r["device"] == d) for d in devices}
    result = dict(
        scene_sha256=pin,
        worker_sha256=sha256(WORKER),
        warmup=warmup,
        trials=trials,
        median_wall_s=wall,
        speedup=wall["CPU"] / wall["METAL"],
        differences=[compare(out / f"CPU-{i}", out / f"METAL-{i}") for i in range(args.runs)],
    )
    report = out / "results.json"
    report.write_text(json.dumps(result, indent=2, allow_nan=False))
    print(wall, f"{result['speedup']:.2f}x", report)


if __name__ == "__main__":
    main()
