"""Resolve typed world dependencies, execute on the local Mac, and seal proof."""

from __future__ import annotations

import fcntl
import json
import math
import shutil
import subprocess
import wave
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field

from astrally.blender_bridge.runner import blender_worker, resolve_blender, verify_metal_traces
from astrally.movie import media
from astrally.movie.project import Name, Record, Sha, Text, fingerprint, read_json, sha256
from astrally.production import board
from astrally.surface import catalog, materials

from .comparison import compare
from .contracts import World
from .direction import RATE, cues, region_holds, review_target
from .motion import envelope

HERE = Path(__file__).resolve().parent


class Go(Record):
    version: Literal["astrally.board-go/1"]
    board_sha256: Sha
    user: Text
    note: Text
    decision: Literal["go"]


class ArtReview(Record):
    version: Literal["astrally.world-review/1"]
    board_sha256: Sha
    cut_sha256: Sha
    review_target_sha256: Sha
    role: Literal["astra", "user"]
    reviewer: Text
    verdict: Literal["accept", "revise"]
    observations: dict[Name, Text] = Field(min_length=1)


def write(path, value):
    with path.open("x", encoding="utf-8") as out:
        json.dump(value, out, indent=2, ensure_ascii=False, allow_nan=False)
        out.write("\n")


def version(command):
    return subprocess.check_output(command, text=True, timeout=12).splitlines()[0]


def runtime():
    renderer = str(Path(resolve_blender()).resolve(strict=True))
    tools = {
        n: str(Path(shutil.which(n) or "").resolve(strict=True)) for n in ("ffmpeg", "ffprobe")
    }
    if any(not Path(p).is_file() for p in tools.values()):
        raise ValueError("ffmpeg and ffprobe must be installed")
    return renderer, {
        "blender_version": version([renderer, "--version"]),
        "blender_binary_sha256": sha256(Path(renderer)),
        "ffmpeg": version([tools["ffmpeg"], "-version"]),
        "ffprobe": version([tools["ffprobe"], "-version"]),
        "machine": version(["sw_vers", "-buildVersion"]),
        "numpy": np.__version__,
    }


def code(*files):
    return {p.name: sha256(p) for p in files}


def _mesh(path):
    if path.stat().st_size > 16_000_000:
        raise ValueError("mesh packet exceeds size limit")
    data = read_json(path)
    if (
        set(data) - {"uv", "corner_uv", "colors_srgb", "optics_rgba"}
        != {"version", "vertices", "faces"}
        or data["version"] != "astrally.world-mesh/1"
    ):
        raise ValueError("expected a data-only Astrally world mesh")
    vs, faces = data["vertices"], data["faces"]

    def vec(v, n):
        return (
            isinstance(v, list)
            and len(v) == n
            and all(type(x) in (int, float) and math.isfinite(x) and abs(x) <= 1e4 for x in v)
        )

    if not isinstance(vs, list) or not 3 <= len(vs) <= 100000 or not all(vec(v, 3) for v in vs):
        raise ValueError("invalid mesh coordinates")
    if (
        not isinstance(faces, list)
        or not 1 <= len(faces) <= 150000
        or not all(
            isinstance(f, list)
            and 3 <= len(f) <= 8
            and all(type(i) is int and 0 <= i < len(vs) for i in f)
            and len(set(f)) == len(f)
            for f in faces
        )
    ):
        raise ValueError("invalid mesh faces")
    if "colors_srgb" in data and (
        not isinstance(data["colors_srgb"], list)
        or len(data["colors_srgb"]) != len(vs)
        or not all(
            vec(c, 3) and all(type(x) is int and 0 <= x <= 255 for x in c)
            for c in data["colors_srgb"]
        )
    ):
        raise ValueError("expected one sRGB byte triple per mesh vertex")
    if "optics_rgba" in data and (
        "colors_srgb" not in data
        or not isinstance(data["optics_rgba"], list)
        or len(data["optics_rgba"]) != len(vs)
        or not all(
            vec(row, 4) and all(type(x) is int and 0 <= x <= 255 for x in row)
            for row in data["optics_rgba"]
        )
    ):
        raise ValueError("expected four optical bytes per colored vertex")
    if "corner_uv" in data and (
        "uv" in data
        or not isinstance(data["corner_uv"], list)
        or len(data["corner_uv"]) != sum(map(len, faces))
        or not all(vec(v, 2) for v in data["corner_uv"])
    ):
        raise ValueError("expected one UV per mesh corner")
    if "uv" in data and (
        not isinstance(data["uv"], list)
        or len(data["uv"]) != len(vs)
        or not all(vec(v, 2) for v in data["uv"])
    ):
        raise ValueError("expected one UV per mesh vertex")


