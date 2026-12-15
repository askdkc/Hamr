"""Camera-independent blocking, contact checks and drawing references for one shot."""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Annotated

import numpy as np
from PIL import Image, ImageDraw
from pydantic import Field, FiniteFloat

from astrally.movie.project import Name, Record, Text, fingerprint, read_json, sha256

from .backends import Data, save
from .pose import Frame, Positive, Track, sample
from .smooth import read_edit
from .world_surface import Surface, solve

Vector = Annotated[list[Track], Field(min_length=3, max_length=3)]
Size = Annotated[int, Field(gt=0, le=16384)]


class Node(Record):
    position: Vector
    parent: Name | None = None
    yaw: Track = 0.0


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


class Accent(Record):
    joint: Name
    start: Frame
    end: int = Field(alias="endExclusive")
    offset_px: list[FiniteFloat] = Field(min_length=2, max_length=2)
    reason: Text


class Actor(Record):
    anchor: Name
    joints: list[Name] = Field(min_length=1)
    surface: Surface | None = None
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
    for track in tracks:
        if isinstance(track, list):
            keys = [k.frame for k in track]
            if keys != sorted(set(keys)) or keys[0] < scene.start or keys[-1] >= scene.end:
                raise ValueError("World keys must increase strictly inside the shot")
    for cue in scene.events:
        if str(int(cue)) != cue or not scene.start <= int(cue) < scene.end:
            raise ValueError(f"Invalid event frame: {cue}")
    for contact in scene.contacts:
        if (
            not scene.start <= contact.start < contact.end <= scene.end
            or contact.joint == contact.target
            or {contact.joint, contact.target} - scene.nodes.keys()
        ):
            raise ValueError(f"Invalid contact: {contact.joint} / {contact.target}")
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


def transforms(scene: World, t: float) -> dict[str, np.ndarray]:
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
            m[:3, 3] = _point(node.position, t, scene.fps)
            poses[key] = poses[node.parent] @ m if node.parent else m
    return poses


def _view(scene: World, frame: int) -> tuple[Data, np.ndarray]:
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
        poses = transforms(scene, frame)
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
                nodes={k: m[:3].tolist() for k, m in poses.items()},
            )
        )
    return rows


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
        actors[key] = info
        for i, row in enumerate(rows):
            f = row["frame"]
            points = np.array([row["nodes"][j] for j in actor.joints])[:, :, 3]
            projected = project(points, matrices[i], f)
            joints = dict(zip(actor.joints, projected.tolist(), strict=True))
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
        for row in rows:
            _draw(folder, scene, row, surfaces)
            row["guide_sha256"] = sha256(folder / f"frame-{row['frame']:06d}.png")
    return actors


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
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp)
        rows = _stage(scene)
        actors = _compose(scene, rows, work, args, inputs)
        if any(p.is_symlink() or sha256(p) != digest for p, digest in inputs.items()):
            raise ValueError("World inputs changed during simulation or linked input")
        if edit and read_edit(*clock, include_cast=True) != edit:
            raise ValueError("Edit changed during simulation")
        summary = dict(
            version="astrally.world/1",
            fps=scene.fps,
            start=scene.start,
            endExclusive=scene.end,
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
                characters=actors,
                edit=edit,
                recipe=scene.model_dump(by_alias=True),
                recipe_sha256=inputs[args.recipe],
                frames_sha256=fingerprint(rows),
                characters_sha256=fingerprint(actors),
            ),
        )
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("Use a new world take directory")
        os.rename(work, args.out)
    return dict(**summary, frames=len(rows), report=str(args.out / "report.json"))
