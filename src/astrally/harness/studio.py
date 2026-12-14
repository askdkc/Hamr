"""A lighting table for a real Astrally world, with portable, reversible takes.

A proof changes only illumination and finish. The regular world compiler still
owns image formation, the frame clock, the baked edit and all media validation.
"""

from __future__ import annotations

import json
import shutil
import wave
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import Annotated, Literal

import numpy as np
from PIL import Image
from pydantic import Field, model_validator

from astrally.movie.project import Name, Record, Sha, Text, fingerprint, read_json, sha256

from . import runner
from .contracts import RGB, Beat, Unit, World
from .motion import camera_sample

Gain = Annotated[float, Field(ge=0, le=8, allow_inf_nan=False)]
Label = Annotated[Text, Field(max_length=60)]


class Lamp(Record):
    color: RGB | None = None
    gain: Gain = 1.0


class Look(Record):
    name: Label
    intention: Annotated[Text, Field(max_length=240)]
    lights: dict[Name, Lamp] = Field(default_factory=dict)
    sky: RGB | None = None
    sky_gain: Gain = 1.0
    exposure: float | None = Field(default=None, ge=-8, le=8)
    bloom: Unit | None = None
    contrast: bool | None = None


class Directions(Record):
    version: Literal["astrally.directions/1"]
    title: Label
    subtitle: Annotated[Text, Field(max_length=180)]
    cover: Name
    looks: dict[Name, Look] = Field(min_length=2, max_length=5)
    divisor: Literal[1, 2, 3, 4] = 1
    samples: int = Field(default=8, ge=1, le=64)

    @model_validator(mode="after")
    def names(self):
        if len({v.name.casefold() for v in self.looks.values()}) != len(self.looks):
            raise ValueError("use distinct look names")
        return self


class Choice(Record):
    version: Literal["astrally.choice/1"]
    table_sha256: Sha
    look: Name
    notes: str = Field(default="", max_length=2000)


def solstice():
    return Directions.model_validate(
        {
            "version": "astrally.directions/1",
            "title": "Solstice",
            "subtitle": "A clockmaker builds a small universe to hold the last light of winter.",
            "cover": "orbits",
            "samples": 10,
            "looks": {
                "vesper": {
                    "name": "Vesper",
                    "intention": "Follow the brass from a single engraving to the full dial.",
                },
                "equinox": {
                    "name": "Equinox",
                    "intention": "Moonlight traces the moving rings against blue enamel.",
                    "sky": [0.032, 0.084, 0.19],
                    "lights": {
                        "key": {"color": [0.42, 0.72, 1.0], "gain": 0.83},
                        "rim": {"color": [0.35, 0.89, 1.0], "gain": 1.52},
                        "fill": {"color": [0.18, 0.51, 1.0], "gain": 0.85},
                    },
                    "bloom": 0.36,
                },
                "ember": {
                    "name": "Ember",
                    "intention": "Let copper light graze the dial and fade into shadow.",
                    "sky": [0.08, 0.021, 0.029],
                    "sky_gain": 0.52,
                    "lights": {
                        "key": {"color": [1.0, 0.34, 0.095], "gain": 1.08},
                        "rim": {"color": [1.0, 0.12, 0.05], "gain": 1.23},
                        "fill": {"color": [0.42, 0.14, 0.26], "gain": 0.52},
                    },
                    "bloom": 0.28,
                    "contrast": True,
                },
            },
        }
    )


def new(out: Path):
    from . import orrery

    path = orrery.create(out)
    runner.write(out / "directions.json", solstice().model_dump(exclude_none=True))
    return {"world": str(path), "directions": str(out / "directions.json")}


def direct(world: World, look: Look) -> World:
    data = world.model_dump()
    for key, change in look.lights.items():
        if key not in world.lights:
            raise ValueError(f"no light named {key}")
        lamp = data["lights"][key]
        lamp["power"] *= change.gain
        if change.color is not None:
            lamp["color"] = change.color
    if look.sky is not None:
        data["sky"] = look.sky
    data["sky_power"] *= look.sky_gain
    for key in ("exposure", "bloom", "contrast"):
        if (v := getattr(look, key)) is not None:
            data["finish"][key] = v
    return World.model_validate(data)


