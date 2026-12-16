"""Register character-only takes against the per-frame Cycles camera and depth."""

from __future__ import annotations

import argparse
import math
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Annotated, Literal, NamedTuple

import numpy as np
from PIL import Image, ImageChops
from pydantic import Field, FiniteFloat

from astrally.movie.project import Record, Sha, Text, fingerprint, read_json, sha256

from . import landing
from .backends import Data, save
from .lighting import InkLight
from .rife import _png
from .smooth import read_edit

Positive = Annotated[FiniteFloat, Field(gt=0)]


class Layer(Record):
    take: Text
    anchor: list[FiniteFloat] = Field(min_length=2, max_length=2)
    pixels_per_unit: Positive
    matte: Text | None = None
    light: Text | None = None
    shadow: Text | None = None
    normals: Text | None = None
    max_scale: Positive | None = None
    high_res: Text | None = None


class Recipe(Record):
    layout: Text
    inputs: Text | None = None
    water: landing.Water | None = None
    world: Text | None = None
    characters: dict[Text, Layer]


class Projection(Record):
    x: FiniteFloat
    y: FiniteFloat
    z: Positive
    pixels_per_unit: Positive


class Calibration(Record):
    depth_source: Literal["combined", "surface"] = "combined"
    perspective: bool
    projection: list[Annotated[list[FiniteFloat], Field(min_length=4, max_length=4)]] = Field(
        min_length=3, max_length=3
    )
    clip_start: Positive
    clip_end: Positive


class Plate(Record):
    calibration: Calibration | None = None
    lighting: InkLight | None = None
    frame: int
    beauty: Sha
    depth: Sha
    exr: Sha
    camera: Text
    proxies: dict[Text, Projection]


class Layout(Record):
    fps: int = Field(ge=24, le=120)
    start: int = Field(ge=0)
    end: int = Field(le=1000000, alias="endExclusive")
    size: list[Annotated[int, Field(gt=0)]] = Field(min_length=2, max_length=2)
    objects: dict[Text, Text]
    scene: Text
    scene_sha256: Sha
    blender: Text
    cycles_device: Literal["metal", "cpu"] | None = None
    frames: list[Plate] = Field(min_length=1)


def _check(path: Path, expected: str) -> None:
    if path.is_symlink() or sha256(path) != expected:
        raise ValueError(f"Changed or linked input: {path}")


