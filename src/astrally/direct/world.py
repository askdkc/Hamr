"""Camera-independent blocking, contact checks and drawing references for one shot."""

from __future__ import annotations

import argparse
import math
import os
from bisect import bisect_right
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Annotated

import numpy as np
from PIL import Image, ImageDraw
from pydantic import Field, FiniteFloat

from astrally.movie.project import Name, Record, Text, fingerprint, read_json, sha256

from .backends import Data, save
from .patches import Grip, Patch, grasp, validate_patches
from .pose import Frame, Positive, Track, sample, validate_curve
from .smooth import read_edit
from .timeline import MOTION_HZ, Timeline
from .world_surface import Surface, solve

Vector = Annotated[list[Track], Field(min_length=3, max_length=3)]
Size = Annotated[int, Field(gt=0, le=16384)]


class Rotation(Record):
    frame: Frame
    xyzw: list[FiniteFloat] = Field(min_length=4, max_length=4)


def _rotation(keys: list[Rotation], t: float) -> np.ndarray:
    i = bisect_right(keys, t, key=lambda k: k.frame)
    left, right = keys[max(0, i - 1)], keys[min(i, len(keys) - 1)]
    a, b = np.array(left.xyzw), np.array(right.xyzw)
    a /= np.linalg.norm(a)
    b /= np.linalg.norm(b)
    u = (t - left.frame) / (right.frame - left.frame) if left != right else 0.0
    dot = float(a @ b)
    if dot < 0:
        b, dot = -b, -dot
    if dot > 0.9995:
        q = (1 - u) * a + u * b
    else:
        theta = math.acos(dot)
        q = math.sin((1 - u) * theta) * a + math.sin(u * theta) * b
    x, y, z, w = q / np.linalg.norm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


class Node(Record):
    position: Vector
    parent: Name | None = None
    yaw: Track = 0.0
    rotation: list[Rotation] = Field(default_factory=list)


class Camera(Record):
    name: Text
    position: Vector
    target: Vector
    lens_mm: Track
    sensor_mm: Positive = 36.0


class Contact(Record):
    joint: Name
    target: Name
    start: Frame
    end: int = Field(alias="endExclusive")
    tolerance_m: Positive
    landing: Name | None = None


class Accent(Record):
    joint: Name
    start: Frame
    end: int = Field(alias="endExclusive")
    offset_px: list[FiniteFloat] = Field(min_length=2, max_length=2)
    reason: Text


class Attachment(Record):
    guide_id: int | None = Field(None, ge=0)
    index: int = Field(ge=0)


class Actor(Record):
    anchor: Name
    joints: list[Name] = Field(min_length=1)
    surface: Surface | None = None
    attachments: dict[Name, Attachment] = Field(default_factory=dict)
    # Absolute original drawing frames -> exposure length until the next key.
    cadence: dict[str, Annotated[int, Field(ge=1, le=3)]] = Field(default_factory=dict)
    accents: list[Accent] = Field(default_factory=list)


class World(Record):
    intent: Text
    fps: int = Field(ge=24, le=120)
    start: Frame
    end: int = Field(alias="endExclusive", le=1000000)
    size: list[Size] = Field(min_length=2, max_length=2)
    nodes: dict[Name, Node] = Field(min_length=1)
    characters: dict[Name, Actor] = Field(min_length=1)
    patches: list[Patch] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    events: dict[str, Text] = Field(default_factory=dict)
    gravity: list[FiniteFloat] = Field(default=[0.0, -9.81, 0.0], min_length=3, max_length=3)
    wind: list[FiniteFloat] = Field(default=[0.0, 0.0, 0.0], min_length=3, max_length=3)
    camera: Camera