def _image(path):
    with Image.open(path, formats=["PNG", "JPEG"]) as im:
        if getattr(im, "n_frames", 1) != 1 or im.width * im.height > 8_400_000:
            raise ValueError("albedo must be one PNG or JPEG no larger than 8.4 MP")
        im.load()


def _art(spec, world, technical, approval):
    target = world.board.resolve(spec.parent) if world.board else None
    design = board.checked(target) if target else None
    if design:
        shot_ids = {p.id for p in design.board.panels if p.role == "shot"}
        if shot_ids != set(world.shots):
            raise ValueError("the locked board and world must have the same shot IDs")
    if technical:
        if approval is not None:
            raise ValueError("technical preview does not read a GO attestation")
        return {
            "board_sha256": design.digest if design else None,
            "user_go": None,
            "technical_only": True,
        }
    if design is None or approval is None:
        raise ValueError("production needs a locked Astra board and an explicit user GO file")
    go = Go.model_validate(read_json(approval))
    if go.board_sha256 != design.digest or go.user.casefold() == "astra":
        raise ValueError("GO must be from the user and pin the exact board digest")
    from astrally.production.fit import require_fit

    fit = require_fit(design, target.parent, spec)
    board.require_character_art(design.board)
    return {
        **fit,
        "board_sha256": design.digest,
        "user_go": go.model_dump(),
        "technical_only": False,
    }


def _scene_input(source, pin):
    """Compile only pinned source. Never read implicit companion files in a world."""
    import hashlib

    from astrally import sculta
    from astrally.export.scene_transfer import Glb

    if source.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("scene exceeds 128 MiB")
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("scene changed after pin verification")
    if source.suffix.lower() == ".sculta":
        program = sculta.executable()
        if not program:
            raise ValueError("Install sculta or set ASTRALLY_SCULTA")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.glb"
            sculta.evaluate(program, raw, path)
            if path.stat().st_size > 128 * 1024 * 1024:
                raise ValueError("compiled scene exceeds 128 MiB")
            raw = path.read_bytes()
    doc = Glb(raw).doc
    if doc.get("cameras") or "KHR_lights_punctual" in doc.get("extensionsUsed", []):
        raise ValueError("World scenes supply their own cameras and lights")
    if len(doc.get("scenes", [])) != 1:
        raise ValueError("Expected a single GLB scene")
    return hashlib.sha256(raw).hexdigest(), raw


