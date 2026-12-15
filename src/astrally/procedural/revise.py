"""Render, diagnose and revise a World v2 recipe. Technical checks only."""

from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path
from tempfile import mkdtemp

import numpy as np
from PIL import Image

from astrally.harness.contracts import Camera
from astrally.harness.runner import locked
from astrally.movie.project import fingerprint, read_json, sha256
from astrally.repair_policy import RECONSTRUCTION_REQUIRED, REPAIR_MISSES, reconstruction_brief

from .compiler import _json, build, copy_assets, load
from .observe import simulate
from .render import render
from .runtime import sample, wave
from .schema import WorldV2
from .schooling import swim


def register(ops, main):
    p = ops.add_parser("revise", help="Diagnose and revise technical views of a World v2 recipe")
    p.set_defaults(func=main, procedural=True)
    p.add_argument("world", type=Path, help="Recipe JSON")
    p.add_argument("--out", "-o", required=True, type=Path, help="Fresh or matching run directory")
    p.add_argument("--backend", choices=["cycles-metal", "cycles-cpu"], default="cycles-metal")
    p.add_argument("--width", type=int, default=320)
    p.add_argument("--height", type=int, default=180)
    p.add_argument("--samples", type=int, default=4)
    p.add_argument("--times", nargs="+", type=float, help="Increasing seconds, at least two")
    p.add_argument("--move-occluder", help="Allow lateral movement of this blocking leaf generator")


def _right(direction):
    right = np.cross(direction, [0, 0, 1])
    norm = np.linalg.norm(right)
    return right / norm if norm > 1e-8 else np.array([1.0, 0, 0])


def _plan(spec, args):
    times = args.times or [0, spec.duration / 2, spec.duration]
    mids = [(a + b) / 2 for a, b in zip(times[:-1], times[1:], strict=True)]
    if (
        not mids
        or not all(0 <= t <= spec.duration for t in times)
        or any(not a < m < b for a, m, b in zip(times[:-1], mids, times[1:], strict=True))
    ):
        raise ValueError("expected at least two increasing times inside the world")
    name = args.move_occluder
    if name is not None and (
        not hasattr(spec.generators.get(name), "origin")
        or any(getattr(g, "parent", None) == name for g in spec.generators.values())
    ):
        raise ValueError("expected a placed leaf generator for --move-occluder")
    jobs = []
    for camera in sorted(spec.cameras):
        for group, seconds in [("fit", times), ("holdout", mids)]:
            for i, t in enumerate(seconds):
                jobs.append(dict(name=f"{group}-{camera}-{i}", camera=camera, time=t))
    override = None
    if len(spec.cameras) == 1:
        # A lateral probe is validation only. It never enters the editable recipe.
        cam = next(iter(spec.cameras.values()))
        delta = np.subtract(cam.target, cam.position)
        shift = _right(delta) * np.linalg.norm(delta) * 0.12
        override = cam.model_dump()
        for key in ("position", "position_end"):
            if override[key]:
                override[key] = (override[key] + shift).tolist()
        Camera.model_validate(override)
        for i, t in enumerate(mids):
            jobs.append(dict(name=f"holdout-probe-{i}-side", camera="__view", time=t))
    return dict(
        jobs=jobs,
        override=override,
        backend=args.backend,
        width=args.width,
        height=args.height,
        samples=args.samples,
        shutter=0,
        subsamples=1,
        fps=24,
    )


# Guardrails for display-referred 8-bit diagnostic captures. Deliberately
# stylized high/low key frames can require a human review of these warnings.
LIMITS = dict(mean_min=24, mean_max=230, clip_fraction=0.15, p95_minus_p05=18, sightline=0.80)


def _measure(path):
    with Image.open(path) as image:
        y = np.asarray(image.convert("L"))
    lo, hi = np.percentile(y, [5, 95])
    stats = dict(
        mean=float(y.mean()),
        contrast=float(hi - lo),
        black=float((y <= 2).mean()),
        white=float((y >= 253).mean()),
    )
    errors = dict(
        dark=LIMITS["mean_min"] - stats["mean"],
        bright=stats["mean"] - LIMITS["mean_max"],
        crushed=stats["black"] - LIMITS["clip_fraction"],
        clipped=stats["white"] - LIMITS["clip_fraction"],
        flat=LIMITS["p95_minus_p05"] - stats["contrast"],
    )
    return stats, {k: v for k, v in errors.items() if v > 0}