def _validate(scene: World) -> None:
    if scene.end <= scene.start:
        raise ValueError("Expected a nonempty world range")
    camera = scene.camera
    tracks = [*camera.position, *camera.target, camera.lens_mm]
    for name, node in scene.nodes.items():
        seen = {name}
        parent = node.parent
        while parent:
            if parent not in scene.nodes or parent in seen:
                raise ValueError(f"Missing or cyclic parent of {name}: {parent}")
            seen.add(parent)
            parent = scene.nodes[parent].parent
        tracks.extend([*node.position, node.yaw])
        if node.rotation:
            frames = [k.frame for k in node.rotation]
            if (
                node.yaw != 0
                or frames != sorted(set(frames))
                or frames[0] < scene.start
                or frames[-1] >= scene.end
                or any(not 1e-9 < math.hypot(*k.xyzw) < 1e9 for k in node.rotation)
            ):
                raise ValueError(f"Invalid quaternion keys or competing yaw on {name}")
    for track in tracks:
        if isinstance(track, list):
            validate_curve(track)
            keys = [k.frame for k in track]
            if keys != sorted(set(keys)) or keys[0] < scene.start or keys[-1] >= scene.end:
                raise ValueError("World keys must increase strictly inside the shot")
    for cue in scene.events:
        if str(int(cue)) != cue or not scene.start <= int(cue) < scene.end:
            raise ValueError(f"Invalid event frame: {cue}")
    validate_patches(scene)
    landings = set()
    for contact in scene.contacts:
        if (
            not scene.start <= contact.start < contact.end <= scene.end
            or contact.joint == contact.target
            or {contact.joint, contact.target} - scene.nodes.keys()
        ):
            raise ValueError(f"Invalid contact: {contact.joint} / {contact.target}")
        if contact.landing:
            owners = [k for k, actor in scene.characters.items() if contact.joint in actor.joints]
            if len(owners) != 1 or contact.landing in landings:
                raise ValueError(f"Expected a unique landing ID and character: {contact.landing}")
            if any(
                other is not contact
                and other.joint == contact.joint
                and (
                    other.start <= contact.start < other.end
                    or (other.end == contact.start and other.target == contact.target)
                )
                for other in scene.contacts
            ):
                raise ValueError(f"Continuous or overlapping support at landing {contact.landing}")
            landings.add(contact.landing)
    for name, actor in scene.characters.items():
        joints = set(actor.joints)
        if (
            len(joints) != len(actor.joints)
            or joints - scene.nodes.keys()
            or actor.anchor not in joints
        ):
            raise ValueError(f"Check skeleton and anchor for {name}")
        if actor.surface and {actor.surface.head, actor.surface.body} - joints:
            raise ValueError(f"Check hair and cloth attachments for {name}")
        if actor.attachments and (not actor.surface or joints.intersection(actor.attachments)):
            raise ValueError(f"Check distinct attachment names and surface for {name}")
        for accent in actor.accents:
            if (
                accent.joint not in joints
                or not scene.start <= accent.start < accent.end <= scene.end
            ):
                raise ValueError(f"Invalid drawing accent for {name}")


def _timesheet(scene: World, actor: Actor) -> tuple[Data, list[int]]:
    exposures = list(range(scene.start, scene.end))
    timing: Data = {}
    if actor.cadence:
        keys = sorted(map(int, actor.cadence))
        if (
            keys[0] != scene.start
            or keys[-1] >= scene.end - 1
            or set(map(str, keys)) != actor.cadence.keys()
        ):
            raise ValueError("Cadence must start at the first key and omit the final key")
        for left, right in zip(keys, [*keys[1:], scene.end - 1], strict=True):
            step = actor.cadence[str(left)]
            lengths = []
            for frame in range(left, right, step):
                length = min(step, right - frame)
                lengths.append(length)
                start = frame - scene.start
                exposures[start : start + length] = [frame] * length
            timing[str(left)] = lengths
    return timing, exposures


def _point(track: Vector, t: float, fps: int) -> np.ndarray:
    return np.array([sample(v, t, fps) for v in track])


def transforms(scene: World, t: float, *, grips: Data | None = None) -> dict[str, np.ndarray]:
    """Local to world, in metres. Positive yaw turns +Z toward +X."""
    poses: dict[str, np.ndarray] = {}
    for name in scene.nodes:
        chain = []
        key: str | None = name
        while key and key not in poses:
            chain.append(key)
            key = scene.nodes[key].parent
        for key in reversed(chain):
            node = scene.nodes[key]
            yaw = math.radians(sample(node.yaw, t, scene.fps))
            c, s = math.cos(yaw), math.sin(yaw)
            m = np.eye(4)
            m[:3, :3] = [[c, 0, s], [0, 1, 0], [-s, 0, c]]
            if node.rotation:
                m[:3, :3] = _rotation(node.rotation, t)
            m[:3, 3] = _point(node.position, t, scene.fps)
            poses[key] = poses[node.parent] @ m if node.parent else m
    for patch in scene.patches:
        if patch.grip and patch.grip.start <= t < patch.grip.end:
            errors = grasp(patch, poses)
            if grips is not None:
                grips[patch.node] = errors
    return poses


