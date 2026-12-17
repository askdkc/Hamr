"""Explicitly trusted local C++ projects, independent of data-only world files."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from astrally.movie.project import sha256

from .backends import BASE, Data, save

SOURCES = {
    "scene.cpp": "sandbox.cpp",
    "scene.metal": "sandbox.metal",
    "passes.mm": "sandbox.mm",
    "host.mm": "host.mm",
}


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    width: int = Field(default=960, ge=16, le=4096)
    height: int = Field(default=540, ge=16, le=4096)
    fps: int = Field(default=24, ge=1, le=120)
    start: int = Field(default=0, ge=0, le=999999)
    count: int = Field(default=1, ge=1, le=600)
    sigma: float = Field(default=6.0, ge=0.5, le=64)

    @model_validator(mode="after")
    def bounds(self) -> Job:
        if self.start + self.count > 1000000 or self.width * self.height > 4096 * 2160:
            raise ValueError("frame range or pixel limit exceeded")
        return self


def init(
    project: Path,
    template: str = "default",
    mesh: Path | None = None,
    rig: Path | None = None,
    *,
    job_override: Job | None = None,
) -> Data:
    if mesh is not None or rig is not None:
        if template != "ozz" or mesh is None or rig is None:
            raise ValueError("use --mesh and --rig together with --template ozz")
        from .ozz import validate_pair

        validate_pair(mesh, rig)
    sources = SOURCES.copy()
    job = Job()
    if template == "vfx":
        sources.update({"scene.cpp": "vfx.cpp", "scene.metal": "vfx.metal"})
        job = Job(width=640, height=360, fps=60, count=60, sigma=4)
    elif template == "ocean":
        sources.update({"scene.cpp": "ocean.cpp", "scene.metal": "ocean.metal"})
        job = Job(count=48, sigma=5)
    elif template in ("night-shift", "cpp-3d-styles"):
        sources.update({"scene.cpp": "styles.cpp", "scene.metal": "styles.metal"})
        job = Job(width=640, height=360, count=144, sigma=7)
    elif template == "ozz":
        sources.update(
            {
                "scene.cpp": "ozz.cpp",
                "scene.metal": "relight.metal",
                "raster.mm": "raster.mm",
                "skin.mm": "skin.mm",
            }
        )
        job = Job(count=48, sigma=4)
    elif template != "default":
        raise ValueError(f"unknown template: {template}")
    project.mkdir(parents=True, exist_ok=False)
    for name, source in sources.items():
        shutil.copyfile(BASE / source, project / name)
    save(project / "job.json", (job_override or job).model_dump())
    edit = ["scene.cpp", "scene.metal", "passes.mm", "job.json"]
    if template == "ozz":
        from . import ozz

        if mesh and rig:
            shutil.copyfile(mesh, project / "mesh.json")
            shutil.copyfile(rig, project / "rig.json")
        else:
            ozz.example(project)
        with (project / "scene.metal").open("ab") as shader:
            shader.write((BASE / "skin.metal").read_bytes())
        edit.extend(["mesh.json", "rig.json", "skin.mm", "raster.mm"])
    if template in ("night-shift", "cpp-3d-styles"):
        from . import style_edit

        ranges = style_edit.create(project, template)
        return {"project": str(project), "edit": [*edit, "edit.json"], "shots": ranges}
    return {"project": str(project), "edit": edit}


def invoke(work: Path, args: list[str]) -> str:
    proc = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=300)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-4000:] or f"{args[0]} failed")
    return proc.stdout


def command(args: argparse.Namespace) -> Data:
    if args.action == "init":
        return init(args.project, args.template, args.mesh, args.rig)
    if not args.trust_source:
        raise ValueError("review the project before executing native code")
    shutter = getattr(args, "shutter", 0)
    if not 0 <= shutter <= 360:
        raise ValueError("Shutter must be in 0–360 degrees")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = out / "source"
    source.mkdir()
    hashes = {}
    files = list(SOURCES)
    has_edit = (args.project / "edit.json").exists()
    shot, frame = getattr(args, "shot", None), getattr(args, "frame", None)
    if has_edit:
        if args.plates:
            raise ValueError("style templates render their own backgrounds")
        files.append("edit.json")
    elif shot is not None or frame is not None:
        raise ValueError("--shot and --frame require edit.json")
    animated = (args.project / "skin.mm").exists() or (args.project / "rig.json").exists()
    if animated:
        if args.plates:
            raise ValueError("ozz skinning does not accept plates")
        files.extend(["raster.mm", "skin.mm", "mesh.json", "rig.json"])
    elif (args.project / "raster.mm").exists() or (args.project / "triangles.bin").exists():
        if args.plates:
            raise ValueError("mesh lighting previews do not take plates")
        files.extend(["raster.mm", "triangles.bin"])
        if (args.project / "albedo.bin").exists():
            files.append("albedo.bin")
    for name in (*files, "job.json"):
        path = args.project / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"missing or linked source: {path}")
        shutil.copyfile(path, source / name)
        hashes[name] = sha256(source / name)
    job = Job.model_validate_json((source / "job.json").read_bytes())
    edit = None
    if has_edit:
        from . import style_edit

        edit = style_edit.load(source)
        job = edit.select(job, shot, frame)
    inputs: dict[str, str] = {}
    frames: dict[str, str] = {}
    with TemporaryDirectory(prefix="astrally-metal-") as temp:
        work = Path(temp)
        for name in files:
            shutil.copyfile(source / name, work / name)
        if edit:
            edit.prepare(work, job, out)
        build = ["clang++", "-O2", "-std=c++20", "-fobjc-arc", "passes.mm", "scene.cpp"]
        for framework in ("Foundation", "Metal", "MetalPerformanceShaders"):
            build.extend(["-framework", framework])
        if animated:
            from . import ozz

            flags, libraries = ozz.prepare(work)
            build.extend(flags)
        invoke(work, [*build, "-o", "render"])
        indices = range(job.start, job.start + job.count)
        size = job.width, job.height
        if args.plates:
            for n in indices:
                path = args.plates / f"frame-{n:06}.png"
                with Image.open(path, formats=["PNG"]) as plate:
                    if plate.size != size:
                        raise ValueError(f"expected {size} plate: {path}")
                    (work / f"{n}.input").write_bytes(plate.convert("RGBA").tobytes())
                inputs[path.name] = sha256(path)
        params = [*size, job.fps, job.start, job.count, job.sigma, int(bool(args.plates))]
        gpu = json.loads(invoke(work, ["./render", *map(str, params)]))
        if animated:
            if gpu.get("skinning") != "ozz+metal" or not gpu.get("joints"):
                raise ValueError("missing ozz skinning evidence")
            gpu["ozz_libraries"] = libraries
        if (
            gpu["frames"] != job.count
            or gpu["command_status"] != "completed"
            or not gpu["device"]
            or not gpu["mps"]
        ):
            raise ValueError("incomplete Metal run")

        def encode_frame(n: int) -> tuple[str, str]:
            path = out / f"frame-{n:06}.png"
            raw = (work / f"{n}.rgba").read_bytes()
            if len(raw) != job.width * job.height * 4:
                raise ValueError(f"invalid frame {n}")
            Image.frombytes("RGBA", size, raw).save(path)
            return path.name, sha256(path)

        with ThreadPoolExecutor(max_workers=4) as pool:
            frames.update(pool.map(encode_frame, indices))
    audio = []
    if edit and edit.score and job.count > 1:
        frames["score.wav"] = sha256(out / "score.wav")
        audio = ["-i", "score.wav", "-c:a", "aac", "-b:a", "192k"]
    report = dict(source=hashes, inputs=inputs, outputs=frames, gpu=gpu)
    if job.count > 1:
        pattern = "frame-%06d.png"
        if shutter:
            from .shutter import expose

            cuts = tuple(s for s, _ in edit.ranges().values() if s in indices[1:]) if edit else ()
            originals = [out / f"frame-{i:06}.png" for i in indices]
            report["exposure"] = expose(
                originals,
                out / "exposed",
                size,
                shutter,
                start=job.start,
                cuts=cuts,
                backend=getattr(args, "shutter_backend", "auto"),
            )
            pattern = "exposed/frame-%06d.png"
        invoke(
            out,
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-framerate",
                str(job.fps),
                "-start_number",
                str(job.start),
                "-i",
                pattern,
                *(audio or ["-frames:v", str(job.count)]),
                "-c:v",
                "libx264rgb",
                "-crf",
                "0",
                "-movie_timescale",
                str(math.lcm(1000, job.fps)),
                "preview.mp4",
            ],
        )
        frames["preview.mp4"] = sha256(out / "preview.mp4")
    if edit:
        report["selection"] = dict(start=job.start, count=job.count, fps=job.fps, shot=shot)
        report["shots"] = edit.ranges()
    save(out / "report.json", report)
    return {"out": str(out), "gpu": gpu}