def _draw(
    plate: Image.Image,
    depth: np.ndarray,
    path: Path,
    layer: Layer,
    projection: Projection,
    passes: dict[str, Path],
    lighting: InkLight | None = None,
) -> None:
    def shade(color: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
        if "normals" in passes:
            if lighting is None:
                raise ValueError("A normal pass requires plate lighting")
            color = lighting.shade(color, _png(passes["normals"], plate.size).crop(box))
        elif lighting and "fields" in passes:
            with np.load(passes["fields"], allow_pickle=False) as data:
                n = data["normal"].astype(np.float32)
            if n.shape != (*depth.shape, 3) or not np.isfinite(n).all():
                raise ValueError("Invalid character normals")
            # Evaluated geometry uses +Z away from the eye. Orient both sides.
            n[n[:, :, 2] > 0] *= -1
            n[:, :, 2] *= -1
            valid = np.linalg.norm(n, axis=2) > 1e-6
            normals = Image.fromarray(np.rint((n.clip(-1, 1) + 1) * 127.5).astype(np.uint8))
            color = Image.composite(lighting.shade(color, normals), color, Image.fromarray(valid))
        for kind in ("light", "shadow"):
            if kind in passes:
                factor = _png(passes[kind], plate.size).crop(box).convert("RGB")
                color = ImageChops.multiply(color, factor)
        return color

    cel = _png(path)
    if cel.mode != "RGBA" or cel.getchannel("A").getextrema()[0] == 255:
        raise ValueError(f"Expected a transparent character cel: {path}")
    if "screen" in passes:
        if cel.size != plate.size:
            raise ValueError(f"Projected cel size mismatch: {path}")
        color = shade(cel.convert("RGB"), (0, 0, *plate.size))
        if "matte" in passes:
            visible = _png(passes["matte"], plate.size).convert("L")
        else:
            z: float | np.ndarray = projection.z
            if "temporal" in passes:
                with np.load(passes["temporal"], allow_pickle=False) as data:
                    depths = data["depth_m"]
                    if (
                        depths.shape != depth.shape
                        or not np.isfinite(depths).all()
                        or (depths < 0).any()
                    ):
                        raise ValueError("Invalid character depth")
                    z = np.where(depths > 0, depths, projection.z)
            visible = Image.fromarray((depth >= z).astype("uint8") * 255)
        plate.paste(color, (0, 0), ImageChops.multiply(cel.getchannel("A"), visible))
        return
    scale = projection.pixels_per_unit / layer.pixels_per_unit
    ratio = 1.0
    if layer.max_scale and scale > layer.max_scale:
        if "high_res" not in passes:
            raise ValueError("Zoom exceeds max_scale, provide registered high_res cels")
        high = _png(passes["high_res"])
        ratio = high.width / cel.width
        if (
            high.mode != "RGBA"
            or high.height * cel.width != cel.height * high.width
            or scale / ratio > layer.max_scale
            or high.getchannel("A").getextrema()[0] == 255
        ):
            raise ValueError("Invalid or insufficient high_res cel")
        scale /= ratio
        cel = high
    # Evaluate only the intersection with the output raster. Filter premultiplied ink.
    ax, ay = (v * ratio for v in layer.anchor)
    x, y = projection.x - ax * scale, projection.y - ay * scale
    left, top = max(0, int(x)), max(0, int(y))
    right = min(plate.width, int(x + cel.width * scale + 1))
    bottom = min(plate.height, int(y + cel.height * scale + 1))
    if left >= right or top >= bottom:
        return
    box = left, top, right, bottom
    if scale < 1:
        # Integrate premultiplied coverage before the affine resampling.
        # Rounded mip dimensions must not shift the original anchor.
        size = (math.ceil(cel.width * scale), math.ceil(cel.height * scale))
        sx, sy = cel.width * scale / size[0], cel.height * scale / size[1]
        exact = cel.width % size[0] == 0 and cel.height % size[1] == 0
        kernel = Image.Resampling.BOX if exact else Image.Resampling.BILINEAR
        cel = cel.convert("RGBa").resize(size, kernel)
    else:
        sx = sy = scale
    tile = cel.transform(
        (right - left, bottom - top),
        Image.Transform.AFFINE,
        (1 / sx, 0, (left - x) / sx, 0, 1 / sy, (top - y) / sy),
        Image.Resampling.BICUBIC,
    )
    if tile.mode == "RGBa":
        tile = tile.convert("RGBA")
    color = shade(tile.convert("RGB"), box)
    if "matte" in passes:
        visible = _png(passes["matte"], plate.size).crop(box).convert("L")
    else:
        visible = Image.fromarray(
            (depth[top:bottom, left:right] >= projection.z).astype("uint8") * 255
        )
    plate.paste(color, (left, top), ImageChops.multiply(tile.getchannel("A"), visible))


def _render(
    folder: Path,
    name: str,
    output: Path,
    size: tuple[int, int],
    layers: list[tuple[Path, Layer, Projection, dict[str, Path], InkLight | None]],
    water: tuple | None = None,
) -> None:
    plate = _png(folder / name, size)
    if plate.mode != "RGB":
        raise ValueError(f"Expected an opaque RGB plate: {name}")
    depth = np.load((folder / name).with_suffix(".npy"), allow_pickle=False, mmap_mode="r")
    if depth.shape != size[::-1] or depth.dtype != np.float32 or not np.isfinite(depth).all():
        raise ValueError(f"Invalid depth: {name}")
    if water:
        landing.draw(plate, depth, *water)
    for args in layers:
        _draw(plate, depth, *args)
    plate.save(output, compress_level=1)


def _reports(root: Path, recipe: Recipe, layout: Layout, edit: Data) -> dict[str, Data]:
    reports = {}
    if layout.objects.keys() != recipe.characters.keys():
        raise ValueError("Character and proxy IDs differ")
    for key, layer in recipe.characters.items():
        report = read_json(root / layer.take / "report.json")
        if (
            report.get("character") != key
            or not report.get("guide_sha256")
            or report["edit"] != edit
            or report["fps"] != layout.fps
            or report["start"] != layout.start
            or report["endExclusive"] != layout.end
            or len(report["frames"]) != len(layout.frames)
        ):
            raise ValueError(f"Character, edit or clock mismatch: {key}")
        reports[key] = report
    if any(set(cast) != recipe.characters.keys() for cast in edit.get("castByShot", {}).values()):
        raise ValueError("Split the edit where the cast changes")
    cuts = [report["cuts"] for report in reports.values()]
    if any(c != cuts[0] for c in cuts) or (edit and cuts and cuts[0] != edit["cuts"]):
        raise ValueError("Character cuts differ")
    return reports


def _world_pin(
    root: Path, recipe: Recipe, layout: Layout, edit: Data, reports: dict[str, Data]
) -> tuple[str | None, list[Data], Data, list[float]]:
    """Check the world handoff before rendering, including every held exposure."""
    if not recipe.world:
        if any(r.get("world_sha256") for r in reports.values()):
            raise ValueError("Projected characters require the bound world")
        return None, [], {}, []
    folder = root / recipe.world
    path = folder / "report.json"
    digest = sha256(path)
    world = read_json(path)
    # Sakuga and continuous evaluate on a covering 120 Hz world. Select exact
    # ticks only, keeping every original frame hash and exposure check intact.
    native = (
        world["fps"] == 120
        and world.get("clock")
        and layout.fps in (60, 120)
        and all(
            r.get("world_sha256") == digest
            and r.get("version", "").startswith(("astrally.sakuga/", "astrally.continuous/"))
            for r in reports.values()
        )
    )
    if (
        world.get("version") != "astrally.world/1"
        or world["edit"] != edit
        or world["size"] != layout.size
        or (
            not native
            and (world["fps"], world["start"], world["endExclusive"])
            != (layout.fps, layout.start, layout.end)
        )
        or world["characters"].keys() != recipe.characters.keys()
        or fingerprint(world["characters"]) != world["characters_sha256"]
        or fingerprint(world["frames"]) != world["frames_sha256"]
    ):
        raise ValueError("World clock, cast, edit or frame data mismatch")
    frames = world["frames"]
    if native:
        stride = 120 // layout.fps
        start = layout.start * stride - world["start"]
        stop = layout.end * stride - world["start"]
        if start < 0 or stop > len(frames):
            raise ValueError("World does not cover the layout")
        frames = frames[start:stop:stride]
    for key, actor in world["characters"].items():
        if reports[key].get("world_sha256", digest) != digest:
            raise ValueError(f"Changed world binding for {key}")
        if surface := actor.get("surface"):
            for kind in ("state", "screen"):
                _check(folder / f"{key}-{kind}.npy", surface[f"{kind}_sha256"])
        if reports[key]["cuts"]:
            raise ValueError("Expected a single shot for world registration")
        if "timing_sha256" in actor:
            _check(folder / f"{key}-timing.json", actor["timing_sha256"])
            if reports[key].get("timing_sha256") != actor["timing_sha256"]:
                raise ValueError(f"World timing sheet mismatch for {key}")
    for i, (frame, plate) in enumerate(zip(frames, layout.frames, strict=True)):
        number = i + layout.start
        if native:
            number *= stride
            if frame["tick_120"] != number or any(
                r["frames"][i]["tick_120"] != number for r in reports.values()
            ):
                raise ValueError("World and drawing ticks differ")
        if frame["frame"] != number or frame["camera"]["name"] != plate.camera:
            raise ValueError(f"World camera or frame mismatch at {number}")
        if recipe.water and plate.calibration:
            # World (X,Y,Z) maps to Blender (X,-Z,Y).
            projection = np.asarray(plate.calibration.projection)[:, [0, 2, 1, 3]]
            projection[:, 2] *= -1
            if not plate.calibration.perspective or not np.allclose(
                projection, frame["projection"], rtol=1e-5, atol=1e-3
            ):
                raise ValueError(f"Water camera calibration mismatch at {number}")
        for key, report in reports.items():
            ref = frame["characters"][key]
            proxy = plate.proxies[key]
            # Subpixel registration and metre depth, allowing Blender float rounding.
            for field, tolerance in (
                ("x", 0.25),
                ("y", 0.25),
                ("z", 1e-4),
                ("pixels_per_unit", 0.01),
            ):
                if abs(getattr(proxy, field) - ref["proxy"][field]) > tolerance:
                    raise ValueError(f"Check camera/proxy {key}.{field} at {number}")
            row = report["frames"][i]
            expected = ref["exposure"]
            if native and expected != number:
                raise ValueError("Native world requires per-tick exposures")
            if expected == number:
                if row["kind"] == "hold":
                    raise ValueError(f"Unexpected held drawing for {key} at {number}")
            elif (
                row["kind"] != "hold"
                or row.get("exposure") != expected
                or row["sha256"] != report["frames"][expected - layout.start]["sha256"]
            ):
                raise ValueError(f"World exposure mismatch for {key} at {number}")
    _check(path, digest)
    events = world.get("landings", {})
    if ("landings" in world or "landings_sha256" in world) and (
        fingerprint(events) != world.get("landings_sha256")
    ):
        raise ValueError("Changed world landings")
    if recipe.water and fingerprint(world["recipe"]) != world["recipe_fingerprint"]:
        raise ValueError("Changed world recipe")
    return digest, frames, events, world["recipe"]["gravity"] if recipe.water else []


def _reuse(previous: Path | None, old: Data, target: Path, signature: str) -> bool:
    if previous is None or old.get("signature") != signature:
        return False
    source = previous / "frames" / target.name
    if source.is_symlink() or not source.is_file():
        return False
    shutil.copyfile(source, target)
    return bool(sha256(target) == old["sha256"])


class FrameJob(NamedTuple):
    name: str
    draws: list
    sources: Data
    signature: str
    water: tuple | None
    states: Data
    inputs: dict[Path, str]


def command(args: argparse.Namespace) -> Data:
    begin = perf_counter()
    root = args.recipe.parent
    recipe = Recipe.model_validate(read_json(args.recipe))
    folder = root / recipe.layout
    layout = Layout.model_validate(read_json(folder / "layout.json"))
    if len(layout.frames) != layout.end - layout.start:
        raise ValueError("Layout range mismatch")
    locking = getattr(args, "lock_inputs", False)
    lock = root / recipe.inputs if recipe.inputs else None
    if locking:
        if not lock or args.out or args.reuse:
            raise ValueError("Set inputs in hybrid.json and omit out and --reuse when locking")
        if lock.exists() or lock.is_symlink():
            raise FileExistsError("Use a new hybrid inputs file")
    elif not args.out:
        raise ValueError("Expected a new take directory")
    elif args.out.exists() or args.out.is_symlink():
        raise FileExistsError("Use a new take directory")
    clock = args.edit, args.project, layout.start, layout.end
    edit_fps = layout.fps
    if args.edit and recipe.world:
        native = read_json(root / recipe.world / "report.json").get("clock")
        if native:
            clock = args.edit, args.project, native["source_start"], native["source_end"]
            edit_fps = native["source_fps"]
    edit = read_edit(*clock, include_cast=True) if args.edit else {}
    if edit and edit["fps"] != edit_fps:
        raise ValueError("Layout and edit fps differ")
    reports = _reports(root, recipe, layout, edit)
    world_pin, world_rows, events, gravity = _world_pin(root, recipe, layout, edit, reports)
    size = layout.size[0], layout.size[1]
    sound = None
    wet = {}
    if recipe.water:
        if not lock or not events:
            raise ValueError("Water requires locked inputs and world landings")
        wet = landing.select(recipe.water, events)
        sound = root / recipe.water.sound
    snapshot: Data = dict(
        version="astrally.hybrid-inputs/1",
        recipe=fingerprint(recipe.model_dump()),
        layout=fingerprint(layout.model_dump(by_alias=True)),
        world=world_pin,
        characters={k: fingerprint(r) for k, r in reports.items()},
        sound=sha256(sound) if sound else None,
    )
    if lock and not locking:
        lock_digest = sha256(lock)
        expected = read_json(lock)
        if any(expected.get(k) != v for k, v in snapshot.items()):
            raise ValueError("Stale hybrid inputs: recipe, layout, world, characters or sound")

    if sound:
        _check(sound, snapshot["sound"])
        landing.validate_sound(sound, len(layout.frames), layout.fps)

    def prepare(index: int) -> FrameJob:
        inputs: dict[Path, str] = {}

        def pin(path: Path, digest: str) -> None:
            if inputs.setdefault(path, digest) != digest:
                raise ValueError(f"Conflicting hybrid input hashes: {path}")

        plate = layout.frames[index]
        number = index + layout.start
        if plate.frame != number or plate.proxies.keys() != recipe.characters.keys():
            raise ValueError(f"Missing or misregistered proxy at {number}")
        name = f"frame-{number:06d}.png"
        inputs[folder / name] = plate.beauty
        inputs[(folder / name).with_suffix(".npy")] = plate.depth
        draws = []
        sources = {}
        order = sorted(plate.proxies, key=lambda k: (-plate.proxies[k].z, k))
        for key in order:
            layer = recipe.characters[key]
            row = reports[key]["frames"][index]
            if row["frame"] != number:
                raise ValueError(f"Misregistered cel at {number}")
            path = root / layer.take / "frames" / name
            pin(path, row["sha256"])
            passes = {
                k: root / v / name
                for k, v in (
                    ("matte", layer.matte),
                    ("light", layer.light),
                    ("shadow", layer.shadow),
                    ("normals", layer.normals),
                )
                if v
            }
            if layer.high_res and not layer.max_scale:
                raise ValueError("high_res requires max_scale")
            if layer.max_scale and reports[key].get("world_sha256"):
                raise ValueError("Screen-space takes require native plate resolution")
            if (
                layer.high_res
                and layer.max_scale
                and plate.proxies[key].pixels_per_unit / layer.pixels_per_unit > layer.max_scale
            ):
                passes["high_res"] = root / layer.high_res / name
            hashes = {}
            for kind, pass_path in passes.items():
                hashes[kind] = sha256(pass_path)
                pin(pass_path, hashes[kind])
                if locking:
                    _png(pass_path, None if kind == "high_res" else size)
            sources[key] = {
                "cel": row["sha256"],
                "kind": row["kind"],
                "passes": hashes,
                "max_scale": layer.max_scale,
                "anchor": layer.anchor,
                "pixels_per_unit": layer.pixels_per_unit,
            }
            proxy = plate.proxies[key]
            if world_rows:
                ref = world_rows[index]["characters"][key]
                dx, dy = ref["registration_px"]
                sources[key]["registration_px"] = [dx, dy]
                proxy = proxy.model_copy(update={"x": proxy.x + dx, "y": proxy.y + dy})
            if reports[key].get("world_sha256"):
                sources[key]["screen_space"] = True
                passes["screen"] = path
                if "passes_sha256" in row and plate.lighting and not layer.normals:
                    buffer = root / layer.take / "passes" / Path(name).with_suffix(".npz")
                    sources[key]["fields"] = inputs[buffer] = row["passes_sha256"]
                    passes["fields"] = buffer
                if "temporal" in row:
                    buffer = root / layer.take / "temporal" / Path(name).with_suffix(".npz")
                    sources[key]["temporal"] = inputs[buffer] = row["temporal"]["sha256"]
                    passes["temporal"] = buffer
            draws.append((path, layer, proxy, passes, plate.lighting))
        # Calibration is for view reconstruction. Preserve legacy composite cache keys.
        registration = plate.model_dump(exclude={"calibration"})
        params = ["hybrid/2", layout.size, registration, sources]
        water = None
        states = {}
        if recipe.water:
            path = root / recipe.water.mask / name
            pin(path, sha256(path))
            if locking:
                _png(path, size)
            row = world_rows[index]
            states = landing.active(wet, number, layout.fps, recipe.water)
            water = path, row, wet, states, gravity
            params.append(
                [
                    "water/1",
                    inputs[path],
                    row["projection"],
                    gravity,
                    states,
                    {k: wet[k] for k in states},
                ]
            )
        for path, expected in inputs.items():
            _check(path, expected)
        return FrameJob(name, draws, sources, fingerprint(params), water, states, inputs)

    def verify_sources() -> None:
        if (
            Recipe.model_validate(read_json(args.recipe)) != recipe
            or Layout.model_validate(read_json(folder / "layout.json")) != layout
            or _reports(root, recipe, layout, edit) != reports
            or _world_pin(root, recipe, layout, edit, reports)[0] != world_pin
            or (args.edit and read_edit(*clock, include_cast=True) != edit)
        ):
            raise ValueError("Inputs changed during compositing")
        if sound:
            _check(sound, snapshot["sound"])
        if lock and not locking:
            _check(lock, lock_digest)

    # Complete the entire cut before touching the cache or drawing a single frame.
    workers = min(len(layout.frames), 4, max(1, 34_000_000 // (size[0] * size[1])))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = list(pool.map(prepare, range(len(layout.frames))))
    snapshot["frames"] = [
        dict(frame=plate.frame, files={os.path.relpath(p, root): h for p, h in job.inputs.items()})
        for plate, job in zip(layout.frames, jobs, strict=True)
    ]
    verify_sources()
    if locking and lock:
        save(lock, snapshot)
        return dict(inputs=str(lock), sha256=sha256(lock), frames=len(jobs), review="pending")
    if lock and expected != snapshot:
        for row, pinned in zip(snapshot["frames"], expected["frames"], strict=True):
            if row != pinned:
                changed = [p for p, h in row["files"].items() if pinned["files"].get(p) != h]
                raise ValueError(
                    f"Stale or misregistered hybrid inputs at frame {row['frame']}: {changed}"
                )
        raise ValueError("Unexpected hybrid input manifest")

    previous = {}
    if args.reuse:
        previous = {row["frame"]: row for row in read_json(args.reuse / "report.json")["frames"]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp).resolve()
        frames = work / "frames"
        frames.mkdir()

        audio = None
        if sound:
            audio = landing.stem(
                sound, work / "steps.wav", wet, layout.start, layout.end, layout.fps
            )

        def composite(index: int) -> Data:
            job = jobs[index]
            number = index + layout.start
            target = frames / job.name
            reused = _reuse(args.reuse, previous.get(number, {}), target, job.signature)
            if not reused:
                _render(folder, job.name, target, size, job.draws, job.water)
            return dict(
                frame=number,
                signature=job.signature,
                sources=job.sources,
                sha256=sha256(target),
                reused=reused,
                **({"water": job.states} if job.water else {}),
            )

        def verify_inputs(job: FrameJob) -> None:
            for path, digest in job.inputs.items():
                _check(path, digest)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(composite, range(len(jobs))))
            list(pool.map(verify_inputs, jobs))
        verify_sources()
        cuts = next(iter(reports.values()))["cuts"] if reports else edit.get("cuts", [])
        summary = dict(
            fps=layout.fps,
            start=layout.start,
            endExclusive=layout.end,
            cuts=cuts,
            input_status="locked" if lock else "legacy-unlocked",
            inputs_sha256=lock_digest if lock else None,
            reused=sum(row["reused"] for row in rows),
            review="pending",
            seconds=perf_counter() - begin,
        )
        save(
            work / "report.json",
            dict(
                **summary,
                frames=rows,
                recipe=recipe.model_dump(),
                world_sha256=world_pin,
                landings=events,
                steps=audio,
                layout_sha256=sha256(folder / "layout.json"),
                scene_sha256=layout.scene_sha256,
                characters={k: fingerprint(report) for k, report in reports.items()},
                edit=edit,
            ),
        )
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("Use a new take directory")
        os.rename(work, args.out)
    return dict(
        **summary,
        frames=len(rows),
        directory=str(args.out / "frames"),
        report=str(args.out / "report.json"),
    )