def plan(spec, technical, approval, resolve_runtime=runtime):
    world = World.model_validate(read_json(spec))
    if world.original_video:
        world.original_video.resolve(spec.parent)
    art = _art(spec, world, technical, approval)
    renderer, tools = resolve_runtime()
    material_rows, models, assets = {}, {}, {}
    mat_keys, model_keys, scenes = {}, {}, {}
    optics = code(
        HERE / "blender_world.py",
        HERE.parent / "scripts" / "cycles_device.py",
        HERE / "motion.py",
        Path(materials.__file__).with_name("materials_blender.py"),
    )
    for n, m in world.materials.items():
        data = m.model_dump()
        if m.catalog:
            data = {"atlas": materials.recipe(catalog.get(m.catalog), uv_span=(1000.0, 1000.0))}
        elif m.albedo:
            src = m.albedo.resolve(spec.parent)
            _image(src)
            assets[m.albedo.sha256] = (src, "png" if src.suffix.lower() == ".png" else "jpg")
            data["albedo"] = m.albedo.sha256
        mat_keys[n] = fingerprint(["material/1", data])
        material_rows[n] = data
    for n, m in world.models.items():
        data = m.model_dump()
        # Preserve authored UV layouts and sheet deformation. The actual
        # generated topology participates in the model and shot cache keys.
        mat = world.materials.get(m.material)
        if m.geometry in {"box", "sphere"} and mat and not (mat.albedo or mat.catalog):
            from astrally.sculta import primitive

            solid = primitive(m.geometry)
            if solid is not None:
                data["sculta"] = solid
        if m.geometry == "scene":
            src = m.mesh.resolve(spec.parent)
            if m.mesh.sha256 not in scenes:
                digest, payload = _scene_input(src, m.mesh.sha256)
                scenes[m.mesh.sha256] = digest
                assets[digest] = (payload, "glb")
            data["mesh"] = scenes[m.mesh.sha256]
            data["source_sha256"] = m.mesh.sha256
        elif m.mesh:
            src = m.mesh.resolve(spec.parent)
            _mesh(src)
            assets[m.mesh.sha256] = (src, "json")
            data["mesh"] = m.mesh.sha256
            packet = read_json(src)
            mat = world.materials[m.material]
            if "optics_rgba" in packet and (
                mat.catalog or mat.mineral or (mat.albedo and "corner_uv" not in packet)
            ):
                raise ValueError(f"{n}: reconstructed surface requires a plain material")
            if mat.albedo and "uv" not in packet and "corner_uv" not in packet:
                raise ValueError(f"{n}: image-textured custom mesh needs explicit UVs")
        model_keys[n] = fingerprint(["model/1", data, mat_keys.get(m.material)])
        models[n] = data
    light = {n: lamp.model_dump() for n, lamp in world.lights.items()}
    wind = world.wind.model_dump() if world.wind else None
    base = dict(
        finish=world.finish.model_dump(),
        sky=world.sky,
        sky_power=world.sky_power,
        seed=world.seed,
        samples=world.samples,
        fps=world.fps,
        width=world.width,
        height=world.height,
    )
    shots = []
    for name, s in world.timeline():
        members = sorted(s.models or world.models)
        lamps = sorted(s.lights or world.lights)
        uses_wind = wind is not None and any(models[n]["wind"] for n in members)
        # This is the *effective* render slice, not a hash of the whole world.
        # Camera/lighting rebuild this shot; art notes and unseen models do not.
        shots.append(
            dict(
                id=name,
                start=s.start,
                end=s.end,
                models=members,
                lights=lamps,
                camera_data=world.cameras[s.camera].model_dump(),
                wind_active=uses_wind,
            )
        )
        shots[-1]["key"] = fingerprint(
            [
                "cycles-metal-shot/1",
                base,
                shots[-1],
                [[n, model_keys[n]] for n in members],
                [[n, light[n]] for n in lamps],
                wind if uses_wind else None,
                optics,
                tools,
            ]
        )
    movie_n = shots[-1]["end"]
    blob = dict(
        **base,
        models=models,
        materials=material_rows,
        lights=light,
        shots=shots,
        wind=wind,
        end=movie_n,
    )
    blob["world_key"] = fingerprint(["world/1", blob, optics, tools])
    # Sound direction changes invalidate the cut, preserving the scene and shot cache.
    blob["score"] = world.score.model_dump() if world.score else None
    picture_keys = [s["key"] for s in shots]
    audio_key = fingerprint(
        [
            "sound/2",
            blob["score"],
            code(HERE / "score.py") if world.score else None,
            wind,
            world.seed,
            world.fps,
            movie_n,
            code(HERE / "motion.py", HERE / "runner.py"),
            tools["numpy"],
        ]
    )
    export_key = fingerprint(
        [
            "cut/1",
            picture_keys,
            audio_key,
            tools["ffmpeg"],
            tools["ffprobe"],
            code(Path(media.__file__), HERE / "runner.py"),
        ]
    )
    return (
        renderer,
        assets,
        blob,
        {
            "version": "astrally.world-plan/1",
            "art": art,
            **(
                {"original_video": world.original_video.model_dump()}
                if world.original_video
                else {}
            ),
            "tools": tools,
            "world_key": blob["world_key"],
            "materials": mat_keys,
            "models": model_keys,
            "shots": shots,
            "audio_key": audio_key,
            "export_key": export_key,
            "brief": world.brief,
            "intent": {name: s.intent for name, s in world.timeline()},
            "cues": cues(world),
        },
    )


def _root(path):
    path = path.absolute()
    if path.is_symlink():
        raise ValueError("linked cache root")
    return path