def _intersect(triangles, origin, direction, limit):
    """Two-sided ray test in the prototype's coordinates with distances in metres."""
    a, b, c = triangles.transpose(1, 0, 2)
    ab, ac = b - a, c - a
    cross = np.cross(direction, ac)
    det = (ab * cross).sum(axis=1)
    inv = np.divide(1, det, out=np.zeros_like(det), where=abs(det) > 1e-12)
    offset = origin - a
    u = (offset * cross).sum(axis=1) * inv
    q = np.cross(offset, ab)
    v = (q @ direction) * inv
    t = (q * ac).sum(axis=1) * inv
    hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= 0.01)
    return float(t[hit].min(initial=limit))


def _blocker(root, world, frame):
    """Closest opaque centre-ray hit before the target region, including moving instances."""
    eye = np.asarray(frame["position"], float)
    delta = frame["target"] - eye
    distance = np.linalg.norm(delta)
    direction = delta / distance
    limit = distance * LIMITS["sightline"]
    result = None
    meshes = {}
    for chunk in world["chunks"]:
        key = chunk["prototype"]
        proto = world["prototypes"][key]
        if proto["hidden"] or proto["transmission"]:
            continue
        if key not in meshes:
            verts = np.asarray(proto["vertices"], float)
            if (proto["motion"] or {}).get("beat_hz"):
                verts = swim(verts, proto["motion"], frame["time"])
            elif (proto["motion"] or {}).get("kind") == "wave":
                verts = wave(verts, proto["motion"], frame["time"])
            meshes[key] = (verts[proto["faces"]], np.linalg.norm(verts, axis=1).max())
        triangles, radius = meshes[key]
        rows = np.fromfile(root / chunk["file"], dtype="<f4").reshape(-1, 8)
        state = sample(rows, proto, world["environment"], frame["time"])
        rel = state[:, :3] - eye
        nearest = np.clip(rel @ direction, 0, limit)
        near = np.linalg.norm(rel - nearest[:, None] * direction, axis=1) <= radius * state[:, 3]
        for row in state[near]:
            scale, yaw, _, index, _ = row[3:]
            c, s = math.cos(yaw), math.sin(yaw)
            inverse = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) / scale
            hit = _intersect(triangles, inverse @ (eye - row[:3]), inverse @ direction, limit)
            if hit < limit:
                limit = hit
                result = dict(
                    instance=f"{key}/{int(index)}",
                    depth_m=hit,
                    target_m=float(distance),
                    lateral_m=(_right(direction) * radius * scale * 1.2).tolist(),
                )
    return result


def _assess(root, folder, world, plan):
    audit = simulate(world)
    take = render(root, folder / "take", **plan)
    if take["revision"] != world["revision"]:
        raise ValueError("renderer used a different world revision")
    failures = {f"physics/{name}": 1 for name in audit["defects"]}
    frames = []
    for job, row in zip(plan["jobs"], take["frames"], strict=True):
        if any(row[k] != value for k, value in job.items()):
            raise ValueError("rendered frame differs from requested view or time")
        path = folder / "take" / (job["name"] + ".png")
        if sha256(path) != row["sha256"]:
            raise ValueError("changed diagnostic capture")
        stats, errors = _measure(path)
        blocker = _blocker(root, world, row)
        if blocker:
            errors["blocked"] = LIMITS["sightline"] - blocker["depth_m"] / blocker["target_m"]
        failures.update({job["name"] + "/" + k: v for k, v in errors.items()})
        frames.append(dict(**job, stats=stats, errors=errors, blocker=blocker))
    return dict(
        frames=frames,
        failures=failures,
        audit=audit,
        render=take,
        scene_sha256=sha256(folder / "take/world.blend"),
    )


