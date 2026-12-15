"""Derive a relightable mesh without changing the geometry-fit evidence."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field

from astrally.direct import sandbox
from astrally.direct.shot import Asset
from astrally.harness.contracts import Unit, Vec
from astrally.harness.runner import _mesh
from astrally.movie.project import Name, Record, fingerprint, read_json, sha256

from .board import write_once
from .overlay import _still
from .volume import _visible, foreground

# Roughness, metallic, subsurface weight, toon mix. Artist starting points.
PRESETS = {
    "matte": (0.65, 0, 0, 0),
    "anime": (0.48, 0, 0, 0.83),
    "skin": (0.46, 0, 0.23, 0),
    "metal": (0.25, 1, 0, 0),
    "ceramic": (0.19, 0, 0, 0),
}
Profile = Literal["matte", "anime", "skin", "metal", "ceramic"]


class Zone(Record):
    profile: Profile
    vertices: list[int] = Field(min_length=1, max_length=100000)


class Light(Record):
    direction: Vec
    fill: Unit = 0.35


class Appearance(Record):
    atlas_size: int | None = Field(default=None, ge=16, le=2048)
    shadows: dict[Name, Asset] = Field(default_factory=dict)
    reflections: dict[Name, Asset] = Field(default_factory=dict)
    profile: Profile = "matte"
    zones: list[Zone] = Field(default_factory=list)
    lights: dict[Name, Light] = Field(default_factory=dict)
    maps: dict[Name, Asset] = Field(default_factory=dict)


def geometry(mesh):
    points = np.asarray(mesh["vertices"], dtype=float)
    indices = np.array(
        [(f[0], f[i], f[i + 1]) for f in mesh["faces"] for i in range(1, len(f) - 1)]
    )
    a, b, c = points[indices].transpose(1, 0, 2)
    normals = np.zeros_like(points)
    for col in indices.T:
        np.add.at(normals, col, np.cross(b - a, c - a))
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    return points, indices, normals


def linear(rgb):
    x = np.asarray(rgb, dtype=float) / 255
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def pool(channels, ids, weights, total):
    return np.column_stack(
        [
            np.bincount(ids.ravel(), weights * np.repeat(channel, 3), minlength=len(total))
            for channel in channels.T
        ]
    ) / np.maximum(total[:, None], 1e-9)


def estimate(mesh, subject, panels, root, normals, fallback, recipe):
    """Reject view-dependent outliers using equal votes per observing camera."""
    n = len(normals)
    samples = []
    optical = np.zeros((n, 4))
    votes = np.zeros(n)
    settings = subject.appearance
    for name, view in subject.views.items():
        art = _still(panels[name].image.resolve(root))
        mask = foreground(view, art).ravel()
        pixels, ids, bary = _visible(mesh, view, art.size)
        weights = (bary * mask[pixels, None]).ravel()
        rgb = linear(np.asarray(art).reshape(-1, 4)[pixels, :3])
        total = np.bincount(ids.ravel(), weights, minlength=n)
        values = pool(rgb, ids, weights, total)
        if asset := settings.maps.get(name):
            with Image.open(asset.resolve(recipe.parent), formats=["PNG"]) as image:
                if image.size != art.size or image.mode != "RGBA" or image.n_frames != 1:
                    raise ValueError("expected one registered RGBA optical map")
                channels = np.asarray(image).reshape(-1, 4)[pixels]
            seen = total >= 0.01
            optical[seen] += pool(channels, ids, weights, total)[seen]
            votes += seen
        if light := subject.appearance.lights.get(name):
            direction = np.array(light.direction)
            length = np.linalg.norm(direction)
            if not length:
                raise ValueError("zero artwork light direction")
            cosine = np.maximum(normals @ (direction / length), 0)
            values /= np.maximum(light.fill + (1 - light.fill) * cosine[:, None], 0.18)
        values[total < 0.01] = np.nan
        samples.append(values)
    stack = np.stack(samples)
    count = np.isfinite(stack[:, :, 0]).sum(axis=0)
    stack[:, count == 0] = linear(fallback)
    base = np.nanmedian(stack, axis=0).clip(0, 1)
    srgb = np.where(base <= 0.0031308, 12.92 * base, 1.055 * base ** (1 / 2.4) - 0.055)
    seen = votes > 0
    rows = np.tile(PRESETS[settings.profile], (n, 1)).astype(float)
    rows[seen] = optical[seen] / (255 * votes[seen, None])
    return np.rint(255 * srgb).astype(int).tolist(), count, optics(settings, rows)


def optics(settings, rows):
    assigned = set()
    for zone in settings.zones:
        for i in zone.vertices:
            if not 0 <= i < len(rows) or i in assigned:
                raise ValueError("invalid or overlapping appearance zone")
            assigned.add(i)
            rows[i] = PRESETS[zone.profile]
    return np.rint(rows * 255).astype(int).tolist()


def project(folder, mesh, points, indices, normals, view, size):
    folder.mkdir()
    for name, template in sandbox.SOURCES.items():
        if name in ("scene.cpp", "scene.metal"):
            template = "relight" + Path(name).suffix
        shutil.copyfile(sandbox.BASE / template, folder / name)
    shutil.copyfile(sandbox.BASE / "raster.mm", folder / "raster.mm")
    width, height = (max(16, round(512 * x / max(size))) for x in size)
    job = sandbox.Job(width=width, height=height, count=3, sigma=4)
    write_once(folder / "job.json", job.model_dump())
    right, down = view.axes()
    basis = np.array([right, -down, -np.cross(right, down)]).T
    pos = (points - view.target) @ basis
    pos[:, :2] *= 2 / view.width
    pos[:, 1] *= width / height
    z = pos[:, 2].copy()
    pos[:, 2] = 0.05 + 0.9 * (z.max() - z) / max(np.ptp(z), 1e-9)
    # Four float4s per vertex. Keep mesh geometry and color independent of the lights.
    packet = np.zeros((len(points), 16), dtype="<f4")
    packet[:, :3] = pos
    packet[:, 4:7] = normals @ basis
    packet[:, 8:11] = linear(mesh["colors_srgb"])
    packet[:, 12:] = np.asarray(mesh["optics_rgba"]) / 255
    stream = packet[indices]
    if "corner_uv" in mesh:
        uv = np.array(mesh["corner_uv"]).reshape(-1, 3, 2)
        stream[:, :, 3] = uv[:, :, 0]
        stream[:, :, 7] = 1 - uv[:, :, 1]
        stream[:, :, 11] = 1
        with Image.open(folder.parent / "albedo.png") as image:
            np.asarray(image.convert("RGBA")).tofile(folder / "albedo.bin")
    stream.tofile(folder / "triangles.bin")


def build(out, name, part, subject, panels, root, pin, recipe):
    mesh = read_json(Path(part["mesh"]))
    points, indices, normals = geometry(mesh)
    settings = subject.appearance
    if (settings.shadows or settings.reflections) and not settings.atlas_size:
        raise ValueError("Registered shadow and reflection passes require atlas_size")
    if (
        settings.lights.keys()
        | settings.maps.keys()
        | settings.shadows.keys()
        | settings.reflections.keys()
    ) - subject.views.keys():
        raise ValueError("light or optical map references an unregistered view")
    mesh["colors_srgb"], count, mesh["optics_rgba"] = estimate(
        mesh, subject, panels, root, normals, part["color"], recipe
    )
    camera = next(k for k, v in subject.views.items() if not v.crop)
    with Image.open(panels[camera].image.resolve(root)) as image:
        size = image.size
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "look"
        stage.mkdir()
        material = dict(color=[1.0, 1.0, 1.0])
        extra = {}
        if settings.atlas_size:
            from .atlas import bake

            atlas = stage / "albedo.png"
            extra["unobserved_tile_pixels"] = bake(
                atlas, mesh, subject, panels, root, recipe, indices, normals
            )
            material["albedo"] = dict(file=atlas.name, sha256=sha256(atlas))
        path = stage / "surface.mesh.json"
        path.write_text(json.dumps(mesh, separators=(",", ":"), allow_nan=False))
        _mesh(path)
        project(stage / "sandbox", mesh, points, indices, normals, subject.views[camera], size)
        report = dict(
            version="astrally.appearance/1",
            reconstruction=pin,
            subject=name,
            geometry=part["sha256"],
            settings=settings.model_dump(),
            camera=camera,
            mesh=dict(file=path.name, sha256=sha256(path)),
            unobserved=int((count == 0).sum()),
            single_view=int((count == 1).sum()),
            sandbox={p.name: sha256(p) for p in (stage / "sandbox").iterdir()},
            world=dict(
                material=material,
                model=dict(
                    geometry="mesh",
                    smooth=True,
                    material=name,
                    position=[0.0, 0.0, 0.0],
                    scale=[1.0, 1.0, 1.0],
                    mesh=dict(file=path.name, sha256=sha256(path)),
                ),
            ),
            **extra,
            art_approved=False,
        )
        folder = out / ("appearance-" + fingerprint(report))
        write_once(stage / "appearance.json", report)
        if folder.exists():
            if (
                sha256(folder / path.name) != report["mesh"]["sha256"]
                or (
                    settings.atlas_size
                    and sha256(folder / atlas.name) != material["albedo"]["sha256"]
                )
                or read_json(folder / "appearance.json") != report
            ):
                raise ValueError("changed appearance evidence")
            for file in (stage / "sandbox").iterdir():
                if sha256(folder / file.relative_to(stage)) != sha256(file):
                    raise ValueError("changed appearance evidence")
        else:
            stage.rename(folder)
    return dict(
        **({"albedo": str(folder / atlas.name)} if settings.atlas_size else {}),
        mesh=str(folder / path.name),
        sha256=report["mesh"]["sha256"],
        report=str(folder / "appearance.json"),
        sandbox=str(folder / "sandbox"),
    )