def _snapshot(source: Path, world: World, target: Path) -> World:
    """Snapshot declared assets for local checks. Board art stays private."""
    data = world.model_dump(exclude_none=True)
    data.pop("board", None)
    (target / "assets").mkdir()
    if world.original_video:
        original = world.original_video.resolve(source.parent)
        rel = f"assets/original{original.suffix.lower()}"
        shutil.copyfile(original, target / rel)
        data["original_video"]["file"] = rel
        if sha256(target / rel) != world.original_video.sha256:
            raise ValueError("original video changed while copying")
    for collection, key in (("models", "mesh"), ("materials", "albedo")):
        for name, record in getattr(world, collection).items():
            asset = getattr(record, key)
            if asset is None:
                continue
            src = asset.resolve(source.parent)
            ext = "json" if key == "mesh" else ("png" if src.suffix.lower() == ".png" else "jpg")
            if key == "mesh" and record.geometry == "scene":
                ext = src.suffix[1:].lower()
            rel = f"assets/{asset.sha256}.{ext}"
            dest = target / rel
            if not dest.exists():
                shutil.copyfile(src, dest)
            if sha256(dest) != asset.sha256:
                raise ValueError("asset changed while copying")
            data[collection][name][key]["file"] = rel
    return World.model_validate(data)


def _proof_world(world: World, d: Directions) -> World:
    data = world.model_dump()
    for dim in ("width", "height"):
        if data[dim] % (d.divisor * 2):
            raise ValueError("proof divisor must preserve aspect and even dimensions")
        data[dim] //= d.divisor
    data["samples"] = d.samples
    return World.model_validate(data)