def _edits(spec, frames, movable):
    """Only diagnosis frames drive proposals. Holdouts can veto but never tune them."""
    fit = [f for f in frames if f["name"].startswith("fit-") and f["errors"]]
    for frame in fit:
        hit = frame["blocker"]
        if hit and hit["instance"].split("/")[0] == movable:
            origin = spec.generators[movable].origin
            for scale in (1, -1, 2):
                new = np.asarray(origin) + scale * np.asarray(hit["lateral_m"])
                yield "visibility", ["generators", movable, "origin"], origin, new.tolist()
            break

    env = spec.environment
    for frame in fit:
        if frame["blocker"]:
            # A near surface can fill the frame and mimic an exposure failure.
            continue
        errors = frame["errors"]
        if "dark" in errors or "bright" in errors:
            # Estimate the stops to recover the midtones, preserving light direction.
            mean = frame["stats"]["mean"]
            stops = 2.2 * math.log2(112 / max(1, mean))
        elif "clipped" in errors or "crushed" in errors:
            stops = -1 if "clipped" in errors else 1
        elif "flat" in errors:
            for scale in (0.4, 0.1, 0):
                yield "lighting", ["environment", "fog"], env.fog, env.fog * scale
            stronger = {"neutral": ("medium", "high"), "medium": ("high",), "high": ()}
            for contrast in stronger[env.contrast]:
                yield "lighting", ["environment", "contrast"], env.contrast, contrast
            for factor in (2, 4, 8):
                power = min(200, max(env.power, 1) * factor)
                yield "lighting", ["environment", "power"], env.power, power
            continue
        else:
            continue
        if stops > 0 and not any(env.sky):
            for level in (0.18, 0.45, 0.8):
                yield "lighting", ["environment", "sky"], env.sky, [level] * 3
        for scale in (1, 0.5, 0.25, 1.5):
            adjusted = float(np.clip(env.exposure + scale * stops, -8, 8))
            yield "lighting", ["environment", "exposure"], env.exposure, adjusted
        # The available exposure range can be exhausted, especially in night scenes.
        for gain in (2, 4, 8):
            change = gain if stops > 0 else 1 / gain
            sky = [min(1.0, c * change) for c in env.sky]
            yield "lighting", ["environment", "sky"], env.sky, sky


def _proposal(source, frames, movable, seen):
    for issue, path, before, after in _edits(WorldV2.model_validate(source), frames, movable):
        if before == after:
            continue
        candidate = deepcopy(source)
        node = candidate
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = after
        if fingerprint(candidate) not in seen:
            return candidate, dict(issue=issue, path=path, before=before, after=after)
    return None, None


def _snapshot(path, source, folder):
    # Each archived recipe remains independently compilable, including local solids.
    copy_assets(source, path.parent, folder)
    recipe = folder / path.name
    _json(recipe, source)
    return recipe


def _accept(previous, current):
    if previous is None:
        return "baseline"
    if any(v > previous.get(k, 0) for k, v in current.items()):
        return "regression"
    return "improved" if previous != current else "unchanged"


def _resume(out, request):
    journal = out / "journal.json"
    if not journal.exists():
        if any(p.name != "lock" for p in out.iterdir()):
            raise ValueError("expected a fresh run directory or matching journal")
        state = dict(request=request, attempts=[], misses=dict(lighting=0, visibility=0))
        _json(journal, dict(state, digest=fingerprint(state)))
        return state, None
    state = read_json(journal)
    if state.pop("digest") != fingerprint(state) or state["request"] != request:
        raise ValueError("changed revision journal, recipe, renderer or observation plan")
    best = None
    for entry in state["attempts"]:
        folder = out / entry["folder"]
        record = folder / "assessment.json"
        if sha256(record) != entry["assessment_sha256"]:
            raise ValueError("changed revision assessment")
        report = read_json(record)
        recipe = folder / "recipe" / request["recipe_name"]
        if sha256(recipe) != entry["recipe_sha256"]:
            raise ValueError("changed archived recipe")
        build(recipe)  # Revalidate every archived dependency, including artwork.
        take = folder / "take"
        if sha256(take / "world.blend") != report["scene_sha256"] or any(
            sha256(take / (r["name"] + ".png")) != r["sha256"] for r in report["render"]["frames"]
        ):
            raise ValueError("changed revision evidence")
        if entry["accepted"]:
            best = report
    return state, best


