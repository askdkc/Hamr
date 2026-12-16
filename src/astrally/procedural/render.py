"""Render a technical take through Astrally's existing headless Cycles bridge."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

from PIL import Image

from astrally.blender_bridge.runner import blender_worker, resolve_blender, verify_metal_traces
from astrally.movie.project import read_json, sha256

from .checkpoints import Checkpoints, publish
from .compiler import check_approval, load


def _sources(hybrid):
    package = Path(__file__).resolve().parent
    names = [
        "blender_procedural.py",
        "checkpoints.py",
        "runtime.py",
        "schooling.py",
        "finishes_blender.py",
        "../scripts/cycles_device.py",
        "../scripts/groom_nodes.py",
        "../harness/blender_world.py",
        "../surface/materials_blender.py",
        "../harness/motion.py",
        "audio.py",
    ]
    if hybrid:
        names.append("../direct/hybrid_blender.py")
    return {name: sha256(package / name) for name in names}


def _prepare(out, request, spec, resume):
    if resume:
        if not request.is_file() or request.is_symlink() or read_json(request) != spec:
            raise ValueError("resume requires the original world, worker, settings and frame list")
        if (out / "report.json").exists():
            raise ValueError("take is already complete; run world check-take")
        if (out / "blender.log").is_symlink():
            raise ValueError("linked render log")
        frames, _ = Checkpoints(request, spec).prefix()
        # Preserve unsealed outputs if interruption happened during a file write.
        unsealed = None
        for job in spec["jobs"][len(frames) :]:
            for ext in (".png", ".exr", ".npy") if spec["hybrid"] else (".png",):
                path = out / (job["name"] + ext)
                if path.is_symlink():
                    raise ValueError(f"linked frame output: {path}")
                if path.exists():
                    if not path.is_file():
                        raise ValueError("expected a regular frame output")
                    if unsealed is None:
                        unsealed = Path(mkdtemp(dir=out, prefix="unfinished-"))
                    path.rename(unsealed / path.name)
        return
    if any(out.iterdir()):
        raise ValueError("choose a fresh take directory")
    publish(request, spec)


def render(
    root: Path,
    out: Path,
    jobs: list[dict],
    *,
    backend: str,
    width: int,
    height: int,
    samples: int,
    shutter: float,
    subsamples: int,
    fps: int,
    hybrid: bool = False,
    override: dict | None = None,
    resume: bool = False,
    denoise: str = "auto",
    plates: bool = False,
) -> dict:
    start = time.perf_counter()
    if out.is_symlink():
        raise ValueError("linked take directory")
    root, out = root.resolve(strict=True), out.resolve()
    if denoise not in ("auto", "cpu", "off"):
        raise ValueError("unknown denoising mode")
    if backend not in {"cycles-cpu", "cycles-metal"}:
        raise ValueError("expected cycles-cpu or cycles-metal")
    if not (
        16 <= width <= 8192
        and 16 <= height <= 8192
        and 1 <= fps <= 240
        and 1 <= samples <= 4096
        and 0 <= shutter <= 1
        and 1 <= subsamples <= 64
    ):
        raise ValueError("invalid render size, fps, sample count or shutter")
    manifest = root / "manifest.json"
    pin = sha256(manifest)
    world = load(root)
    if override:
        world["cameras"]["__view"] = override
    if hybrid and not any(p["hidden"] for p in world["prototypes"].values()):
        raise ValueError("hybrid capture requires a hidden physics.body")
    # Both modes use the same plate format, checkpoint receipts and verifier.
    hybrid = hybrid or plates
    if hybrid and (
        subsamples != 1
        or any(j["time"] != i / fps or j["name"] != f"frame-{i:06d}" for i, j in enumerate(jobs))
    ):
        raise ValueError("hybrid depth requires one sample per frame on the edit clock")
    names = set()
    for job in jobs:
        name = job["name"]
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]+", name)
            or name.casefold() in names
            or job["camera"] not in world["cameras"]
            or not 0 <= job["time"] <= world["duration"]
        ):
            raise ValueError("invalid camera, time or output name")
        names.add(name.casefold())
    if not names:
        raise ValueError("no captures requested")

    request, log = out / "request.json", out / "blender.log"
    scene = out / "world.blend"
    results = out / "captures.json"
    device = backend.removeprefix("cycles-")
    spec = dict(
        root=str(root),
        manifest_sha256=pin,
        jobs=jobs,
        hybrid=hybrid,
        override=override,
        device=device,
        width=width,
        height=height,
        samples=samples,
        shutter=shutter,
        subsamples=subsamples,
        fps=fps,
        worker=_sources(hybrid),
        denoise=denoise,
    )
    script = Path(__file__).with_name("blender_procedural.py")
    command = [
        resolve_blender(),
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--threads",
        "4",
        "--debug-cycles",
        "--python-exit-code",
        "1",
        *blender_worker(script, str(request), render=True, device=device),
    ]
    # A blocked launch must leave the take available for the approved retry.
    out.mkdir(parents=True, exist_ok=True)
    _prepare(out, request, spec, resume)
    # Darwin reports the child process's physical footprint separately from RSS.
    if sys.platform == "darwin" and device == "metal":
        command = ["/usr/bin/time", "-l", *command]
    with log.open("a" if resume else "x") as stream:
        proc = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
    if proc.returncode:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 4000))
            raise ValueError(stream.read().decode(errors="replace"))
    if device == "metal":
        verify_metal_traces(log, len(jobs) * subsamples)
    if read_json(request) != spec or spec["worker"] != _sources(hybrid):
        raise ValueError("request or worker changed during render")
    check_approval(root, world)
    report = read_json(results)
    if hybrid:
        from astrally.direct.hybrid import Layout

        layout = Layout.model_validate(read_json(out / "layout.json"))
        if layout.scene_sha256 != sha256(scene) or len(layout.frames) != len(jobs):
            raise ValueError("hybrid layout mismatch")
        report["layout"] = str(out / "layout.json")
    if sys.platform == "darwin" and device == "metal":
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 4096))
            peak = re.search(rb"(\d+)\s+peak memory footprint", stream.read())
            if peak:
                report["blender_peak_footprint_bytes"] = int(peak[1])
    if sha256(manifest) != pin or report["revision"] != world["revision"]:
        raise ValueError("world changed during render")
    for job, row in zip(jobs, report["frames"], strict=True):
        path = out / f"{job['name']}.png"
        with Image.open(path) as image:
            if image.size != (width, height) or row["name"] != job["name"]:
                raise ValueError(f"capture mismatch: {path}")
            image.verify()
        with Image.open(path) as image:
            lo, hi = image.convert("L").getextrema()
            row["luma_range"] = [lo, hi]
        row["sha256"] = sha256(path)
    report["flat_frames"] = [
        r["name"] for r in report["frames"] if r["luma_range"][1] - r["luma_range"][0] < 5
    ]
    if override:
        report["observation_camera"] = override
    return dict(
        **report,
        backend=backend,
        scene=str(scene),
        scene_sha256=sha256(scene),
        elapsed_s=time.perf_counter() - start,
        release=False,
    )
