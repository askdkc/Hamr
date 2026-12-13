"""Explicitly trusted local C++ projects, independent of data-only world files."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from hamr.movie.project import sha256

from .backends import BASE, Data, save

SOURCES = {
    "scene.cpp": "sandbox.cpp",
    "scene.metal": "sandbox.metal",
    "passes.mm": "sandbox.mm",
    "host.mm": "host.mm",
}


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    width: int = Field(960, ge=16, le=4096)
    height: int = Field(540, ge=16, le=4096)
    fps: int = Field(24, ge=1, le=120)
    start: int = Field(0, ge=0, le=999999)
    count: int = Field(1, ge=1, le=600)
    sigma: float = Field(6.0, ge=0.5, le=64)

    @model_validator(mode="after")
    def bounds(self) -> Job:
        if self.start + self.count > 1000000 or self.width * self.height > 4096 * 2160:
            raise ValueError("frame range or pixel limit exceeded")
        return self


def init(project: Path, template: str = "default") -> Data:
    sources = SOURCES.copy()
    job = Job()
    if template == "ocean":
        sources.update({"scene.cpp": "ocean.cpp", "scene.metal": "ocean.metal"})
        job = Job(count=48, sigma=5)
    elif template != "default":
        raise ValueError(f"unknown template: {template}")
    project.mkdir(parents=True, exist_ok=False)
    for name, source in sources.items():
        shutil.copyfile(BASE / source, project / name)
    save(project / "job.json", job.model_dump())
    return {"project": str(project), "edit": ["scene.cpp", "scene.metal", "passes.mm", "job.json"]}


def invoke(work: Path, args: list[str]) -> str:
    proc = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=300)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-4000:] or f"{args[0]} failed")
    return proc.stdout


def command(args: argparse.Namespace) -> Data:
    if args.action == "init":
        return init(args.project, args.template)
    if not args.trust_source:
        raise ValueError("review the project before executing native code")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = out / "source"
    source.mkdir()
    hashes = {}
    files = list(SOURCES)
    if (args.project / "raster.mm").exists() or (args.project / "triangles.bin").exists():
        if args.plates:
            raise ValueError("mesh lighting previews do not take plates")
        files.extend(["raster.mm", "triangles.bin"])
    for name in (*files, "job.json"):
        path = args.project / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"missing or linked source: {path}")
        shutil.copyfile(path, source / name)
        hashes[name] = sha256(source / name)
    job = Job.model_validate_json((source / "job.json").read_bytes())
    inputs, frames = {}, {}
    with TemporaryDirectory(prefix="astrally-metal-") as temp:
        work = Path(temp)
        for name in files:
            shutil.copyfile(source / name, work / name)
        build = ["clang++", "-O2", "-std=c++20", "-fobjc-arc", "passes.mm", "scene.cpp"]
        for framework in ("Foundation", "Metal", "MetalPerformanceShaders"):
            build.extend(["-framework", framework])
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
        if (
            gpu["frames"] != job.count
            or gpu["command_status"] != "completed"
            or not gpu["device"]
            or not gpu["mps"]
        ):
            raise ValueError("incomplete Metal run")
        for n in indices:
            path = out / f"frame-{n:06}.png"
            raw = (work / f"{n}.rgba").read_bytes()
            if len(raw) != job.width * job.height * 4:
                raise ValueError(f"invalid frame {n}")
            Image.frombytes("RGBA", size, raw).save(path)
            frames[path.name] = sha256(path)
    if job.count > 1:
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
                "frame-%06d.png",
                "-frames:v",
                str(job.count),
                "-c:v",
                "libx264rgb",
                "-crf",
                "0",
                "preview.mp4",
            ],
        )
        frames["preview.mp4"] = sha256(out / "preview.mp4")
    save(out / "report.json", dict(source=hashes, inputs=inputs, outputs=frames, gpu=gpu))
    return {"out": str(out), "gpu": gpu}