def _run(out, path, source, state, best):
    request = state["request"]
    history = state["attempts"]
    root = out / "build"
    while max(state["misses"].values()) < REPAIR_MISSES:
        if best is None:
            candidate, edit = source, None
        else:
            if not best["failures"] or best["audit"]["defects"]:
                break
            current = read_json(out / state["selected"] / "recipe" / path.name)
            candidate, edit = _proposal(
                current, best["frames"], request["movable"], {e["source"] for e in history}
            )
            if not edit:
                break
        # A killed render leaves its own incomplete directory. Only fully verified
        # attempts enter the atomic journal and affect the miss counter.
        folder = Path(mkdtemp(prefix=f"attempt-{len(history):03d}-", dir=out))
        recipe = _snapshot(path, candidate, folder / "recipe")
        result = build(recipe, root)
        world = load(root)
        report = _assess(root, folder, world, request["plan"])
        report.update(compilation=result, release=False, visual_review="pending")
        record = folder / "assessment.json"
        _json(record, report)
        decision = _accept(best["failures"] if best else None, report["failures"])
        accepted = decision in {"baseline", "improved"}
        if accepted:
            best = report
            state["selected"] = folder.name
        if edit:
            issue = edit["issue"]
            unresolved = any(
                k.endswith("/blocked") == (issue == "visibility") for k in best["failures"]
            )
            state["misses"][issue] = state["misses"][issue] + 1 if unresolved else 0
        history.append(
            dict(
                revision=world["revision"],
                source=fingerprint(candidate),
                edit=edit,
                folder=folder.name,
                recipe_sha256=sha256(recipe),
                assessment_sha256=sha256(record),
                decision=decision,
                accepted=accepted,
                failures=report["failures"],
                misses=state["misses"].copy(),
            )
        )
        _json(out / "journal.json", dict(state, digest=fingerprint(state)))

    # Keep the shared build usable even when the most recent trial was rejected.
    revision = best["compilation"]["revision"]
    archived = read_json(root / "revisions" / f"{revision}.json")
    if archived.pop("revision") != revision or fingerprint(archived) != revision:
        raise ValueError("changed compiled revision")
    _json(root / "manifest.json", dict(archived, revision=revision))
    load(root)
    selected = out / state["selected"]
    recipe = selected / "recipe" / path.name
    status = "needs_review" if best["failures"] else "checks_passed"
    if max(state["misses"].values()) >= REPAIR_MISSES:
        status = RECONSTRUCTION_REQUIRED
        brief = reconstruction_brief(
            "Restore visibility, exposure and contrast across all views without losing passes",
            recipe=str(recipe),
            revision=revision,
            plan=request["plan"],
            limits=LIMITS,
            observations=best["frames"],
            physics=best["audit"]["defects"],
        )
        _json(out / "reconstruction.json", brief)
    summary = dict(
        status=status,
        release=False,
        visual_review="pending",
        revision=revision,
        recipe=str(recipe),
        build=str(root),
        assessment=str(selected / "assessment.json"),
        journal=str(out / "journal.json"),
        attempts=len(history),
        misses=state["misses"],
        failures=best["failures"],
        frames=best["frames"],
        limits=LIMITS,
    )
    if status == RECONSTRUCTION_REQUIRED:
        summary["reconstruction"] = str(out / "reconstruction.json")
    _json(out / "report.json", summary)
    return summary


def command(args):
    path = args.world.resolve(strict=True)
    build(path)
    source = read_json(path)
    spec = WorldV2.model_validate(source)
    request = dict(
        recipe_name=path.name,
        source=fingerprint(source),
        plan=_plan(spec, args),
        movable=args.move_occluder,
        limits=LIMITS,
        code={p.name: sha256(p) for p in Path(__file__).parent.glob("*.py")},
    )
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with locked(out):
        state, best = _resume(out, request)
        root = out / "build"
        if root.is_symlink():
            raise ValueError("expected a local build directory")
        with locked(root):
            return _run(out, path, source, state, best)