def _view(scene: World, frame: float) -> tuple[Data, np.ndarray]:
    camera = scene.camera
    eye = _point(camera.position, frame, scene.fps)
    target = _point(camera.target, frame, scene.fps)
    lens = sample(camera.lens_mm, frame, scene.fps)
    forward = target - eye
    right = np.cross(forward, [0, 1, 0])
    if np.linalg.norm(right) < 1e-9 or lens <= 0:
        raise ValueError(f"Degenerate camera or lens at {frame}")
    forward /= np.linalg.norm(forward)
    right /= np.linalg.norm(right)
    axes = np.array([right, np.cross(forward, right), forward])
    w, h = scene.size
    focal = lens * w / camera.sensor_mm
    intrinsic = np.array([[focal, 0, w / 2], [0, focal, h / 2], [0, 0, 1]])
    projection = intrinsic @ axes
    return dict(
        name=camera.name,
        position=eye.tolist(),
        target=target.tolist(),
        lens_mm=lens,
        focal_px=focal,
    ), np.column_stack((projection, -projection @ eye))


def project(points: np.ndarray, matrix: np.ndarray, frame: int) -> np.ndarray:
    xyz = points @ matrix[:, :3].T + matrix[:, 3]
    if not np.isfinite(xyz).all() or np.any(xyz[..., 2] <= 0):
        raise ValueError(f"Invalid projection or point behind camera at {frame}")
    xyz[..., :2] /= xyz[..., 2:]
    return np.asarray(xyz)


def _stage(scene: World) -> list[Data]:
    rows = []
    for frame in range(scene.start, scene.end):
        grips: Data = {}
        poses = transforms(scene, frame, grips=grips)
        errors = []
        for pair in scene.contacts:
            if pair.start <= frame < pair.end:
                delta = poses[pair.joint][:3, 3] - poses[pair.target][:3, 3]
                error = float(np.linalg.norm(delta))
                if error > pair.tolerance_m:
                    raise ValueError(
                        f"Check IK/contact {pair.joint} -> {pair.target} at {frame}: "
                        f"{error:.6g} m exceeds {pair.tolerance_m:g} m"
                    )
                errors.append(dict(joint=pair.joint, target=pair.target, error_m=error))
        rows.append(
            dict(
                frame=frame,
                event=scene.events.get(str(frame)),
                contacts=errors,
                **({"grips": grips} if scene.patches else {}),
                nodes={k: m[:3].tolist() for k, m in poses.items()},
            )
        )
    return rows


def _landings(scene: World, rows: list[Data]) -> Data:
    """Capture the checked joint once, before subsampling or applying drawing offsets."""
    events = {}
    for pair in scene.contacts:
        if pair.landing:
            node = rows[pair.start - scene.start]["nodes"][pair.joint]
            events[pair.landing] = dict(
                character=next(k for k, a in scene.characters.items() if pair.joint in a.joints),
                joint=pair.joint,
                target=pair.target,
                frame=pair.start,
                fps=scene.fps,
                position_m=[axis[3] for axis in node],
            )
    return events


def _registration(row: Data, source: Data, key: str) -> list[float]:
    """Translate a held cel so the exposed drawing's support stays on its mark."""
    now = row["characters"][key]
    original = source["characters"][key]
    scale = now["proxy"]["pixels_per_unit"] / original["proxy"]["pixels_per_unit"]
    offset = None
    for pair in row["contacts"]:
        joint = pair["joint"]
        if joint not in now["joints"]:
            continue
        predicted = [
            now["proxy"][axis]
            + (original["drawing_px"][joint][i] - original["proxy"][axis]) * scale
            for i, axis in enumerate(("x", "y"))
        ]
        shift = np.array(now["joints"][joint][:2]) - predicted
        if offset is not None and np.linalg.norm(shift - offset) > 0.25:
            raise ValueError(
                f"Conflicting held contacts for {key} at {row['frame']}, add a drawing"
            )
        if offset is None:
            offset = shift
    return offset.tolist() if offset is not None else [0.0, 0.0]


