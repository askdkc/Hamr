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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TYPE_CHECKING

from PIL import Image
from pydantic import Field

from astrally.movie.project import Approved, Record, Text, fingerprint, read_json, sha256

from .backends import Data, save
from .smooth import read_edit

if TYPE_CHECKING:
    from .rife_mlx import Interpolator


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


def _run(
    cmd: list[str], jobs: list[tuple[Path, Path, Path]], times: list[float], batch: bool
) -> None:
    steps = ",".join(map(str, times))
    if batch:
        if any(c in str(p) for row in jobs for p in row for c in "\t\r\n"):
            raise ValueError("Batch paths must not contain tabs or line breaks")
        stdin = "".join("\t".join(map(str, row)) + "\n" for row in jobs)
        options = ["--batch"]
    else:
        ((a, b, output),) = jobs
        stdin = None
        options = ["-0", str(a), "-1", str(b), "-o", str(output)]
    run = subprocess.run(
        [*cmd, *options, "--timesteps", steps],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=1200,
    )
    if run.returncode:
        raise RuntimeError(
            f"rife-metal failed ({run.returncode}): {(run.stderr or run.stdout)[-1500:]}"
        )


def _outputs(output: Path, times: list[float]) -> list[Path]:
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
        raise ValueError(f"Unexpected rife-metal outputs for timesteps {times}")
    return [path for _, path in named]


@dataclass(frozen=True)
class _Pair:
    a: Path
    b: Path
    first: int
    transparent: bool


def _finish_prediction(
    path: Path, mask: Path | None, target: Path, size: tuple[int, int], compression: int
) -> None:
    im = _png(path, size)
    if im.mode == "RGBA" and im.getchannel("A").getextrema() != (255, 255):
        raise ValueError("Unexpected transparent RIFE output")
    if mask is None:
        path.rename(target)
        return
    alpha = _png(mask, size).convert("L")
    r, g, blue = im.convert("RGB").split()
    Image.merge("RGBa", (r, g, blue, alpha)).convert("RGBA").save(
        target, compress_level=compression
    )
    mask.unlink()
    path.unlink()