@contextmanager
def locked(root):
    root.mkdir(exist_ok=True)
    path = root / "lock"
    if path.is_symlink():
        raise ValueError("linked lock")
    with path.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise ValueError("world cache is busy") from e
        yield


def _file(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"missing or symlinked artifact: {path.name}")
    return path


def _cache(root, prefix, key):
    path = root / (prefix + "-" + key)
    if path.is_symlink():
        raise ValueError("linked cache record")
    return path


def _seal(path, key, names, evidence):
    write(
        path / "receipt.json",
        dict(
            key=key, files={name: sha256(_file(path / name)) for name in names}, evidence=evidence
        ),
    )


def _cached(path, key, names):
    receipt = read_json(_file(path / "receipt.json"))
    if receipt.get("key") != key or receipt.get("files") != {
        name: sha256(_file(path / name)) for name in names
    }:
        raise ValueError(f"cache bytes or job identity diverged: {path.name}; choose a fresh cache")
    return receipt["evidence"]


def _shot_files(job):
    return ["device.json", "shot.mp4", *(f"{i:06d}.png" for i in range(job["end"] - job["start"]))]


def _silent(path, world, job):
    n = job["end"] - job["start"]
    for i in range(n):
        p = _file(path / f"{i:06d}.png")
        with Image.open(p, formats=["PNG"]) as im:
            if im.size != (world["width"], world["height"]) or getattr(im, "n_frames", 1) != 1:
                raise ValueError("frame has the wrong dimensions")
            im.load()
    pattern = str(path).replace("%", "%%") + "/%06d.png"
    media._run(
        [
            *media._FFMPEG,
            "-protocol_whitelist",
            "file",
            "-f",
            "image2",
            "-threads",
            media.DECODE_THREADS,
            "-framerate",
            str(world["fps"]),
            "-start_number",
            "0",
            "-start_number_range",
            "1",
            "-i",
            pattern,
            "-frames:v",
            str(n),
            "-an",
            "-vf",
            "setsar=1",
            *media.LOSSLESS_VIDEO,
            "-fps_mode",
            "passthrough",
            "-enc_time_base:v",
            f"1:{world['fps']}",
            str(path / "shot.mp4"),
        ]
    )
    return media.inspect_clip(
        path / "shot.mp4", frames=n, fps=world["fps"], width=world["width"], height=world["height"]
    )


def _sound(path, w):
    # Original stereo ambience. The same absolute gust modulates energy; do
    # not restart the random bed or envelope at a camera cut.
    n = RATE * w["end"] // w["fps"]
    t = np.arange(n, dtype=float) / RATE
    state = np.random.default_rng(w["seed"])
    knots = np.arange(0, n + 600, 600)
    base = np.interp(np.arange(n), knots, state.standard_normal(len(knots))) * 0.020
    gust = np.interp(
        t * w["fps"], np.arange(w["end"] + 1), [envelope(w["wind"], f) for f in range(w["end"] + 1)]
    )
    ambience = base * (0.23 + 1.1 * gust) + 0.012 * np.sin(2 * math.pi * 57 * t)
    shift = np.interp(t - 0.008, t, ambience, left=0)
    fade = np.minimum(1, np.minimum(t, (n - 1) / RATE - t) * 22)
    rgb = np.stack([ambience, 0.79 * ambience + 0.21 * shift], axis=1) * fade[:, None]
    if w.get("score") is not None:
        from . import score

        music = score.render(score.Score.model_validate(w["score"]), w["end"], w["fps"], w["seed"])
        if music.shape != rgb.shape or not np.isfinite(music).all():
            raise ValueError("invalid score clock or samples")
        rgb = music + 0.26 * rgb if w["wind"] else music
        if np.max(np.abs(rgb)) > 1:
            raise ValueError("reduce the score gain to prevent clipping")
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, RATE, n, "NONE", "not compressed"))
        out.writeframes(np.rint(np.clip(rgb, -1, 1) * 32767).astype("<i2").tobytes())


