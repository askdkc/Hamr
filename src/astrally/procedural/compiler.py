"""Compile one editable recipe to an immutable graph, spatial cells and shared meshes."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
from array import array
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import numpy as np

from astrally import sculta
from astrally.creation import check_solids
from astrally.movie.project import fingerprint, read_json, sha256

from . import dynamics, generators, profiles
from .schema import Body, Solid, Weather, WorldV2
from .shapes import Mesh
from .spatial import PAGE_SIZE, read_block


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def _json(path, value):
    _save(path, json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def _mesh(vertices, faces):
    v = np.asarray(vertices, dtype=float)
    if v.ndim != 2 or v.shape[1] != 3 or len(v) < 3 or not np.isfinite(v).all():
        raise ValueError("empty or invalid mesh")
    triangles = [[f[0], f[i], f[i + 1]] for f in faces for i in range(1, len(f) - 1)]
    if not triangles or np.min(triangles) < 0 or np.max(triangles) >= len(v):
        raise ValueError("invalid face indices")
    return dict(vertices=v.tolist(), faces=triangles)


def _block(root, data):
    pin = hashlib.sha256(data).hexdigest()
    path = root / "cells" / f"{pin}.bin"
    if path.is_symlink() or not path.is_file() or sha256(path) != pin:
        _save(path, data)
    return pin


class Builder:
    def __init__(self, name, node, seed, detail):
        self.name = name
        self.node = node
        self.rng = random.Random(f"{seed}/{name}")
        self.detail = detail
        self.prototypes = {}
        self.rows = {}

    def mesh(
        self,
        name,
        vertices,
        faces,
        color,
        roughness=0.6,
        metal=0.0,
        emission=0.0,
        transmission=0.0,
        motion=None,
        smooth=False,
        lod=None,
        surface=None,
        colors=None,
    ):
        if name in self.rows:
            raise ValueError(f"duplicate prototype: {name}")
        self.rows[name] = array("f")
        self.prototypes[name] = dict(
            **_mesh(vertices, faces),
            color=list(color),
            roughness=roughness,
            metal=metal,
            emission=emission,
            transmission=transmission,
            smooth=smooth,
            lod=_mesh(*lod) if lod else None,
            motion=motion,
            velocity=self.node["velocity"],
            hidden=self.node["hidden"],
        )

        if surface is not None:
            self.prototypes[name]["surface"] = surface
        if colors is not None:
            rgb = np.asarray(colors, dtype=float)
            if (
                rgb.shape != (len(vertices), 3)
                or not np.isfinite(rgb).all()
                or np.any((rgb < 0) | (rgb > 1))
            ):
                raise ValueError(f"{name}: expected a linear RGB triple per vertex")
            self.prototypes[name]["colors"] = rgb.tolist()

    def place(self, name, position, scale=1.0, yaw=0.0, phase=0.0):
        rows = self.rows[name]
        rows.extend((*position, scale, yaw, phase, len(rows) // 8, 0))

    def compile(self, root, cell):
        result = dict(prototypes={}, chunks=[], lookup={})
        for name, values in self.rows.items():
            if not values:
                continue
            key = f"{self.name}/{name}"
            proto = self.prototypes[name]
            result["prototypes"][key] = proto
            rows = np.frombuffer(values, dtype=np.float32).reshape(-1, 8)
            rows[:, :3] += self.node["origin"]
            if not np.isfinite(rows).all() or np.any(rows[:, 3] <= 0):
                raise ValueError(f"invalid instance of {key}")
            cells = np.floor(rows[:, :3] / cell).astype(np.int64)
            order = np.lexsort(cells.T)
            splits = np.flatnonzero(np.any(np.diff(cells[order], axis=0), axis=1)) + 1
            radius = np.linalg.norm(proto["vertices"], axis=1).max()
            offsets = np.empty(len(rows), dtype="<u4")
            begin = len(result["chunks"])
            for group in np.split(order, splits):
                for start in range(0, len(group), 8192):
                    subset = rows[group[start : start + 8192]]
                    data = subset.astype("<f4", copy=False).tobytes()
                    pin = _block(root, data)
                    file = f"cells/{pin}.bin"
                    offsets[group[start : start + 8192]] = len(result["chunks"]) - begin
                    extent = radius * subset[:, 3:4]
                    result["chunks"].append(
                        dict(
                            file=file,
                            sha256=pin,
                            count=len(subset),
                            prototype=key,
                            cell=cells[group[0]].tolist(),
                            min=(subset[:, :3] - extent).min(axis=0).tolist(),
                            max=(subset[:, :3] + extent).max(axis=0).tolist(),
                        )
                    )
            if len(result["chunks"]) - begin > 1:
                pages = [
                    _block(root, offsets[i : i + PAGE_SIZE].tobytes())
                    for i in range(0, len(rows), PAGE_SIZE)
                ]
                result["lookup"][key] = dict(count=len(rows), pages=pages)
        if not result["chunks"]:
            raise ValueError(f"{self.name}: no instances")
        return result


def _solid(builder, spec, source):
    program = sculta.executable()
    if not program:
        raise ValueError("solid.sculta requires Sculta")
    with TemporaryDirectory() as work:
        obj = Path(work) / "solid.obj"
        report = sculta.evaluate(program, source, obj)
        check_solids(report)
        vertices, faces = [], []
        for line in obj.read_text().splitlines():
            if line.startswith("v "):
                vertices.append([float(x) for x in line.split()[1:]])
            elif line.startswith("f "):
                faces.append([int(x.split("/")[0]) - 1 for x in line.split()[1:]])
    if not np.allclose(np.ptp(vertices, axis=0), spec.size_m, atol=spec.tolerance_m, rtol=0):
        raise ValueError("Sculta dimensions outside tolerance")
    builder.mesh("solid", vertices, faces, spec.color, roughness=spec.roughness, metal=spec.metal)
    for position in spec.positions_m:
        builder.place("solid", position)


def _body(builder, spec):
    mesh = Mesh()
    mesh.box([0, 0, 0], spec.size_m)
    motion = None
    if spec.floor_m is not None and spec.mode == "proxy":
        floor = spec.floor_m + spec.size_m[2] / 2
        motion = dict(kind="gravity", amplitude=floor, speed=0, period=1)
        builder.node["floor"] = floor
    mesh.register(builder, "body", spec.color, motion=motion)
    builder.place("body", [0, 0, 0])


def _weather(prototypes, spec):
    # Exposure changes the finish once, without mutating the underlying material cache.
    wet = spec.moisture
    age = 1 - math.exp(-spec.exposure_years / 80)
    for key, p in prototypes.items():
        if key.split("/")[0] != spec.target or p["emission"] or p["transmission"]:
            continue
        stain = [0.27, 0.075, 0.026] if p["metal"] > 0.4 else [0.049, 0.11, 0.028]
        amount = wet * age * (0.25 + 0.40 * int(fingerprint(key)[:4], 16) / 65535)
        p["color"] = [
            c * (1 - 0.32 * wet) * (1 - amount) + s * amount
            for c, s in zip(p["color"], stain, strict=True)
        ]
        p["roughness"] = max(0.05, p["roughness"] * (1 - 0.70 * wet))
        p["metal"] *= 1 - amount


def _check_chunks(root, data):
    for info in data.get("lookup", {}).values():
        for i, pin in enumerate(info["pages"]):
            read_block(root, pin, 4 * min(PAGE_SIZE, info["count"] - i * PAGE_SIZE))
    seen = set()
    for chunk in data["chunks"]:
        pin = chunk["sha256"]
        file = chunk["file"]
        path = root / file
        if (
            file != f"cells/{pin}.bin"
            or path.resolve().parent != root.resolve() / "cells"
            or path.is_symlink()
            or path.stat().st_size != 32 * chunk["count"]
            or (pin not in seen and sha256(path) != pin)
        ):
            raise ValueError(f"changed or invalid instance cell {file}")
        seen.add(pin)


def load(root, *, verify_cells=True):
    data = read_json(root / "manifest.json")
    pin = data.pop("revision")
    if data["version"] != "astrally.compiled/2" or fingerprint(data) != pin:
        raise ValueError("changed compiled world; regenerate from the editable recipe")
    data["revision"] = pin
    if verify_cells:
        _check_chunks(root, data)
    check_approval(root, data)
    return data


def _query_cache(world):
    # Avoid parsing the mesh payload for every observation. Only wave queries
    # need a local vertex, for their sample of the moving surface.
    fields = ("revision", "duration", "cameras", "environment", "sounds", "lookup", "chunks")
    data = {k: world[k] for k in fields}
    if "archive" in world:
        for k in ("recipe", "archive", "art"):
            if k in world:
                data[k] = world[k]
    data["prototypes"] = {}
    for key, p in world["prototypes"].items():
        row = {k: v for k, v in p.items() if k not in ("vertices", "colors", "faces", "lod")}
        if (p["motion"] or {}).get("kind") == "wave":
            row["vertices"] = p["vertices"][:1]
        data["prototypes"][key] = row
    return data


def load_query(root):
    """Use the compact view only when the canonical manifest and index both match."""
    path = root / "query.json"
    if path.is_file() and not path.is_symlink():
        try:
            index = read_json(path)
            if index.pop("digest") == fingerprint(index) and index["manifest_sha256"] == sha256(
                root / "manifest.json"
            ):
                check_approval(root, index["state"])
                return index["state"]
        except (KeyError, TypeError, ValueError, OSError):
            pass
    # Legacy, interrupted publication or stale index. Never update from a read.
    return load(root, verify_cells=False)


def check_approval(root, data):
    if "archive" not in data:
        return
    spec = WorldV2.model_validate(data["recipe"])
    archive = root / "inputs" / fingerprint(data["recipe"])
    if archive.resolve() != root.resolve() / "inputs" / fingerprint(data["recipe"]):
        raise ValueError("linked input archive")
    for g in spec.generators.values():
        if isinstance(g, (Solid, profiles.Packet)):
            g.source.resolve(archive)
    if spec.board and _art(spec, archive)[1] != data["art"]:
        raise ValueError("changed artwork or GO record")


def _cached(root, key):
    path = root / "cache" / f"{key}.json"
    if not path.exists():
        return None
    try:
        data = read_json(path)
        if data.pop("digest") != fingerprint(data) or data["key"] != key:
            return None
        _check_chunks(root, data)
        return data
    except (ValueError, KeyError, OSError, TypeError):
        return None


def _art(world, root):
    from astrally.harness.runner import Go
    from astrally.production import board

    design = board.checked(world.board.resolve(root))
    board.require_character_art(design.board)
    go = Go.model_validate(read_json(world.go.resolve(root)))
    if (
        go.board_sha256 != design.digest
        or not go.user.strip()
        or go.user.strip().casefold() == "astra"
    ):
        raise ValueError("GO must be from the user and pin the exact board digest")
    shots = {panel.id for panel in design.board.panels if panel.role == "shot"}
    if missing := shots.difference(world.cameras):
        raise ValueError(f"missing cameras for board shots: {sorted(missing)}")
    return design, dict(board_sha256=design.digest, user_go=go.model_dump(), shots=sorted(shots))


def copy_assets(source, root, target):
    """Archive only validated recipe dependencies, preserving nested relative paths."""
    world = WorldV2.model_validate(source)

    def copy(asset, base):
        path = asset.resolve(base)
        dest = target / path.relative_to(root)
        if dest.is_symlink() or not dest.resolve().is_relative_to(target.resolve()):
            raise ValueError("asset escapes revision directory")
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(path.read_bytes())
        if sha256(dest) != asset.sha256:
            raise ValueError(f"changed input while archiving {asset.file}")
        return path

    for spec in world.generators.values():
        if isinstance(spec, (Solid, profiles.Packet)):
            copy(spec.source, root)
    if world.board:
        design, _ = _art(world, root)
        base = copy(world.board, root).parent
        copy(world.go, root)
        for panel in design.board.panels:
            copy(panel.image, base)
        if reviews := getattr(design.board, "character_art", None):
            from astrally.production.art import dependencies

            for ref in reviews.values():
                for asset, folder in dependencies(ref, base):
                    copy(asset, folder)
        if quality := getattr(design.board, "quality", None):
            from astrally.production.quality import Plan

            path = copy(quality, base)
            plan = Plan.model_validate(read_json(path))
            for ref in plan.panels.values():
                for mask in (ref.silhouette, ref.body, ref.costume):
                    if mask:
                        copy(mask, path.parent)


def build(path: Path, root: Path | None = None, *, detail=True):
    source = read_json(path)
    world = WorldV2.model_validate(source)
    art = _art(world, path.parent)[1] if world.board else None
    specs = world.generators
    nodes = {}
    prototypes = {}
    chunks = []
    lookup = {}
    reused = []
    rebuilt = []
    order = list(world.order())
    package = Path(__file__).parent
    code = fingerprint(
        {
            p.name: sha256(p)
            for p in package.glob("*.py")
            if p.stem not in ("explore", "render", "blender_procedural", "cli", "audio", "inspect")
        }
    )
    if root:
        for folder in ("cache", "cells", "revisions", "inputs"):
            if (root / folder).is_symlink():
                raise ValueError("expected local build directories")
        if (root / "manifest.json").exists() and read_json(root / "manifest.json").get(
            "version"
        ) != "astrally.compiled/2":
            raise ValueError("unrelated manifest in destination")
    for name in order:
        spec = specs[name]
        if isinstance(spec, Weather):
            _weather(prototypes, spec)
            continue
        parent = nodes.get(spec.parent, {})
        if "floor" in parent or parent.get("mode") == "dynamic":
            raise ValueError("dynamic bodies cannot parent scene nodes")
        node = nodes[name] = dict(
            parent=spec.parent, type=spec.type, hidden=getattr(spec, "hidden", False)
        )
        for prop, v in (("origin", spec.origin), ("velocity", spec.velocity_m_s)):
            node[prop] = (np.array(v) + parent.get(prop, 0)).tolist()
        if isinstance(spec, Body):
            node["size"] = spec.size_m
            if spec.mode != "proxy":
                node["mode"] = spec.mode
                if spec.mode == "static" and any(node["velocity"]):
                    raise ValueError(f"{name}: static bodies must be stationary")
            if spec.floor_m is not None:
                node["floor"] = spec.floor_m + spec.size_m[2] / 2
        solid = None
        engine = None
        packet = None
        if isinstance(spec, profiles.Packet):
            from astrally.harness.runner import _mesh

            source_path = spec.source.resolve(path.parent)
            _mesh(source_path)
            packet = read_json(source_path)
            if "optics_rgba" in packet or "uv" in packet:
                raise ValueError("keep UV and optical packets in the authored material workflow")
            if "colors_srgb" in packet and ("color" in spec.model_fields_set or spec.emission):
                raise ValueError("the mesh already supplies vertex pigments")
            spec.source.resolve(path.parent)
        if isinstance(spec, Solid):
            solid = spec.source.resolve(path.parent).read_bytes()
            if hashlib.sha256(solid).hexdigest() != spec.source.sha256:
                raise ValueError("changed Sculta input")
            if root and sculta.executable():
                engine = sha256(Path(sculta.executable()))
        if not root:
            continue
        key = fingerprint(
            [code, engine, name, world.seed, world.chunk_m, detail, node, spec.model_dump()]
        )
        item = _cached(root, key)
        if item is None:
            builder = Builder(name, node, world.seed, detail)
            if isinstance(spec, Solid):
                _solid(builder, spec, solid)
            elif isinstance(spec, Body):
                _body(builder, spec)
            elif isinstance(spec, profiles.Object):
                profiles.generate(builder, spec, packet)
            else:
                generators.generate(builder, spec)
            item = builder.compile(root, world.chunk_m)
            item["key"] = key
            _json(root / "cache" / f"{key}.json", dict(item, digest=fingerprint(item)))
            rebuilt.append(name)
        else:
            reused.append(name)
        prototypes.update(item["prototypes"])
        chunks.extend(item["chunks"])
        lookup.update(item["lookup"])
    report = dict(version=world.version, order=order, detail=detail, nodes=nodes, release=False)
    if art:
        report["art"] = art
    if not root:
        return report
    env = world.environment.model_dump()
    env["sun"] = (np.array(env["sun"]) / math.hypot(*env["sun"])).tolist()
    data = dict(
        version="astrally.compiled/2",
        recipe=source,
        implementation=code,
        detail=detail,
        nodes=nodes,
        prototypes=prototypes,
        chunks=chunks,
        lookup=lookup,
        duration=world.duration,
        environment=env,
        cameras={k: v.model_dump() for k, v in world.cameras.items()},
        sounds=[s.model_dump() for s in world.sounds],
    )
    if art:
        data["art"] = art
    if art or any(isinstance(g, (Solid, profiles.Packet)) for g in specs.values()):
        data["archive"] = "inputs/" + fingerprint(source)
        archive = root / data["archive"]
        if archive.is_symlink():
            raise ValueError("linked input archive")
        copy_assets(source, path.parent, archive)
        check_approval(root, data)
    # Attach trajectories only after reading geometry caches. Changing any collider
    # may alter all trajectories, even when the other geometry is reused.
    if any("mode" in node for node in nodes.values()):
        data["physics"] = dynamics.solve(nodes, specs, world.duration)
        for name, node in nodes.items():
            if "track" in node:
                prototypes[f"{name}/body"]["motion"] = dict(kind="rigid", track=node["track"])
    # Time contact on the exact impulse, independent of the fps used later.
    cues = []
    for sound in data["sounds"]:
        if sound["kind"] != "impact":
            cues.append(sound)
            continue
        for event in data["physics"]["contacts"]:
            if (
                sound["source"] in (event["node"], event.get("other"))
                and event["time"] >= sound["start"]
                and event["impulse_ns"] > 0.0001
            ):
                level = sound["gain"] * min(1, math.sqrt(event["impulse_ns"]))
                cues.append(dict(sound, start=event["time"], gain=level))
    data["sounds"] = cues
    data["revision"] = fingerprint(data)
    _json(root / "revisions" / f"{data['revision']}.json", data)
    manifest = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    index = dict(manifest_sha256=hashlib.sha256(manifest).hexdigest(), state=_query_cache(data))
    _json(root / "query.json", dict(index, digest=fingerprint(index)))
    _save(root / "manifest.json", manifest)
    return dict(
        **report,
        revision=data["revision"],
        root=str(root),
        reused=reused,
        rebuilt=rebuilt,
        prototypes=len(prototypes),
        chunks=len(chunks),
        instances=sum(c["count"] for c in chunks),
    )