def _generate(
    cmd: list[str],
    pairs: list[_Pair],
    count: int,
    size: tuple[int, int],
    dest: Path,
    step: int,
    batch: bool,
) -> None:
    pixels = size[0] * size[1]
    workers = min(4, max(1, 16_000_000 // pixels)) if batch else 1
    compression = 1 if batch else 6
    with (
        TemporaryDirectory(dir=dest.parent) as temp,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        folder = Path(temp)
        jobs = []
        for pair in pairs:
            output = folder / f"{pair.first}-color.png"
            if not pair.transparent:
                jobs.append((pair.a, pair.b, output))
                continue
            # Prepare a shared endpoint once, without leaking hidden RGB into edges.
            a, b = (pair.a.stem, pair.b.stem) if batch else ("a", "b")
            for name, path in ((a, pair.a), (b, pair.b)):
                if not (folder / f"{name}.png").exists():
                    cel = _png(path, size).convert("RGBA")
                    color = Image.new("RGB", size)
                    color.paste(cel, mask=cel.getchannel("A"))
                    color.save(folder / f"{name}.png", compress_level=compression)
                    cel.getchannel("A").convert("RGB").save(
                        folder / f"{name}-alpha.png", compress_level=compression
                    )
            jobs.append((folder / f"{a}.png", folder / f"{b}.png", output))
            jobs.append(
                (
                    folder / f"{a}-alpha.png",
                    folder / f"{b}-alpha.png",
                    folder / f"{pair.first}-mask.png",
                )
            )
        # Limit simultaneous outputs, also avoiding rounded timestep collisions.
        limit = 16
        if batch:
            # Limit temporary results by total pixels as well as timestep count.
            limit = min(96, max(1, 96_000_000 // (pixels * len(jobs))))
        if count > 10000:
            limit = 1
        for offset in range(step, count, limit * step):
            times = [i / count for i in range(offset, min(offset + limit * step, count), step)]
            if batch:
                _run(cmd, jobs, times, True)
            else:
                for job in jobs:
                    _run(cmd, [job], times, False)
            pending = []
            for pair in pairs:
                rgb = _outputs(folder / f"{pair.first}-color.png", times)
                masks = (
                    _outputs(folder / f"{pair.first}-mask.png", times) if pair.transparent else None
                )
                for i, path in enumerate(rgb):
                    target = dest / f"frame-{pair.first + offset + i * step:06d}.png"
                    mask = masks[i] if masks else None
                    pending.append(
                        pool.submit(_finish_prediction, path, mask, target, size, compression)
                    )
            # All intermediate names must be free before the next timestep chunk.
            for future in pending:
                future.result()


def _mlx_engine(args: argparse.Namespace) -> Interpolator:
    from .rife_mlx import Interpolator

    model = args.model
    if model is None:
        exe = shutil.which("rife-metal")
        if not exe:
            raise FileNotFoundError("Provide --model PATH to rife-v4.25.rmw")
        model = Path(exe).resolve().parent.parent / "share/rife-metal/rife-v4.25.rmw"
    return Interpolator(model.resolve(strict=True))


def _generate_mlx(
    engine: Interpolator, pair: _Pair, count: int, size: tuple[int, int], dest: Path, step: int
) -> None:
    a, b, first, transparent = pair.a, pair.b, pair.first, pair.transparent
    keys = [_png(path, size) for path in (a, b)]
    masks = None
    times = range(step, count, step)
    if transparent:
        keys = [im.convert("RGBA") for im in keys]
        masks = engine.frames(
            keys[0].getchannel("A"), keys[1].getchannel("A"), (i / count for i in times)
        )
        keys = [Image.merge("RGB", im.convert("RGBa").split()[:3]) for im in keys]
    for i, im in zip(
        times, engine.frames(keys[0], keys[1], (i / count for i in times)), strict=True
    ):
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


def _reuse_pair(
    previous: Path | None,
    rows: dict[int, Data],
    signature: str,
    frames: Path,
    first: int,
    count: int,
    step: int,
) -> bool:
    if not previous:
        return False
    for number in range(first + step, first + count, step):
        row = rows.get(number, {})
        if row.get("kind") != "rife" or row.get("pair") != signature:
            return False
        target = frames / f"frame-{number:06d}.png"
        source = previous / "frames" / target.name
        if source.is_symlink() or not source.is_file():
            return False
        shutil.copyfile(source, target)
        if sha256(target) != row["sha256"]:
            return False
    return True


def command(args: argparse.Namespace) -> Data:
    mlx = getattr(args, "backend", "metal") == "mlx"
    if mlx and (args.rife_metal or args.tier != "hq" or args.batch):
        raise ValueError("MLX uses the full hq model and does not run --rife-metal or --batch")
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
    step = args.on
    prior = {}
    if args.reuse:
        prior = {row["frame"]: row for row in read_json(args.reuse / "report.json")["frames"]}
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
            if (
                right in cuts
                or left in holds
                or (right - left) * factor <= step
                or originals[left].pixels == originals[right].pixels
            ):
                held.add(left)
            elif guide and left not in ideals and right not in ideals:
                raise ValueError(f"Missing approved ideal for interpolation {left}–{right}")
        records: list[Data] = []
        execution: Data = {}
        signatures = {}
        misses: dict[int, list[_Pair]] = {}
        generated = reused = 0
        if len(held) < len(keys):
            if mlx:
                engine = _mlx_engine(args)
                execution = engine.info.copy()
            else:
                cmd, execution = _engine(args)
            engine_id = fingerprint(execution)
            if args.reuse and not execution.get("model_sha256"):
                raise ValueError("Pair reuse requires a pinned model. Specify --model")
            begin = perf_counter()
            for left, right in pairwise(keys):
                if left in held:
                    continue
                a, b = originals[left], originals[right]
                first, count = left * factor, (right - left) * factor
                signature = fingerprint(
                    ["rife/1", engine_id, a.digest, b.digest, first, count, step]
                )
                cached = _reuse_pair(args.reuse, prior, signature, frames, first, count, step)
                signatures[left] = (signature, cached)
                generated += (count - 1) // step
                if cached:
                    reused += (count - 1) // step
                else:
                    misses.setdefault(count, []).append(
                        _Pair(a.path, b.path, first, a.transparent or b.transparent)
                    )
            for count, pairs in misses.items():
                if mlx:
                    for pair in pairs:
                        _generate_mlx(engine, pair, count, size, frames, step)
                else:
                    limit = min(16, max(1, 16000000 // (size[0] * size[1]))) if args.batch else 1
                    for offset in range(0, len(pairs), limit):
                        _generate(
                            cmd,
                            pairs[offset : offset + limit],
                            count,
                            size,
                            frames,
                            step,
                            args.batch,
                        )
            execution.update(
                pairs=sum(map(len, misses.values())),
                seconds=perf_counter() - begin,
                batch=args.batch,
            )
        for left, right in zip(keys, [*keys[1:], end], strict=True):
            first, count = left * factor, (right - left) * factor
            a = originals[left]
            records.append(dict(frame=first, kind="key", source=left, sha256=a.digest))
            if left in ideals:
                records[-1]["ideal"] = ideals[left].model_dump()
            if count == 1:
                continue
            hold = left in held
            for i in range(1, count):
                path = frames / f"frame-{first + i:06d}.png"
                if hold or i % step:
                    sample = first if hold else first + i - i % step
                    shutil.copyfile(frames / f"frame-{sample:06d}.png", path)
                    row: Data = dict(kind="hold", source=left, exposure=sample)
                else:
                    row = dict(
                        kind="rife",
                        pair=signatures[left][0],
                        reused=signatures[left][1],
                        left=left,
                        right=right,
                        timestep=i / count,
                        alpha=a.transparent or originals[right].transparent,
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
            on=step,
            generated=generated,
            reused=reused,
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