def _draw(folder: Path, scene: World, row: Data, surfaces: Data) -> None:
    canvas = Image.new("RGBA", (scene.size[0], scene.size[1]))
    pen = ImageDraw.Draw(canvas)
    width = max(1, round(scene.size[0] / 960))
    for name in scene.characters:
        xy = row["characters"][name]["drawing_px"]
        if name in surfaces:
            points, info = surfaces[name]
            uv = points[row["frame"] - scene.start, :, :2]
            count = len(info["guide_ids"]) * info["stations"]
            for face in info["triangles"]:
                pen.polygon([tuple(p) for p in uv[count:][face]], outline="#5fd7b1", width=width)
            for guide in uv[:count].reshape(-1, info["stations"], 2):
                pen.line([tuple(p) for p in guide], "#ffbf53", width)
        for key, (x, y) in xy.items():
            parent = scene.nodes[key].parent
            if parent and parent in xy:
                pen.line([tuple(xy[parent]), (x, y)], "#66c4ff", width)
            pen.ellipse(
                (x - width * 2, y - width * 2, x + width * 2, y + width * 2), fill="#eaf4ff"
            )
    canvas.save(folder / f"frame-{row['frame']:06d}.png", compress_level=1)


def _compose(
    scene: World, rows: list[Data], work: Path, args: argparse.Namespace, inputs: dict[Path, str]
) -> Data:
    matrices = []
    for row in rows:
        camera, matrix = _view(scene, row["frame"])
        matrices.append(matrix)
        row.update(camera=camera, projection=matrix.tolist(), characters={})
    surfaces: Data = {}
    actors: Data = {}
    for key, actor in scene.characters.items():
        timing, exposures = _timesheet(scene, actor)
        info: Data = {}
        if timing:
            sheet = work / f"{key}-timing.json"
            save(sheet, timing)
            info["timing_sha256"] = sha256(sheet)
        if actor.surface:
            data, meta = solve(scene, key, actor.surface, work, args, inputs, transforms)
            screen = np.stack(
                [
                    project(p, m, row["frame"])
                    for p, m, row in zip(data, matrices, rows, strict=True)
                ]
            )
            path = work / f"{key}-screen.npy"
            np.save(path, screen, allow_pickle=False)
            meta["screen_sha256"] = sha256(path)
            surfaces[key] = screen, meta
            info["surface"] = meta
            indices = {}
            count = len(meta["guide_ids"]) * meta["stations"]
            for name, link in actor.attachments.items():
                if link.guide_id is None:
                    index = count + link.index
                    if index >= data.shape[1]:
                        raise ValueError(f"Invalid cloth vertex: {name}")
                else:
                    if link.index >= meta["stations"] or link.guide_id not in meta["guide_ids"]:
                        raise ValueError(f"Invalid guide station: {name}")
                    index = meta["guide_ids"].index(link.guide_id) * meta["stations"] + link.index
                indices[name] = index
            info["attachment_indices"] = indices
        actors[key] = info
        for i, row in enumerate(rows):
            f = row["frame"]
            points = np.array([row["nodes"][j] for j in actor.joints])[:, :, 3]
            projected = project(points, matrices[i], f)
            joints = dict(zip(actor.joints, projected.tolist(), strict=True))
            if actor.attachments:
                for name, index in info["attachment_indices"].items():
                    joints[name] = screen[i, index].tolist()
            drawing = {j: xyz[:2] for j, xyz in joints.items()}
            for accent in actor.accents:
                if accent.start <= f < accent.end:
                    drawing[accent.joint] = (
                        np.array(drawing[accent.joint]) + accent.offset_px
                    ).tolist()
            x, y, z = joints[actor.anchor]
            proxy = dict(x=x, y=y, z=z, pixels_per_unit=row["camera"]["focal_px"] / z)
            row["characters"][key] = dict(
                proxy=proxy, joints=joints, drawing_px=drawing, exposure=exposures[i]
            )
            source = rows[exposures[i] - scene.start]
            row["characters"][key]["registration_px"] = _registration(row, source, key)
    if args.guides:
        folder = work / "guides"
        folder.mkdir()
        stride = MOTION_HZ // args.output_fps if args.output_fps else 1
        for row in rows[::stride]:
            _draw(folder, scene, row, surfaces)
            src = folder / f"frame-{row['frame']:06d}.png"
            dest = folder / f"frame-{row['frame'] // stride:06d}.png"
            if src != dest:
                src.rename(dest)
            row["guide_sha256"] = sha256(dest)
    return actors