def _worker(renderer, temp, world, scene, build, jobs, assets, log):
    paths = {}
    (temp / "inputs").mkdir()
    for key, (src, suffix) in assets.items():
        dest = temp / "inputs" / (key + "." + suffix)
        if isinstance(src, bytes):
            dest.write_bytes(src)
        else:
            shutil.copyfile(src, dest)
        if sha256(dest) != key:
            raise ValueError("input changed while creating the execution snapshot")
        paths[key] = str(dest)
    w = {
        **world,
        "materials": {
            k: ({**m, "albedo": paths[m["albedo"]]} if m.get("albedo") else m)
            for k, m in world["materials"].items()
        },
        "models": {
            k: ({**m, "mesh": paths[m["mesh"]]} if m.get("mesh") else m)
            for k, m in world["models"].items()
        },
    }
    req = temp / "request.json"
    write(req, dict(scene=str(scene), world=w, build=build, jobs=jobs))
    with log.open("x") as stream:
        cmd = [
            renderer,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--threads",
            "4",
            "--debug-cycles",
            "--python-exit-code",
            "1",
            *blender_worker(HERE / "blender_world.py", str(req), render=bool(jobs), device="metal"),
        ]
        proc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT, timeout=1800)
    if proc.returncode:
        raise ValueError(log.read_text(errors="replace")[-4000:])
    if jobs:
        renders = sum(
            len(job["frames"]) if "frames" in job else job["end"] - job["start"] for job, _ in jobs
        )
        verify_metal_traces(log, renders)


def execute(spec, workspace, technical, approval, *, verify=False):
    if not read_json(spec).get("original_video"):
        return _execute_once(spec, workspace, technical, approval, verify=verify)
    from . import repair

    root = _root(workspace)
    if verify and not root.is_dir():
        raise ValueError("world cache does not exist")
    root.mkdir(exist_ok=True)
    key = fingerprint([str(spec.absolute()), sha256(spec), technical])
    folder = _cache(root, "repair", key)

    def render(revision):
        return _execute_once(revision, workspace, technical, approval, verify=verify)

    with locked(folder):
        return repair.run(spec, folder, render, verify=verify)


