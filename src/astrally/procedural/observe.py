"""Scene queries, fixed-step proxy contact audits and camera-independent repair."""

from __future__ import annotations

import math
from itertools import combinations
from pathlib import Path

import numpy as np

from astrally.direct.timeline import PHYSICS_HZ
from astrally.harness.motion import camera_sample
from astrally.harness.runner import write
from astrally.movie.project import read_json
from astrally.repair_policy import REPAIR_MISSES, reconstruction_brief

from .compiler import _save, build, copy_assets, load
from .runtime import rigid_state, sample, sunlight, velocity, wave
from .spatial import instance, may_contain, read_cell


def pose(world, camera, t):
    if not 0 <= t <= world["duration"]:
        raise ValueError("time outside world")
    return camera_sample(world["cameras"][camera], 0, 2, t / world["duration"])


def node_at(node, t):
    if "track" in node:
        return np.asarray(rigid_state(node["track"], t)[0])
    xyz = np.asarray(node["origin"]) + np.asarray(node["velocity"]) * t
    if "floor" in node:
        xyz[2] = max(node["floor"], xyz[2] - 4.905 * t * t)
    return xyz


def query(root, world, t, camera, *, limit=20, object_id=None, near=None, radius=10):
    view = pose(world, camera, t)
    if (
        not 1 <= limit <= 10000
        or not 0 < radius <= 100000
        or (near is not None and (np.shape(near) != (3,) or not np.isfinite(near).all()))
    ):
        raise ValueError("invalid query limit, point or radius")
    env = world["environment"]
    result = []
    point = np.asarray(near, dtype=float) if near is not None else None

    def candidates():
        if object_id:
            p, rows = instance(root, world, object_id)
            yield object_id.rsplit("/", 1)[0], p, rows
            return
        for chunk in world["chunks"]:
            key = chunk["prototype"]
            p = world["prototypes"][key]
            if point is not None and not may_contain(chunk, p, env, t, point, radius):
                continue
            yield key, p, read_cell(root, chunk)

    for key, p, rows in candidates():
        state = sample(rows, p, env, t)
        ids = np.arange(len(rows))
        if point is not None:
            ids = ids[np.linalg.norm(state[:, :3] - point, axis=1) <= radius]
        ids = ids[: limit - len(result)]
        for i, v in zip(ids, velocity(rows[ids], p, env, t), strict=True):
            item = state[i]
            record = dict(
                id=f"{key}/{int(item[6])}",
                position=item[:3].tolist(),
                scale=float(item[3]),
                yaw=float(item[4]),
                velocity=v.tolist(),
                hidden=p["hidden"],
                material={
                    k: p[k] for k in ("color", "metal", "transmission", "emission", "roughness")
                },
            )
            if (p["motion"] or {}).get("kind") == "wave":
                surface = wave(p["vertices"][:1], p["motion"], t)[0]
                record["surface_vertex"] = (surface * item[3] + item[:3]).tolist()
            result.append(record)
        if len(result) == limit:
            break
    if object_id and not result:
        raise ValueError(f"object not found: {object_id}")
    return dict(
        revision=world["revision"],
        time=t,
        camera=view,
        sun=sunlight(env, t),
        wind=env["wind"],
        objects=result,
        sounds=[s for s in world["sounds"] if s["start"] <= t < s["start"] + s["seconds"]],
    )


def sample_count(duration, rate):
    """Count half-open samples without a duplicate endpoint from float rounding."""
    product = duration * rate
    nearest = round(product)
    return nearest if abs(product - nearest) <= 2 * math.ulp(product) else math.ceil(product)