def compile_scene(scene: World, clock: Timeline) -> None:
    camera = scene.camera
    clock.tracks([*camera.position, *camera.target, camera.lens_mm])
    for node in scene.nodes.values():
        clock.tracks([*node.position, node.yaw, node.rotation])
    scene.events = {str(clock.tick(int(n))): event for n, event in scene.events.items()}
    spans: list[Contact | Grip | Accent] = list(scene.contacts)
    spans.extend(p.grip for p in scene.patches if p.grip)
    for actor in scene.characters.values():
        if actor.cadence:
            raise ValueError(
                "Native motion needs continuous acting. Use the drawing clock for cadence"
            )
        spans.extend(actor.accents)
        if actor.surface:
            actor.surface.substeps = 2
    for span in spans:
        span.start, span.end = clock.tick(span.start), clock.tick(span.end)
    scene.start, scene.end, scene.fps = clock.tick(scene.start), clock.tick(scene.end), MOTION_HZ


def _deliver(rows: list[Data], actors: Data, work: Path, timeline: Timeline) -> list[Data]:
    result = []
    for i in range(0, len(rows), timeline.stride):
        row = rows[i]
        tick = row["frame"]
        row["tick_120"] = tick
        row["frame"] = timeline.display(tick)
        events = [r["event"] for r in rows[max(0, i - timeline.stride + 1) : i + 1] if r["event"]]
        if events:
            row["event"] = " / ".join(events)
        for ref in row["characters"].values():
            ref["exposure"] = row["frame"]
        result.append(row)
    for name, actor in actors.items():
        if surface := actor.get("surface"):
            # Keep the complete state for the next delivery rate, and publish
            # delivery-indexed screen points for drawing and registration.
            screen = work / f"{name}-screen.npy"
            data = np.load(screen, allow_pickle=False)[:: timeline.stride]
            np.save(screen, data, allow_pickle=False)
            surface["screen_sha256"] = sha256(screen)
            surface["state_fps"] = MOTION_HZ
    return result


def command(args: argparse.Namespace) -> Data:
    begin = perf_counter()
    if args.out.exists() or args.out.is_symlink():
        raise FileExistsError("Use a new world take directory")
    inputs = {args.recipe: sha256(args.recipe)}
    scene = World.model_validate(read_json(args.recipe))
    _validate(scene)
    clock = args.edit, args.project, scene.start, scene.end
    edit = read_edit(*clock, include_cast=True) if args.edit else {}
    if edit and (
        edit["fps"] != scene.fps
        or edit["cuts"]
        or any(set(cast) != scene.characters.keys() for cast in edit.get("castByShot", {}).values())
    ):
        raise ValueError("World needs a single shot with matching cast and fps")
    recipe = scene.model_dump(by_alias=True)
    timeline = None
    if args.output_fps:
        timeline = Timeline(scene.fps, args.output_fps, scene.start, scene.end)
        compile_scene(scene, timeline)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp)
        rows = _stage(scene)
        landings = _landings(scene, rows)
        actors = _compose(scene, rows, work, args, inputs)
        if timeline:
            rows = _deliver(rows, actors, work, timeline)
        if any(p.is_symlink() or sha256(p) != digest for p, digest in inputs.items()):
            raise ValueError("World inputs changed during simulation or linked input")
        if edit and read_edit(*clock, include_cast=True) != edit:
            raise ValueError("Edit changed during simulation")
        summary = dict(
            version="astrally.world/1",
            fps=timeline.output if timeline else scene.fps,
            start=timeline.frames.start if timeline else scene.start,
            endExclusive=timeline.frames.stop if timeline else scene.end,
            **(
                {"clock": timeline.info(), "native_frames": len(rows), "interpolated_frames": 0}
                if timeline
                else {}
            ),
            size=scene.size,
            review="pending",
            reused=[k for k, v in actors.items() if v.get("surface", {}).get("reused")],
            seconds=perf_counter() - begin,
        )
        save(
            work / "report.json",
            dict(
                **summary,
                frames=rows,
                landings=landings,
                landings_sha256=fingerprint(landings),
                characters=actors,
                edit=edit,
                recipe=recipe,
                recipe_fingerprint=fingerprint(recipe),
                recipe_sha256=inputs[args.recipe],
                frames_sha256=fingerprint(rows),
                characters_sha256=fingerprint(actors),
            ),
        )
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("Use a new world take directory")
        os.rename(work, args.out)
    return dict(**summary, frames=len(rows), report=str(args.out / "report.json"))
