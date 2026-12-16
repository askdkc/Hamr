"""Validate an editable rig and pack its bind mesh for ozz and Metal."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from astrally.harness.contracts import Unit, Vec
from astrally.movie.project import Record, read_json, sha256

from .backends import save

Quat = Annotated[list[Annotated[float, Field(ge=-1, le=1)]], Field(min_length=4, max_length=4)]


class Pose(Record):
    translation: Vec
    rotation: Quat = Field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0])

    @model_validator(mode="after")
    def normalized(self):
        if abs(math.hypot(*self.rotation) - 1) > 1e-5:
            raise ValueError("expected a unit XYZW quaternion")
        return self


class Key(Pose):
    time: float = Field(ge=0, le=86400)


class Joint(Pose):
    parent: int
    keys: list[Key] = Field(default_factory=list, max_length=65536)


class Influence(Record):
    joint: int = Field(ge=0)
    weight: Unit


class Rig(Record):
    version: Literal["astrally.ozz/1"]
    duration: float = Field(ge=0.0001, le=86400)
    joints: list[Joint] = Field(min_length=1, max_length=1024)
    weights: list[Annotated[list[Influence], Field(min_length=1, max_length=4)]] = Field(
        max_length=100000
    )

    @model_validator(mode="after")
    def validate_tracks(self):
        path = [-1]
        for i, joint in enumerate(self.joints):
            if joint.parent not in path or (i and joint.parent == -1):
                raise ValueError("expected one root and depth-first joint order")
            path = path[: path.index(joint.parent) + 1] + [i]
            previous = -1.0
            for key in joint.keys:
                if not previous < np.float32(key.time / self.duration) or key.time > self.duration:
                    raise ValueError("expected increasing key times within duration")
                previous = np.float32(key.time / self.duration)
        for row in self.weights:
            if (
                any(w.joint >= len(self.joints) for w in row)
                or abs(sum(w.weight for w in row) - 1) > 1e-6
            ):
                raise ValueError("invalid joint index or unnormalized weights")
        return self


def example(project: Path):
    # A segmented strip with a soft hinge is an asymmetric skinning diagnostic.
    vertices, faces, weights = [], [], []
    for i in range(13):
        blend = min(1.0, max(0.0, (i - 4) / 4))
        for x in (-0.12, 0.12):
            vertices.append([x, 0.0, i / 6 - 1])
            weights.append([dict(joint=0, weight=1 - blend), dict(joint=1, weight=blend)])
        if i:
            faces.append([2 * i - 2, 2 * i - 1, 2 * i + 1, 2 * i])
    keys = []
    for time, angle in [(0, 0), (0.5, 60), (1, 0), (1.5, -60), (2, 0)]:
        a = math.radians(angle / 2)
        keys.append(
            dict(time=time, translation=[0, 0, 1], rotation=[0, math.sin(a), 0, math.cos(a)])
        )
    save(
        project / "rig.json",
        dict(
            version="astrally.ozz/1",
            duration=2,
            weights=weights,
            joints=[
                dict(parent=-1, translation=[0, 0, -1]),
                dict(
                    parent=0,
                    translation=[0, 0, 1],
                    keys=keys,
                ),
            ],
        ),
    )
    save(
        project / "mesh.json",
        dict(
            version="astrally.world-mesh/1",
            vertices=vertices,
            faces=faces,
            colors_srgb=[[35 + 7 * i, 185, 235] for i in range(len(vertices))],
        ),
    )


def validate_pair(mesh_path: Path, rig_path: Path):
    from astrally.harness.runner import _mesh

    _mesh(mesh_path)
    mesh = read_json(mesh_path)
    rig = Rig.model_validate(read_json(rig_path))
    if len(rig.weights) != len(mesh["vertices"]):
        raise ValueError("expected weights for each bind vertex")
    return mesh, rig


def prepare(work: Path):
    from astrally.production.appearance import geometry, linear

    sdk = Path(os.environ.get("OZZ_ROOT", "build/ozz/sdk")).resolve()
    libraries = [
        sdk / "lib" / f"libozz_{name}.a" for name in ("animation_offline", "animation", "base")
    ]
    if not all(
        path.is_file() for path in [*libraries, sdk / "include/ozz/animation/runtime/skeleton.h"]
    ):
        raise ValueError(
            "Missing ozz SDK. Run tools/build-ozz.sh or set OZZ_ROOT to its install prefix"
        )
    mesh, rig = validate_pair(work / "mesh.json", work / "rig.json")
    points, tri, normals = geometry(mesh)
    n = len(points)
    packet = np.zeros((n, 16), dtype="<f4")
    packet[:, :3] = points
    packet[:, 4:7] = normals
    packet[:, 8:11] = linear(mesh.get("colors_srgb", [180, 180, 180]))
    packet[:, 12:] = np.asarray(mesh.get("optics_rgba", [138, 0, 0, 0])) / 255
    packet[tri].tofile(work / "triangles.bin")
    influences = np.zeros((n, 8), dtype="<f4")
    for i, row in enumerate(rig.weights):
        for j, w in enumerate(row):
            influences[i, j], influences[i, j + 4] = w.joint, w.weight
    influences[tri].tofile(work / "weights.bin")
    with (work / "tracks.txt").open("w") as f:
        print(len(rig.joints), rig.duration, file=f)
        for joint in rig.joints:
            print(joint.parent, len(joint.keys), *joint.translation, *joint.rotation, file=f)
            for key in joint.keys:
                print(key.time, *key.translation, *key.rotation, file=f)
        print(
            *((points.min(axis=0) + points.max(axis=0)) / 2),
            np.ptp(points, axis=0).max(),
            file=f,
        )
    return ["-I", str(sdk / "include"), *map(str, libraries)], {
        p.name: sha256(p) for p in libraries
    }
