"""Move the existing coupled solver's pins with the shot's head and body."""

from __future__ import annotations

import argparse
import shutil
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np
from pydantic import Field

from astrally.movie.project import Name, Record, Text, fingerprint, read_json, sha256
from astrally.surface import groom_ir, hair_cloth
from astrally.surface.hair_cloth_gpu import Projector

from .backends import Data
from .contact import native_step
from .patches import moving_faces, project_patches

if TYPE_CHECKING:
    from .world import World


class Surface(Record):
    groom: Text
    cloth: Text
    head: Name
    body: Name
    quality: Literal["preview", "precise"] = "preview"
    friction: float = Field(default=0, ge=0, le=2, allow_inf_nan=False)
    substeps: int = Field(default=4, ge=1, le=8)
    iterations: int = Field(default=5, ge=2, le=16)


def _reuse(previous: Path | None, key: str, signature: str, path: Path) -> Data | None:
    if previous is None:
        return None
    prior = read_json(previous / "report.json")
    if prior.get("version") != "astrally.world/1":
        raise ValueError("Expected a world take for --reuse")
    if fingerprint(prior["characters"]) != prior["characters_sha256"]:
        raise ValueError("Changed world character metadata")
    old = prior["characters"].get(key, {}).get("surface", {})
    source = previous / path.name
    if old.get("signature") != signature or source.is_symlink() or not source.is_file():
        return None
    shutil.copyfile(source, path)
    if sha256(path) != old["state_sha256"]:
        return None
    return dict(old, reused=True)


def solve(
    scene: World,
    key: str,
    spec: Surface,
    work: Path,
    args: argparse.Namespace,
    inputs: dict[Path, str],
    transforms: Callable,
) -> tuple[np.ndarray, Data]:
    count = scene.end - scene.start
    if not 2 <= count <= (3600 if args.output_fps else 60):
        raise ValueError("Coupled hair and cloth exceed the shot budget")
    groom = args.recipe.parent / spec.groom
    cloth = args.recipe.parent / spec.cloth
    for path in (groom, cloth):
        inputs.setdefault(path, sha256(path))
    drivers = {}
    drivers_to_check = [spec.head, spec.body]
    for patch in scene.patches:
        drivers_to_check.append(patch.node)
        if patch.grip:
            drivers_to_check.extend(pad.joint for pad in patch.grip.pads)
    for driver in drivers_to_check:
        name: str | None = driver
        while name:
            node = scene.nodes[name]
            drivers[name] = node.model_dump()
            name = node.parent
    # Only the driving chains affect these particles. Lens, exposure and
    # unrelated joint edits can reuse the same world-space solve.
    signature = fingerprint(
        [
            "moving-contact/2",
            [p.model_dump() for p in scene.patches],
            scene.start,
            scene.end,
            scene.fps,
            scene.gravity,
            scene.wind,
            args.device,
            spec.model_dump(),
            drivers,
            inputs[groom],
            inputs[cloth],
        ]
    )
    path = work / f"{key}-state.npy"
    if old := _reuse(args.reuse, key, signature, path):
        return np.load(path, allow_pickle=False), old

    packet = groom_ir.read_packet(groom)
    panel = hair_cloth.cloth_data(read_json(cloth))
    rest = packet.sim_guides[..., :3].astype(float)
    vertices = panel.vertices

    def move(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
        return np.asarray(points @ matrix[:3, :3].T + matrix[:3, 3])

    initial = transforms(scene, scene.start)
    guides = packet.sim_guides.astype(float)
    guides[..., :3] = move(rest, initial[spec.head])
    packet = replace(packet, sim_guides=guides)
    panel = replace(panel, vertices=move(vertices, initial[spec.body]))
    roots = rest[:, :2].reshape(-1, 3)
    pins = vertices[panel.pinned]

    def attachments(tick: int) -> tuple[np.ndarray, np.ndarray]:
        pose = transforms(scene, scene.start + tick / spec.substeps)
        return move(roots, pose[spec.head]), move(pins, pose[spec.body])

    @lru_cache(maxsize=2)
    def faces_at(tick):
        pose = transforms(scene, scene.start + tick / spec.substeps)
        return tuple(moving_faces(scene.patches, pose))

    def obstacles(tick, x, old, weight, radius):
        return project_patches(
            scene.patches, faces_at(tick - 1), faces_at(tick), x, old, weight, radius, spec.friction
        )

    acceleration = np.add(scene.gravity, scene.wind)
    frames = []
    metrics = []
    with Projector() if args.device == "metal" else nullcontext() as gpu:
        for hair, cloth_points, stats in hair_cloth.simulate(
            packet,
            panel,
            frames=count,
            fps=scene.fps,
            substeps=spec.substeps,
            iterations=spec.iterations,
            hair_accel=acceleration,
            cloth_accel=acceleration,
            attachments=attachments,
            guides_only=True,
            precise=spec.quality == "precise",
            friction=spec.friction,
            obstacles=obstacles if scene.patches else None,
            step_factory=native_step if args.device == "native" else None,
            projector=gpu,
        ):
            frames.append(np.vstack((hair.reshape(-1, 3), cloth_points)))
            metrics.append(stats)
        device = gpu.device if gpu else ("C++ CPU" if args.device == "native" else "CPU")
        dispatches = gpu.dispatches if gpu else 0
    data = np.stack(frames)
    strands = data[:, : rest.shape[0] * rest.shape[1]].reshape(count, *rest.shape)
    arcs = np.linalg.norm(np.diff(strands, axis=2), axis=-1).sum(axis=2)
    error = np.abs(arcs / arcs[0] - 1)
    peak, guide = np.unravel_index(error.argmax(), error.shape)
    faces = data[:, rest.shape[0] * rest.shape[1] :][:, panel.triangles]
    edges = np.linalg.norm(faces - np.roll(faces, 1, axis=2), axis=-1)
    strain = np.abs(edges / edges[0] - 1)
    cloth_peak, face, edge = np.unravel_index(strain.argmax(), strain.shape)
    np.save(path, data, allow_pickle=False)
    return data, dict(
        signature=signature,
        state_sha256=sha256(path),
        groom_sha256=inputs[groom],
        cloth_sha256=inputs[cloth],
        guide_ids=packet.sim_ids.tolist(),
        stations=rest.shape[1],
        triangles=panel.triangles.tolist(),
        pins=panel.pinned.tolist(),
        contacts=metrics,
        max_arc_error=dict(
            value=float(error.max()),
            frame=scene.start + int(peak),
            guide_id=int(packet.sim_ids[guide]),
        ),
        max_edge_error=dict(
            value=float(strain.max()),
            frame=scene.start + int(cloth_peak),
            triangle=int(face),
            edge=int(edge),
        ),
        device=device,
        solver_dispatches=dispatches,
        reused=False,
    )
