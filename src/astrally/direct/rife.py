"""Generate a separate, timed PNG review take from sparse Japanimation artwork."""

from __future__ import annotations

import argparse
import bisect
import hashlib
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image
from pydantic import Field

from astrally.movie.project import Approved, Record, Text, read_json, sha256

from .backends import Data, save
from .smooth import read_edit


def _engine(args: argparse.Namespace) -> tuple[list[str], Data]:
    binary = args.rife_metal or shutil.which("rife-metal")
    if not binary:
        raise FileNotFoundError("Install rife-metal or specify --rife-metal PATH")
    exe = Path(binary).resolve(strict=True)
    if not exe.is_file() or not os.access(exe, os.X_OK):
        raise ValueError(f"Not an executable: {exe}")
    cmd = [str(exe), "--tier", args.tier]
    info = dict(binary=str(exe), sha256=sha256(exe), tier=args.tier)
    model = args.model
    if model is None:
        bundled = exe.parent.parent / "share/rife-metal/rife-v4.25.rmw"
        if bundled.is_file():
            model = bundled
    if model is not None:
        model = model.resolve(strict=True)
        cmd.extend(["--model", str(model)])
        info.update(model=str(model), model_sha256=sha256(model))
    return cmd, info


def _png(path: Path, size: tuple[int, int] | None = None) -> Image.Image:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked PNG: {path}")
    with path.open("rb") as stream:
        if stream.read(25)[24:] != b"\x08":
            raise ValueError(f"Expected an 8-bit PNG: {path}")
    with Image.open(path, formats=["PNG"]) as im:
        if im.mode not in ("RGB", "RGBA") or "transparency" in im.info or im.n_frames != 1:
            raise ValueError(f"Expected a single RGB or RGBA PNG: {path}")
        if size and im.size != size:
            raise ValueError(f"Expected {size}, got {im.size}: {path}")
        im.load()
        result: Image.Image = im
        return result


def _infer(cmd: list[str], a: Path, b: Path, times: list[float], output: Path) -> list[Path]:
    steps = ",".join(map(str, times))
    run = subprocess.run(
        [*cmd, "-0", str(a), "-1", str(b), "--timesteps", steps, "-o", str(output)],
        capture_output=True,
        text=True,
        timeout=1200,
    )
    if run.returncode:
        raise RuntimeError(
            f"rife-metal failed ({run.returncode}): {(run.stderr or run.stdout)[-1500:]}"
        )
    if len(times) == 1:
        return [output]
    # 0.1.8 rounds the suffix to four decimals and trims trailing zeros.
    named = sorted(
        (float(p.stem.split("_t")[-1]), p) for p in output.parent.glob(f"{output.stem}_t*.png")
    )
    if len(named) != len(times) or any(
        not math.isclose(t, actual, abs_tol=0.000051)
        for t, (actual, _) in zip(times, named, strict=True)
    ):
        raise ValueError(f"Unexpected rife-metal outputs for timesteps {steps}")
    return [path for _, path in named]


def _generate(
    cmd: list[str],
    a: Path,
    b: Path,
    count: int,
    size: tuple[int, int],
    transparent: bool,
    dest: Path,
    first: int,
) -> None:
    with TemporaryDirectory(dir=dest.parent) as temp:
        folder = Path(temp)
        if transparent:
            # The CLI only interpolates RGB. Do not leak hidden RGB into the cel edges.
            for name, path in (("a", a), ("b", b)):
                cel = _png(path, size).convert("RGBA")
                color = Image.new("RGB", size)
                color.paste(cel, mask=cel.getchannel("A"))
                color.save(folder / f"{name}.png")
                cel.getchannel("A").convert("RGB").save(folder / f"{name}-alpha.png")
            a, b = folder / "a.png", folder / "b.png"
        # Bound the number of full-sized results in flight. Avoid suffix collisions.
        batch = 16 if count <= 10000 else 1
        for offset in range(1, count, batch):
            times = [i / count for i in range(offset, min(offset + batch, count))]
            rgb = _infer(cmd, a, b, times, folder / "color.png")
            if transparent:
                masks = _infer(
                    cmd, folder / "a-alpha.png", folder / "b-alpha.png", times, folder / "mask.png"
                )
            for i, path in enumerate(rgb):
                im = _png(path, size)
                if im.mode == "RGBA" and im.getchannel("A").getextrema() != (255, 255):
                    raise ValueError("Unexpected transparent RIFE output")
                target = dest / f"frame-{first + offset + i:06d}.png"
                if transparent:
                    alpha = _png(masks[i], size).convert("L")
                    r, g, blue = im.convert("RGB").split()
                    Image.merge("RGBa", (r, g, blue, alpha)).convert("RGBA").save(target)
                    masks[i].unlink()
                    path.unlink()
                else:
                    path.rename(target)