def _moments(start: int, end: int, beat: Beat | None = None) -> list[int]:
    frames = {start, (start + end) // 2, end - 1}
    if beat:
        frames.add(beat.frame)
    return sorted(frames)


def _raster(path: Path, size: tuple[int, int]):
    with Image.open(path, formats=["PNG"]) as frame:
        if frame.size != size:
            raise ValueError("proof dimensions differ")
        frame.load()
        if max(frame.convert("L").getextrema()) < 4:
            raise ValueError("black proof frame")


def _proof_render(src: Path, world: World, folder: Path, runtime):
    renderer, assets, w, _ = runner.plan(src, True, None, resolve_runtime=lambda: runtime)
    jobs = []
    details = {}
    folder.mkdir()
    for shot in w["shots"]:
        frames = _moments(shot["start"], shot["end"], world.shots[shot["id"]].beat)
        target = folder / shot["id"]
        target.mkdir()
        jobs.append(({**shot, "frames": frames}, str(target)))
    with TemporaryDirectory(dir=folder) as tmp:
        tmp = Path(tmp)
        runner._worker(
            renderer, tmp, w, tmp / "preview.blend", True, jobs, assets, tmp / "worker.log"
        )
        if not read_json(tmp / "world-audit.json")["reopened"]:
            raise ValueError("proof world did not reopen")
    for job, output in jobs:
        path = Path(output)
        proof = read_json(path / "device.json")
        if (
            proof["engine"] != "CYCLES_METAL"
            or not proof["device"]
            or proof["shot"] != job["id"]
            or [m["frame"] for m in proof["samples"]] != job["frames"]
        ):
            raise ValueError("unexpected proof renderer or sample times")
        for n in job["frames"]:
            frame = path / f"{n - job['start']:06d}.png"
            _raster(frame, (world.width, world.height))
            if world.original_video:
                runner.compare(
                    world.original_video.resolve(src.parent),
                    frame,
                    src.parent.parent / "checks",
                    f"{folder.name}/{job['id']}/{n}",
                    Fraction(n, world.fps),
                )
        details[job["id"]] = dict(frames=job["frames"], device=proof["device"], key=job["key"])
    return details


def _repair_proof(spec, name, runtime):
    from . import repair

    deck = spec.parent
    journal = deck.parent / "checks" / name
    journal.mkdir(parents=True)

    def render(revision):
        view = World.model_validate(read_json(revision))
        target = Path(mkdtemp(dir=journal)) / name
        details = _proof_render(revision, view, target, runtime)
        target.rename(deck / name)
        return dict(details=details, source=revision.name)

    return repair.run(spec, journal, render)


def _inventory(folder: Path):
    items = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("links are not supported in a studio snapshot")
        if path.is_file() and path.name != ".DS_Store":
            items[path.relative_to(folder).as_posix()] = sha256(path)
    return items


def _identity():
    base = Path(__file__).parent
    return runner.code(
        *(
            base / name
            for name in (
                "studio.py",
                "contracts.py",
                "direction.py",
                "blender_world.py",
                "../scripts/cycles_device.py",
                "runner.py",
                "repair.py",
                "../repair_policy.py",
                "comparison.py",
                "motion.py",
                "score.py",
            )
        )
    )


def _summary(world, d):
    def zoom(shot):
        camera = world.cameras[shot.camera].model_dump()
        if camera["end_lens_mm"] is None:
            return None
        return [
            round(camera_sample(camera, shot.start, shot.end, f)["lens_mm"], 2)
            for f in range(shot.start, shot.end)
        ]

    return dict(
        title=d.title,
        subtitle=d.subtitle,
        cover=d.cover,
        fps=world.fps,
        size=[world.width, world.height],
        duration=world.timeline()[-1][1].end,
        shots=[
            dict(
                id=name,
                start=s.start,
                end=s.end,
                frames=_moments(s.start, s.end, s.beat),
                beat=s.beat.model_dump(exclude_none=True) if s.beat else None,
                intent=s.intent,
                lens=world.cameras[s.camera].lens_mm,
                zoom=zoom(s),
                stop=world.cameras[s.camera].f_stop,
            )
            for name, s in world.timeline()
        ],
        looks=[dict(id=k, name=v.name, intention=v.intention) for k, v in d.looks.items()],
    )


def _soundtrack(world: World, deck: Path):
    """Use the identical PCM as the final edit. Only the displayed envelope is sampled."""
    mix = deck / "soundtrack.wav"
    runner._sound(mix, {**world.model_dump(), "end": world.timeline()[-1][1].end})
    with wave.open(str(mix), "rb") as src:
        pcm = np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(float)
    peaks = np.array([np.max(np.abs(block)) for block in np.array_split(pcm, 192)])
    return np.rint(100 * peaks / max(1, peaks.max())).astype(int).tolist()


def _page(path: Path, summary: dict):
    html = Path(__file__).with_name("light_table.html").read_text(encoding="utf8")
    encoded = json.dumps(summary, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    with path.open("x", encoding="utf8") as output:
        output.write(html.replace("__ASTRALLY_DATA__", encoded))


def proof(source: Path, settings: Path, out: Path):
    world = World.model_validate(read_json(source))
    art = runner._art(source, world, True, None)
    d = Directions.model_validate(read_json(settings))
    if "assets" in d.looks:
        raise ValueError("reserved lighting label: assets")
    if d.cover not in world.shots:
        raise ValueError("cover must name a shot in this edit")
    sample = _proof_world(world, d)
    budget = sum(len(_moments(s.start, s.end, s.beat)) for s in world.shots.values())
    if sample.width * sample.height * budget * len(d.looks) > 160_000_000:
        raise ValueError("reduce proof size or number of directions")
    variants = {name: direct(world, look) for name, look in d.looks.items()}
    if len({fingerprint(v.model_dump()) for v in variants.values()}) != len(variants):
        raise ValueError("directions must describe distinct lighting or finish settings")
    identity = _identity()
    runtime = runner.runtime()
    out.mkdir(parents=True, exist_ok=False)
    deck = out / "deck"
    deck.mkdir()
    stored = _snapshot(source, world, deck)
    waveform = _soundtrack(stored, deck)
    runner.write(deck / "world.json", stored.model_dump(exclude_none=True))
    runner.write(deck / "directions.json", d.model_dump(exclude_none=True))
    results = {}
    revisions = {}
    for name, look in d.looks.items():
        chosen = direct(stored, look)
        view = _proof_world(chosen, d)
        spec = deck / f"proof-{name}.json"
        runner.write(spec, view.model_dump(exclude_none=True))
        if view.original_video:
            proof_result = _repair_proof(spec, name, runtime)
            results[name] = proof_result["details"]
            if proof_result["source"] != spec.name:
                revisions[name] = proof_result["source"]
        else:
            results[name] = _proof_render(spec, view, deck / name, runtime)
    if world != World.model_validate(read_json(source)) or d != Directions.model_validate(
        read_json(settings)
    ):
        raise ValueError("direction or source changed during rendering")
    if runner._art(source, world, True, None) != art:
        raise ValueError("art reference changed")
    if _identity() != identity:
        raise ValueError("renderer changed during proof")
    record = dict(
        version="astrally.table/1",
        source=identity,
        art=art,
        tools=runtime[1],
        files=_inventory(deck),
        results=results,
        **({"revisions": revisions} if revisions else {}),
    )
    digest = fingerprint(record)
    runner.write(out / "table.json", record)
    info = _summary(sample, d)
    # Automatic repair can change a lens in just one of the lighting proofs.
    for look in info["looks"]:
        if look["id"] in revisions:
            revised = World.model_validate(read_json(deck / revisions[look["id"]]))
            look["lenses"] = {
                shot["id"]: shot["zoom"] or shot["lens"]
                for shot in _summary(revised, d)["shots"]
            }
    _page(out / "index.html", dict(**info, digest=digest, waveform=waveform))
    return {
        "index": str(out / "index.html"),
        "table_sha256": digest,
        "technical_only": True,
        "frames_per_look": budget,
        "looks": list(results),
    }


def _read_table(table: Path, look: str | None, selection: Path | None):
    if (look is None) == (selection is None):
        raise ValueError("choose one look or provide a selection file")
    record = read_json(runner._file(table / "table.json"))
    digest = fingerprint(record)
    if selection:
        choice = Choice.model_validate(read_json(selection))
        if choice.table_sha256 != digest:
            raise ValueError("selection is from a different light table")
    else:
        choice = Choice(version="astrally.choice/1", table_sha256=digest, look=look)
    deck = table / "deck"
    if (
        deck.is_symlink()
        or record["version"] != "astrally.table/1"
        or record["source"] != _identity()
        or record["files"] != _inventory(deck)
    ):
        raise ValueError("stale proof files or renderer, make a new light table")
    d = Directions.model_validate(read_json(deck / "directions.json"))
    if choice.look not in d.looks or choice.look not in record["results"]:
        raise ValueError("unknown look")
    world = World.model_validate(read_json(deck / "world.json"))
    selected = direct(world, d.looks[choice.look])
    spec = deck / f"proof-{choice.look}.json"
    if _proof_world(selected, d) != World.model_validate(read_json(spec)):
        raise ValueError("chosen direction differs from the proof")
    if choice.look in record.get("revisions", {}):
        revision = record["revisions"][choice.look]
        if Path(revision).name != revision or revision not in record["files"]:
            raise ValueError("Invalid proof revision")
        spec = deck / revision
        repaired = World.model_validate(read_json(spec))
        if not selected.original_video or repaired.original_video != selected.original_video:
            raise ValueError("Changed proof reference")
        selected = repaired.model_copy(
            update={"width": selected.width, "height": selected.height, "samples": selected.samples}
        )
        if _proof_world(selected, d) != repaired:
            raise ValueError("Changed proof resolution")
    _, _, planned, current = runner.plan(spec, True, None, resolve_runtime=runner.runtime)
    actual = {s["id"]: s["key"] for s in planned["shots"]}
    proven = {k: v["key"] for k, v in record["results"][choice.look].items()}
    if current["tools"] != record["tools"] or proven != actual:
        raise ValueError("renderer or effective scene changed since proof")
    return choice, d, selected


def take(table: Path, out: Path, look: str | None, selection: Path | None):
    from . import screening

    choice, d, selected = _read_table(table, look, selection)
    out.mkdir(parents=True, exist_ok=False)
    snapshot = _snapshot(table / "deck" / "world.json", selected, out)
    spec = out / "world.json"
    runner.write(spec, snapshot.model_dump(exclude_none=True))
    runner.write(out / "choice.json", choice.model_dump())
    result = runner.execute(spec, out / "cache", True, None)
    if sha256(Path(result["audio_master"])) != sha256(table / "deck" / "soundtrack.wav"):
        raise ValueError("cut audio differs from the light table")
    if _read_table(table, look, selection)[0] != choice:
        raise ValueError("table changed while rendering")
    evidence = screening.publish(result, out)
    # A portable screening view needs no source table or private board files.
    shown = snapshot
    if "repair" in result:
        shown = World.model_validate(read_json(Path(result["repair"]["revision"])))
    info = _summary(shown, d)
    info.update(
        screening=True, selected=choice.look, notes=choice.notes, digest=choice.table_sha256
    )
    _page(out / "index.html", info)
    record = dict(
        version="astrally.screening/1",
        technical_only=True,
        choice=choice.model_dump(),
        world_sha256=sha256(spec),
        cut_sha256=result["cut_sha256"],
        world_key=result["world_key"],
        index_sha256=sha256(out / "index.html"),
        delivery=evidence,
    )
    runner.write(out / "screening.json", record)
    return dict(
        index=str(out / "index.html"),
        preview=str(out / "preview.mp4"),
        editable_scene=result["editable_scene"],
        master=result["cut"],
        **({"repair": result["repair"]} if "repair" in result else {}),
        region_holds=result["region_holds"],
        look=choice.look,
        technical_only=True,
    )


def _verified_cut(out: Path):
    from . import screening

    record = read_json(runner._file(out / "screening.json"))
    choice = Choice.model_validate(read_json(runner._file(out / "choice.json")))
    spec = runner._file(out / "world.json")
    if (
        record["version"] != "astrally.screening/1"
        or record["technical_only"] is not True
        or record["world_sha256"] != sha256(spec)
        or choice.model_dump() != record["choice"]
        or record["index_sha256"] != sha256(runner._file(out / "index.html"))
    ):
        raise ValueError("changed screening inputs")
    result = runner.execute(spec, out / "cache", True, None, verify=True)
    if (
        result["world_key"] != record["world_key"]
        or result["cut_sha256"] != record["cut_sha256"]
        or screening.verify(result, out) != record["delivery"]
    ):
        raise ValueError("changed screening or cut")
    return choice, result


def verify(out: Path):
    choice, result = _verified_cut(out)
    return dict(
        verified=True,
        technical_only=True,
        look=choice.look,
        decoded=result["decoded"],
        region_holds=result["region_holds"],
    )


def command(args):
    if args.stage == "schema":
        return dict(directions=Directions.model_json_schema(), choice=Choice.model_json_schema())
    out = args.out.absolute()
    if args.stage == "pack":
        from .folio import pack

        return pack(args.table.resolve(strict=True), args.take.resolve(strict=True), out)
    if args.stage == "new":
        return new(out)
    if args.stage == "proof":
        return proof(args.world.resolve(strict=True), args.directions.resolve(strict=True), out)
    if args.stage == "take":
        return take(args.table.resolve(strict=True), out, args.look, args.choice)
    return verify(out)