def simulate(world, hz=PHYSICS_HZ):
    """Audit proxies at the requested cadence and replay the baked solver contacts."""
    if not 1 <= hz <= 1920:
        raise ValueError("expected 1 to 1920 Hz")
    bodies = {k: v for k, v in world["nodes"].items() if "size" in v}
    duration = world["duration"]
    steps = sample_count(duration, hz)
    if len(bodies) ** 2 * steps > 20_000_000:
        raise ValueError("split the proxy audit into smaller worlds")
    physics = world.get("physics", {})
    events = list(physics.get("contacts", []))
    issues = dict(physics.get("defects", {}))
    end = {}
    # Process all ticks of each body together (closed form of velocity Verlet
    # with constant acceleration, clamped to a perfectly inelastic plane).
    ticks = np.minimum(np.arange(steps + 1) / hz, duration)
    tracks = {}
    for key, b in bodies.items():
        if "track" in b:
            tracks[key] = np.array([rigid_state(b["track"], t)[0] for t in ticks])
            end[key] = tracks[key][-1].tolist()
            continue
        xyz = np.array(b["origin"]) + ticks[:, None] * np.array(b["velocity"])
        if "floor" in b:
            xyz[:, 2] -= 4.905 * ticks * ticks
            floor = b["floor"]
            if xyz[0, 2] < floor - 1e-6:
                issues[key] = dict(kind="below_floor", node=key, depth_m=float(floor - xyz[0, 2]))
            contact = xyz[:, 2] <= floor + 1e-8
            for i in np.flatnonzero(contact & ~np.r_[False, contact[:-1]]):
                events.append(dict(node=key, kind="floor", time=float(ticks[i])))
            xyz[:, 2] = np.maximum(xyz[:, 2], floor)
        tracks[key] = xyz
        end[key] = xyz[-1].tolist()
    for a, b in combinations(bodies, 2):
        modes = (bodies[a].get("mode"), bodies[b].get("mode"))
        if all(modes) and "dynamic" in modes:
            # A chord sampled at the audit rate can miss an entire bounce.
            # These pairs are already swept and audited inside the solver.
            continue
        reach = (np.array(bodies[a]["size"]) + np.array(bodies[b]["size"])) / 2
        delta = tracks[a] - tracks[b]
        overlap = reach - np.abs(delta)
        depth = overlap.min(axis=1)
        hits = np.flatnonzero(depth >= -1e-6)
        first = ticks[hits[0]] if hits.size else math.inf
        i = depth.argmax()
        peak, when = depth[i], ticks[i]
        # Sweep the relative box between ticks. Even a thin object that clears the
        # entire other body in one step must be reported.
        fast = (depth[1:] <= 0) & (depth[:-1] <= 0)
        moving = np.flatnonzero(fast & np.any(abs(np.diff(delta, axis=0)) > 1e-12, axis=1))
        if moving.size:
            base = delta[moving]
            step = delta[moving + 1] - base
            fixed = abs(step) < 1e-12
            slope = np.where(fixed, 1.0, step)
            u = (-reach - base) / slope
            v = (reach - base) / slope
            lo = np.maximum(0, np.where(fixed, -np.inf, np.minimum(u, v)).max(axis=1))
            hi = np.minimum(1, np.where(fixed, np.inf, np.maximum(u, v)).min(axis=1))
            valid = (lo <= hi) & np.all(~fixed | (abs(base) <= reach), axis=1)
            if valid.any():
                idx = np.flatnonzero(valid)
                dt = ticks[moving + 1] - ticks[moving]
                first = min(first, (ticks[moving] + lo * dt)[idx[0]])
                mid = (lo + hi) / 2
                depths = (reach - np.abs(base + step * mid[:, None])).min(axis=1)
                i = idx[depths[idx].argmax()]
                if depths[i] > peak:
                    peak, when = depths[i], ticks[moving[i]] + mid[i] * dt[i]
        if math.isfinite(first):
            events.append(dict(node=a, other=b, kind="contact", time=float(first)))
        if peak > 1e-5:
            issues[f"{a}/{b}"] = dict(
                kind="overlap", nodes=[a, b], time=float(when), depth_m=float(peak)
            )
    # Matched track and wheel centres must stay registered across the route.
    for key, g in world["nodes"].items():
        if g["type"] != "mechanical.train":
            continue
        parent = g["parent"]
        rail = world["nodes"].get(parent)
        if not rail or rail["type"] != "transport.station":
            continue
        params = world["recipe"]["generators"]
        spec = params[key]
        rail_spec = params[parent]
        if spec.get("gauge_m", 1.435) != rail_spec.get("gauge_m", 1.435):
            issues[key + "/gauge"] = dict(kind="gauge", node=key, target=parent)
        for axis in (0, 2):
            if any(g[k][axis] != rail[k][axis] for k in ["origin", "velocity"]):
                issues[key + "/axis"] = dict(kind="off_rail", node=key)
        half = spec.get("cars", 2) * spec.get("car_length_m", 18) / 2
        distance = max(abs((node_at(g, t) - node_at(rail, t))[1]) for t in (0, duration))
        if half + distance > rail_spec.get("length_m", 60) / 2 + rail_spec.get("approach_m", 0):
            issues[key + "/route"] = dict(kind="track_end", node=key)
    return dict(
        revision=world["revision"],
        physics_hz=hz,
        **({"solver_hz": physics["hz"]} if physics else {}),
        steps=steps,
        contacts=sorted(events, key=lambda e: e["time"]),
        defects=issues,
        end=end,
        coverage="declared box proxies, floor planes and parented trains",
        release=False,
    )


def repair(path: Path, out: Path):
    """Recompile constraints without altering the input or accepting regressions."""
    out.mkdir(parents=True, exist_ok=False)
    source = read_json(path)
    root = out / "build"
    build(path, root)
    before = simulate(load(root))
    write(out / "baseline.json", before)
    history = []
    for i in range(REPAIR_MISSES):
        if not before["defects"]:
            break
        for issue in before["defects"].values():
            if "node" not in issue:
                continue
            g = source["generators"][issue["node"]]
            if issue["kind"] == "below_floor":
                g.setdefault("origin", [0, 0, 0])[2] += issue["depth_m"]
            elif issue["kind"] == "gauge":
                g["gauge_m"] = source["generators"][issue["target"]].get("gauge_m", 1.435)
            elif issue["kind"] == "off_rail":
                for k in ("origin", "velocity_m_s"):
                    g[k] = [0, g.get(k, [0, 0, 0])[1], 0]
        if source == read_json(path):
            break
        attempt = out / f"revision-{i + 1}"
        attempt.mkdir()
        copy_assets(source, path.parent, attempt)
        path = attempt / "world.json"
        write(path, source)
        build(path, root)
        after = simulate(load(root))
        write(attempt / "audit.json", after)
        history.append(str(path))
        old, new = before["defects"], after["defects"]
        if not set(new) < set(old) or any(
            issue.get("depth_m", 0) > old[key].get("depth_m", 0) + 1e-8
            for key, issue in new.items()
        ):
            accepted = root / "revisions" / (before["revision"] + ".json")
            _save(root / "manifest.json", accepted.read_bytes())
            write(
                out / "reconstruction.json",
                reconstruction_brief(
                    "Resolve proxy constraints without regressions",
                    baseline=before["defects"],
                    observed=after["defects"],
                ),
            )
            raise ValueError("repair rejected; see reconstruction.json")
        before = after
    return dict(revisions=history, audit=before, release=False, visual_review="pending")