def _mlx_engine(args: argparse.Namespace):
    from .rife_mlx import Interpolator

    model = args.model
    if model is None:
        exe = shutil.which("rife-metal")
        if not exe:
            raise FileNotFoundError("Provide --model PATH to rife-v4.25.rmw")
        model = Path(exe).resolve().parent.parent / "share/rife-metal/rife-v4.25.rmw"
    return Interpolator(model.resolve(strict=True))


def _generate_mlx(engine, a, b, count, size, transparent, dest, first):
    keys = [_png(path, size) for path in (a, b)]
    masks = None
    times = range(1, count)
    if transparent:
        keys = [im.convert("RGBA") for im in keys]
        masks = engine.frames(*(im.getchannel("A") for im in keys), (i / count for i in times))
        keys = [Image.merge("RGB", im.convert("RGBa").split()[:3]) for im in keys]
    for i, im in zip(times, engine.frames(*keys, (i / count for i in times)), strict=True):
        if masks is not None:
            alpha = next(masks).convert("L")
            im = Image.merge("RGBa", (*im.split(), alpha)).convert("RGBA")
        im.save(dest / f"frame-{first + i:06d}.png")


class Ideal(Approved):
    frame: int = Field(ge=0)
    protect: Text


class CharacterGuide(Record):
    character: Text
    ideals: list[Ideal] = Field(min_length=1)


def _character_guide(manifest: Path, character: str | None, cast: Data) -> CharacterGuide | None:
    if character is None and not cast and not manifest.exists() and not manifest.is_symlink():
        return None  # Standalone diagnostics and older unlabelled sequences.
    guide = CharacterGuide.model_validate(read_json(manifest))
    if character is not None and guide.character != character:
        raise ValueError(f"Expected character {character} in {manifest}")
    for shot, members in cast.items():
        if not isinstance(members, list) or guide.character not in members:
            raise ValueError(f"Character {guide.character} is not in shot {shot}")
    return guide


def _add_ideals(
    folder: Path, guide: CharacterGuide, sources: dict[int, Path], cuts: set[int], holds: set[int]
) -> dict[int, Ideal]:
    """Add approved cels as inference endpoints without retiming the original keys."""
    keys = sorted(sources)
    ideals = {}
    for ideal in guide.ideals:
        frame = ideal.frame
        if frame in ideals or not keys[0] <= frame <= keys[-1]:
            raise ValueError(f"Duplicate or out-of-range ideal at {frame}")
        source = folder / ideal.path
        if frame in sources:
            if source != sources[frame]:
                raise ValueError(f"Ideal conflicts with existing key at {frame}")
        else:
            pos = bisect.bisect_left(keys, frame)
            if keys[pos - 1] in holds or keys[pos] in cuts:
                raise ValueError(f"Ideal interrupts a hold or cut at {frame}")
            sources[frame] = source
        ideals[frame] = ideal
    return ideals


@dataclass(frozen=True)
class _Key:
    path: Path
    digest: str
    pixels: bytes
    transparent: bool


def _snapshot(
    sources: dict[int, Path], frames: Path, factor: int, ideals: dict[int, Ideal]
) -> tuple[dict[int, _Key], tuple[int, int]]:
    """Copy originals unchanged. Detect holds even if PNG compression or hidden RGB differs."""
    originals = {}
    size = None
    for number, source in sources.items():
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Missing or linked artwork: {source}")
        path = frames / f"frame-{number * factor:06d}.png"
        shutil.copyfile(source, path)
        im = _png(path, size)
        size = im.size
        bounds = im.getchannel("A").getextrema() if im.mode == "RGBA" else (255, 255)
        if ideals and (bounds[0] != 0 or (number in ideals and bounds[1] == 0)):
            raise ValueError(f"Expected a transparent character cel with visible ideal: {source}")
        digest = sha256(path)
        if number in ideals and digest != ideals[number].sha256:
            raise ValueError(f"Approved ideal changed at frame {number}")
        alpha = bounds != (255, 255)
        visible = im.convert("RGBa" if alpha else "RGB")
        pixels = hashlib.sha256(visible.tobytes()).digest()
        originals[number] = _Key(path, digest, pixels, alpha)
    assert size is not None
    return originals, size