def _execute_once(spec, workspace, technical, approval, *, verify=False):
    renderer, assets, w, p = plan(spec, technical, approval)
    root = _root(workspace)
    if verify and not root.is_dir():
        raise ValueError("world cache does not exist")
    shots = {s["id"]: _cache(root, "shot", s["key"]) for s in w["shots"]}
    scene = _cache(root, "world", w["world_key"])
    cut = _cache(root, "cut", p["export_key"])
    sound = _cache(root, "audio", p["audio_key"])

    def validated(job, path):
        data = _cached(path, job["key"], _shot_files(job))
        actual = read_json(_file(path / "device.json"))
        if (
            actual["engine"] != "CYCLES_METAL"
            or not actual["device"]
            or actual["shot"] != job["id"]
            or ([r["frame"] for r in actual["samples"]] != list(range(job["start"], job["end"])))
        ):
            raise ValueError("Metal shot receipt does not match the effective timeline")
        return data

    with locked(root):
        hit = []
        for s in w["shots"]:
            if shots[s["id"]].exists():
                validated(s, shots[s["id"]])
                hit.append(s["id"])
        missing = [s for s in w["shots"] if s["id"] not in hit]
        if scene.exists():
            _cached(scene, w["world_key"], ["world.blend", "world-audit.json"])
        elif verify:
            raise ValueError("editable world has not been produced")
        if verify and missing:
            raise ValueError("not all shots have been produced")

        def render_batch(batch):
            with TemporaryDirectory(prefix=".build-", dir=root) as td:
                temp = Path(td)
                build = not scene.exists()
                stage = temp / "world"
                stage.mkdir()
                master = (stage if build else scene) / "world.blend"
                jobs = []
                for s in batch:
                    d = temp / s["key"]
                    d.mkdir()
                    jobs.append((s, str(d)))
                _worker(renderer, temp, w, master, build, jobs, assets, temp / "blender.log")
                if build:
                    audit = read_json(_file(stage / "world-audit.json"))
                    if not audit.get("reopened") or not audit.get("one_scene"):
                        raise ValueError("editable world reopen evidence missing")
                    _seal(stage, w["world_key"], ["world.blend", "world-audit.json"], audit)
                    stage.rename(scene)
                for s, name in jobs:
                    d = Path(name)
                    proof = _silent(d, w, s)
                    _seal(d, s["key"], _shot_files(s), proof)
                    validated(s, d)
                    d.rename(shots[s["id"]])

        comparisons = []
        if "original_video" in p:
            original = spec.parent / p["original_video"]["file"]
            for shot in w["shots"]:
                if shot in missing or not scene.exists():
                    render_batch([shot] if shot in missing else [])
                comparisons.append(
                    compare(
                        original,
                        shots[shot["id"]] / "shot.mp4",
                        root,
                        shot["id"],
                        Fraction(shot["start"], w["fps"]),
                    )
                )
        elif missing or not scene.exists():
            render_batch(missing)
        if not sound.exists() and not verify:
            with TemporaryDirectory(prefix=".audio-", dir=root) as td:
                stage = Path(td) / "audio"
                stage.mkdir()
                _sound(stage / "master.wav", w)
                _seal(stage, p["audio_key"], ["master.wav"], {"clock_hz": RATE})
                stage.rename(sound)
        _cached(sound, p["audio_key"], ["master.wav"])
        clips = [shots[s["id"]] / "shot.mp4" for s in w["shots"]]
        pcm = sound / "master.wav"
        domain = dict(
            counts=[s["end"] - s["start"] for s in w["shots"]],
            width=w["width"],
            height=w["height"],
            fps=w["fps"],
        )
        if cut.exists():
            receipt = _cached(cut, p["export_key"], ["film.mov"])
            if receipt != media.verify(clips, pcm, cut / "film.mov", **domain):
                raise ValueError("decoded cut proof differs")
        elif verify:
            raise ValueError("no rendered cut")
        else:
            with TemporaryDirectory(prefix=".cut-", dir=root) as td:
                stage = Path(td) / "cut"
                stage.mkdir()
                receipt = media.assemble(clips, pcm, stage / "film.mov", **domain)
                _seal(stage, p["export_key"], ["film.mov"], receipt)
                stage.rename(cut)
        if comparisons:
            comparisons.append(compare(original, cut / "film.mov", root, "master"))
        cut_digest = sha256(cut / "film.mov")
        holds = region_holds(cut / "film.mov", p["cues"], w["width"], w["height"])
        if holds and sha256(cut / "film.mov") != cut_digest:
            raise ValueError("cut changed during region inspection")
        # Re-resolve art files and hashes after production; no stale GO packet
        # is implicitly promoted if the board or manifest was edited in flight.
        _, _, _, current = plan(
            spec, technical, approval, resolve_runtime=lambda: (renderer, p["tools"])
        )
        if current != p:
            raise ValueError(
                "world inputs changed during production; run again against current pins"
            )
        return {
            **p,
            **({"comparisons": comparisons} if comparisons else {}),
            "reused_shots": hit,
            "rendered_shots": [s["id"] for s in missing],
            "editable_scene": str(scene / "world.blend"),
            "scene_audit": str(scene / "world-audit.json"),
            "shot_receipts": {x["id"]: str(shots[x["id"]] / "device.json") for x in w["shots"]},
            "audio_master": str(pcm),
            "cut": str(cut / "film.mov"),
            "cut_sha256": cut_digest,
            "region_holds": holds,
            "review_target_sha256": review_target(p, cut_digest),
            "art_review": "pending",
            "decoded": receipt,
        }


def review(result, assessment_a, assessment_b):
    if result["art"]["technical_only"]:
        raise ValueError("technical-only runs cannot be artistically approved")
    pair = [ArtReview.model_validate(read_json(x)) for x in (assessment_a, assessment_b)]
    if len({x.reviewer.casefold() for x in pair}) != 2 or {x.role for x in pair} != {
        "astra",
        "user",
    }:
        raise ValueError("need independent Astra and user review roles")
    if next(x for x in pair if x.role == "user").reviewer != result["art"]["user_go"]["user"]:
        raise ValueError("only the user who gave GO can sign the user review")
    if any(
        x.board_sha256 != result["art"]["board_sha256"]
        or x.cut_sha256 != result["cut_sha256"]
        or x.review_target_sha256 != result["review_target_sha256"]
        or set(x.observations) != set(result["intent"])
        for x in pair
    ):
        raise ValueError("each review must assess every current shot against the approved board")
    return {
        "version": "astrally.review-decision/1",
        "status": "accepted" if all(x.verdict == "accept" for x in pair) else "revise",
        "reviews": [x.model_dump() for x in pair],
    }