def command(args: argparse.Namespace) -> Data:
    mlx = getattr(args, "backend", "metal") == "mlx"
    if mlx and (args.rife_metal or args.tier != "hq"):
        raise ValueError("MLX uses the full hq model and does not run --rife-metal")
    paths = sorted(args.frames.glob("frame-*.png"))
    if len(paths) < 2 or not all(re.fullmatch(r"frame-[0-9]{6}\.png", p.name) for p in paths):
        raise ValueError("Expected at least two frame-NNNNNN.png keys")
    if args.out.exists() or args.out.is_symlink():
        raise FileExistsError("Use a new take directory")
    keys = [int(p.stem[6:]) for p in paths]
    start, end = keys[0], keys[-1] + 1
    edit = read_edit(args.edit, args.project, start, end, include_cast=True) if args.edit else {}
    fps = edit.get("fps", args.fps)
    factor = args.factor
    if type(fps) is not int or not 24 <= fps <= 120 or factor < 1 or fps * factor > 120:
        raise ValueError("Use 24–120 fps and a positive factor yielding at most 120 fps")
    if end * factor > 1000000:
        raise ValueError("Output frame numbers exceed six digits")
    cuts = set(args.cut + edit.get("cuts", []))
    holds = set(args.hold)
    if cuts - set(keys[1:]) or holds - set(keys[:-1]):
        raise ValueError("Each cut needs a new shot key and each hold needs a following key")
    sources = dict(zip(keys, paths, strict=True))
    manifest = args.frames / "character.json"
    guide_hash = sha256(manifest) if manifest.is_file() else None
    guide = _character_guide(manifest, args.character, edit.get("castByShot", {}))
    ideals = _add_ideals(args.frames, guide, sources, cuts, holds) if guide else {}
    keys = sorted(sources)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp).resolve()
        frames = work / "frames"
        frames.mkdir()
        originals, size = _snapshot(sources, frames, factor, ideals)
        # Validate every inference pair before starting either backend.
        held = {keys[-1]}
        for left, right in pairwise(keys):
            if right in cuts or left in holds or originals[left].pixels == originals[right].pixels:
                held.add(left)
            elif (
                guide and (right - left) * factor > 1 and left not in ideals and right not in ideals
            ):
                raise ValueError(f"Missing approved ideal for interpolation {left}–{right}")
        records: list[Data] = []
        execution: Data = {}
        engine = None
        generated = 0
        for left, right in zip(keys, [*keys[1:], end], strict=True):
            first, count = left * factor, (right - left) * factor
            a = originals[left]
            records.append(dict(frame=first, kind="key", source=left, sha256=a.digest))
            if left in ideals:
                records[-1]["ideal"] = ideals[left].model_dump()
            if count == 1:
                continue
            hold = left in held
            if not hold:
                b = originals[right]
                if engine is None:
                    if mlx:
                        engine = _mlx_engine(args)
                        execution = engine.info.copy()
                    else:
                        engine, execution = _engine(args)
                    execution.update(pairs=0, seconds=0.0)
                begin = perf_counter()
                generate = _generate_mlx if mlx else _generate
                generate(
                    engine,
                    a.path,
                    b.path,
                    count,
                    size,
                    a.transparent or b.transparent,
                    frames,
                    first,
                )
                execution["pairs"] += 1
                execution["seconds"] += perf_counter() - begin
                generated += count - 1
            for i in range(1, count):
                path = frames / f"frame-{first + i:06d}.png"
                if hold:
                    shutil.copyfile(a.path, path)
                    row: Data = dict(kind="hold", source=left)
                else:
                    row = dict(
                        kind="rife",
                        left=left,
                        right=right,
                        timestep=i / count,
                        alpha=a.transparent or b.transparent,
                    )
                records.append(dict(frame=first + i, sha256=sha256(path), **row))
        if args.edit and read_edit(args.edit, args.project, start, end, include_cast=True) != edit:
            raise ValueError("Edit changed during interpolation")
        if sorted(args.frames.glob("frame-*.png")) != paths or any(
            sha256(path) != originals[k].digest or sha256(originals[k].path) != originals[k].digest
            for k, path in sources.items()
        ):
            raise ValueError("Artwork changed during interpolation")
        if guide_hash != (sha256(manifest) if manifest.is_file() else None):
            raise ValueError("Character guide changed during interpolation")
        summary: Data = dict(
            fps=fps * factor,
            start=start * factor,
            endExclusive=end * factor,
            cuts=[c * factor for c in sorted(cuts)],
            keys=len(keys),
            generated=generated,
            held=len(records) - len(keys) - generated,
            review="pending",
        )
        if guide:
            summary.update(
                character=guide.character,
                guide_sha256=guide_hash,
                ideals=len(ideals),
            )
        save(
            work / "report.json",
            dict(
                **summary,
                input_fps=fps,
                factor=factor,
                input=str(args.frames.resolve()),
                size=size,
                holds=sorted(holds),
                edit=edit,
                execution=execution,
                frames=records,
            ),
        )
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("Use a new take directory")
        os.rename(work, args.out)
    return dict(
        **summary,
        frames=len(records),
        directory=str(args.out / "frames"),
        report=str(args.out / "report.json"),
    )
