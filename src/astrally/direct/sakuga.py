"""Direct character takes from an editable master and a pinned world."""

import hashlib
from bisect import bisect_right
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from PIL import Image

from astrally.movie.project import fingerprint, read_json, sha256

from .backends import save
from .motion import _write
from .parts import Sheet
from .rife import CharacterGuide, _png
from .sakuga_domain import Domain
from .sakuga_render import Renderer
from .sakuga_rig import Master, cage, check_pose, correct, register
from .temporal import Passes
from .timeline import Timeline


def fingerprint_pixels(image):
    """Ignore RGB only at fully transparent samples."""
    return hashlib.sha256(
        image[:, :, 3].tobytes() + image[image[:, :, 3] > 0].tobytes()
    ).hexdigest()


class Pins:
    def __init__(self):
        self.paths = {}

    def check(self, path, digest):
        if (
            path.is_symlink()
            or self.paths.setdefault(path, digest) != digest
            or sha256(path) != digest
        ):
            raise ValueError(f"Changed or linked input: {path}")
        return path

    def verify(self):
        for path, digest in self.paths.items():
            self.check(path, digest)


def _world(folder, master, pins, rate):
    report = read_json(pins.check(folder / "report.json", master.world_sha256))
    if (
        report["version"] != "astrally.world/1"
        or report["frames_sha256"] != fingerprint(report["frames"])
        or report["recipe_fingerprint"] != fingerprint(report["recipe"])
        or report["characters_sha256"] != fingerprint(report["characters"])
    ):
        raise ValueError("Changed world data")
    source = report["recipe"]
    stage = Timeline(source["fps"], 120, source["start"], source["endExclusive"])
    clock = Timeline(stage.source, rate, master.start, master.end)
    if report["clock"] != stage.info() or master.start < stage.start or master.end > stage.end:
        raise ValueError("Expected a covering 120 Hz world")
    if pin := report["edit"].get("original_video"):
        pins.check(Path(pin["file"]), pin["sha256"])
    actor = report["characters"][master.character]
    if surface := actor.get("surface"):
        for kind in ("state", "screen"):
            pins.check(folder / f"{master.character}-{kind}.npy", surface[kind + "_sha256"])
    if [f["tick_120"] for f in report["frames"]] != list(stage.frames):
        raise ValueError("Missing world samples")
    if any(clock.tick(k.frame) not in stage.frames for k in master.drawings):
        raise ValueError("Drawing outside the world")
    return report, clock, {r["tick_120"]: r for r in report["frames"]}


def _textures(root, master, drawing, pins, size, ids):
    folder = root / drawing.parts
    report = read_json(pins.check(folder / "report.json", drawing.sha256))
    recipe = Sheet.model_validate(report["recipe"])
    guide_path = root / recipe.guide
    guide = CharacterGuide.model_validate(read_json(pins.check(guide_path, report["guide_sha256"])))
    matches = [k for k in guide.ideals if k.frame == drawing.frame]
    if (
        len(matches) != 1
        or matches[0].model_dump() != report["source"]
        or guide.character != master.character
        or report["character"] != master.character
        or recipe.frame != drawing.frame
        or report["size"] != size
    ):
        raise ValueError("Drawing identity, size or approval mismatch")
    key = matches[0]
    source = _png(pins.check(guide_path.parent / key.path, key.sha256), tuple(size))
    layers = report["layers"]
    names = [p.name for p in recipe.parts]
    if (
        names != [item["name"] for item in layers]
        or len(names) != len(set(names))
        or any(p.joint not in master.joints for p in recipe.parts)
    ):
        raise ValueError("Missing, duplicate or unbound layer")
    for name in names:
        ids.setdefault(name, len(ids) + 1)
    groups = master.charts or {"all": names}
    targets = {part: chart for chart, parts in groups.items() for part in parts}
    if len(targets) != sum(map(len, groups.values())) or set(names) - targets.keys():
        raise ValueError("Every part needs one surface chart")
    textures = {
        name: (Image.new("RGBA", tuple(size)), Image.new("I", tuple(size))) for name in groups
    }
    for layer, part in zip(layers, recipe.parts, strict=True):
        if layer["hidden"] and (not part.backing or not master.charts):
            raise ValueError("Hidden pixels require a pinned backing and separate chart")
        if part.backing:
            pins.check(root / part.backing.path, part.backing.sha256)
            if any(targets[n] == targets[part.name] for n in part.behind):
                raise ValueError("Backing and foreground must be separate")
        tile = _png(pins.check(folder / layer["path"], layer["sha256"]), tuple(layer["size"]))
        if tile.mode != "RGBA" or not tile.getbbox():
            raise ValueError("Expected visible RGBA layer")
        atlas, labels = textures[targets[part.name]]
        xy = tuple(layer["xy"])
        atlas.alpha_composite(tile, xy)
        labels.paste(
            ids[part.name],
            (*xy, xy[0] + tile.width, xy[1] + tile.height),
            tile.getchannel("A").point(lambda a: 255 if a else 0),
        )
    return (
        {
            name: (np.asarray(atlas), np.asarray(labels, dtype=np.uint32))
            for name, (atlas, labels) in textures.items()
        },
        source,
        set(names),
        recipe.parts,
    )


def _prepare(master, faces, rows, clock, size, root, pins, renderer):
    from .stroke_tracking import track

    track(master)
    ids = {}
    body = None
    if master.body:
        body = read_json(pins.check(root / master.body.path, master.body.sha256))
        if body.get("character") != master.character or not body.get("parts"):
            raise ValueError("Body identity mismatch")
    keys = []
    rest = rows[clock.tick(master.drawings[0].frame)]
    for drawing in master.drawings:
        tick = clock.tick(drawing.frame)
        row = rows[tick]
        bind, _ = cage(master, row, rest, clock.source)
        textures, source, names, parts = _textures(root, master, drawing, pins, size, ids)
        canvas = renderer.draw(bind, bind, textures)
        # Reopen all charts together. Keep the approved alpha, including subpixel ink.
        a, b = np.asarray(canvas), np.asarray(source)
        if (
            a.shape != b.shape
            or not np.array_equal(a[:, :, 3], b[:, :, 3])
            or not np.array_equal(a[b[:, :, 3] > 0], b[b[:, :, 3] > 0])
        ):
            raise ValueError(f"Bind projection changes original frame {drawing.frame}")
        basis = {}
        for name, points in drawing.contours.items():
            part = master.strokes[name].part
            if part not in names:
                raise ValueError(f"Missing stroke owner {part}")
            chart = next((c for c, parts in master.charts.items() if part in parts), "all")
            basis[name] = register(points, bind, renderer.groups[chart])
        domain = None
        if master.material_pitch:
            domain = Domain(
                a,
                master.material_pitch,
                bind,
                [i for i, n in enumerate(master.joints) if n not in master.fixed],
                drawing.contours,
            )
            if body:
                domain.bind_body(
                    master.body, body, textures["all"][1], ids, row["camera"]["focal_px"]
                )
            domain.attach(master, textures["all"][1], ids, bind)
        derived, repairs = textures, 0
        if body and master.limbs:
            derived, repairs = domain.backing(master, textures, ids)
        keys.append(
            SimpleNamespace(
                domain=domain,
                derived=derived,
                repairs=repairs,
                parts=parts,
                pixel_pin=fingerprint_pixels(b),
                tick=tick,
                bind=bind,
                textures=textures,
                basis=basis,
                drawing=drawing,
                names=names,
                row=row,
            )
        )
    if body:
        from .sakuga_landmarks import bind as bind_ink

        for key, following in zip(keys[:-1], keys[1:], strict=True):
            controls = np.zeros(len(ids) + 1, dtype=int)
            for part in key.parts:
                controls[ids[part.name]] = master.joints.index(part.joint)
            bind_ink(key.domain, key, following, controls)
            if any(limb.select_by_angle for limb in master.limbs) and key.names == following.names:
                reverse = copy(following)
                reverse.domain = copy(following.domain)
                reverse.domain.landmarks = None
                for part in following.parts:
                    controls[ids[part.name]] = master.joints.index(part.joint)
                bind_ink(reverse.domain, reverse, key, controls)
                key.alternate = reverse
    for key in keys:
        if set(key.drawing.absent) != ids.keys() - key.names:
            raise ValueError("Declare every topology change explicitly")
    if master.charts and {n for values in master.charts.values() for n in values} != ids.keys():
        raise ValueError("Unknown chart part")
    if master.body and master.body.surfaces.keys() - ids.keys():
        raise ValueError("Unknown body surface layer")
    if {p for limb in master.limbs for p in limb.parts} - ids.keys():
        raise ValueError("Unknown anatomical part")
    return ids, keys


def _angular_distance(master, pose, reference):
    error = 0.0
    for limb in master.limbs:
        if not limb.select_by_angle:
            continue
        idx = [master.joints.index(n) for n in limb.chain]
        a, b = [np.diff(points[idx, :2], axis=0) for points in (pose, reference)]
        lengths = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
        if min(lengths) < 1.0e-8:
            raise ValueError("Collapsed limb direction")
        error += float(np.sum(1 - (a * b).sum(axis=1) / lengths))
    return error


def _pose(master, keys, ticks, row, clock):
    tick = row["tick_120"]
    i = bisect_right(ticks, tick) - 1
    key = keys[i]
    pose, weights = cage(master, row, keys[0].row, clock.source)
    following = keys[i + 1] if i + 1 < len(keys) else None
    # Choose the less strained drawing only on matching topologies. This
    # changes the material chart, never the stage tick or the key poses.
    # Do not advance a distant redraw on angle alone. Every linked joint
    # must also be within one material cell of the candidate registration.
    if (
        tick != key.tick
        and hasattr(key, "alternate")
        and all(
            np.linalg.norm(pose[i, :2] - key.alternate.bind[i, :2]) <= master.material_pitch
            for limb in master.limbs
            if limb.select_by_angle
            for i in (master.joints.index(n) for n in limb.chain)
        )
        and _angular_distance(master, pose, key.alternate.bind)
        < _angular_distance(master, pose, key.bind)
    ):
        key, following = key.alternate, key
    targets = {}
    t = (tick - key.tick) / (following.tick - key.tick) if following else 0.0
    if following:
        for name, start in key.drawing.contours.items():
            if name in following.drawing.contours:
                end = following.drawing.contours[name]
                if len(start) != len(end):
                    raise ValueError(f"Stroke correspondence changed: {name}")
                targets[name] = (1 - t) * np.array(start) + t * np.array(end)

    def offset(frame, control):
        joints = frame["characters"][master.character]["joints"]
        return np.array(joints[control.particle][:2]) - joints[control.root][:2]

    for name, control in master.follow.items():
        reference = (1 - t) * offset(key.row, control)
        if following:
            reference += t * offset(following.row, control)
        pose[master.joints.index(name), :2] += control.weight * (offset(row, control) - reference)
    controls = pose.copy()
    if key.domain:
        end = following.bind if following else key.bind
        pose, curves, errors = key.domain.deform(key.bind, pose, targets, master.strokes, t, end)
    else:
        curves, errors = correct(master, key.basis, pose, targets)
    return key, pose, weights, curves, errors, controls if key.domain else pose


def _render(args, work, master, faces, pins):
    world, clock, rows = _world(args.world, master, pins, args.native)
    size = world["size"]
    passes = None
    if args.temporal:
        passes = Passes(work / "temporal", SimpleNamespace(size=size, bones=[], hair=[]))
    renderer = Renderer(size, master, faces, passes, args.temporal)
    ids, keys = _prepare(master, faces, rows, clock, size, args.recipe.parent, pins, renderer)
    if passes:
        passes.ids = ids
    ticks = [key.tick for key in keys]
    displayed = [
        clock.display(t) for t in ticks if clock.tick(master.start) <= t < clock.tick(master.end)
    ]
    if len(set(displayed)) != len(displayed) or (displayed and displayed[-1] >= clock.frames.stop):
        raise ValueError("Output clock loses a drawing")
    frames = []
    (work / "frames").mkdir()
    draw_s = solve_s = 0.0
    missing = {}

    def render_one(frame):
        # Each job owns the mutable frame buffers. Bind data is read-only.
        local = copy(renderer)
        local.groups = renderer.groups.copy()
        local.passes = copy(passes)
        tick = frame * clock.stride
        before = perf_counter()
        key, pose, weights, curves, errors, controls = _pose(master, keys, ticks, rows[tick], clock)
        bind = key.bind
        if key.domain:
            bind = key.domain.bind
            local.faces = local.groups["all"] = key.domain.faces
        area = check_pose(pose, local.faces)
        start = perf_counter()
        use_backing = tick != key.tick and key.repairs > 0
        canvas = local.draw(pose, bind, key.derived if use_backing else key.textures)
        if tick != key.tick:
            local.ink(canvas, curves, master.strokes, ids)
        drawn = perf_counter() - start
        if tick == key.tick:
            actual = np.asarray(canvas)
            if fingerprint_pixels(actual) != key.pixel_pin:
                raise ValueError(f"Changed approved key at {tick}")
        if not canvas.getbbox():
            raise ValueError(f"Empty pose at {frame}")
        counts = np.bincount(local.ids.ravel(), minlength=len(ids) + 1)
        path = work / "frames" / f"frame-{frame:06d}.png"
        result = dict(
            frame=frame,
            tick_120=tick,
            kind="rig",
            joints={},
            drawing=key.drawing.frame,
            inferred_skin_px=key.repairs if use_backing else 0,
            ink_matches=len(key.domain.landmarks[0]) if key.domain and key.domain.landmarks else 0,
            sha256=_write(canvas, path),
            min_double_area=area,
            vertices=controls.tolist(),
            weights=weights,
            stroke_error_px=errors,
            visible_pixels=counts[1:].tolist(),
            strokes={k: v.tolist() for k, v in curves.items()},
        )
        return local, canvas, pose, key, result, start - before, drawn

    # Deformation and PNGs can run independently. History must use the actual
    # preceding displayed frame. Bound queued work for large canvases.
    jobs = max(1, min(4, (384 << 20) // (size[0] * size[1] * 72)))
    pending = deque()
    writing = deque()
    previous = None

    def finish():
        record, future = writing.popleft()
        record["temporal"] = future.result()

    with ThreadPoolExecutor(jobs) as pool, ThreadPoolExecutor(jobs) as writer:
        iterator = iter(clock.frames[jobs:])
        for frame in clock.frames[:jobs]:
            pending.append(pool.submit(render_one, frame))
        while pending:
            local, canvas, pose, key, result, solve, draw = pending.popleft().result()
            following = next(iterator, None)
            if following is not None:
                pending.append(pool.submit(render_one, following))
            draw_s += draw
            solve_s += solve
            for name in key.names:
                if not result["visible_pixels"][ids[name] - 1]:
                    missing.setdefault(name, []).append(result["frame"])
            if passes:
                local.last = previous
                local.reproject(pose, (key.tick, result["inferred_skin_px"]))
                previous = local.last
                writing.append(
                    (
                        result,
                        writer.submit(
                            local.passes.save, canvas, result["frame"], result["tick_120"]
                        ),
                    )
                )
                if len(writing) >= jobs:
                    finish()
            frames.append(result)
        while writing:
            finish()
    return dict(
        character=master.character,
        version="astrally.sakuga/1",
        review="pending",
        fps=clock.output,
        clock=clock.info(),
        size=size,
        start=clock.frames.start,
        endExclusive=clock.frames.stop,
        edit=world["edit"],
        cuts=[],
        part_ids=ids,
        world_sha256=master.world_sha256,
        native_frames=len(frames),
        interpolated_frames=0,
        temporal_device=args.temporal,
        body_sha256=master.body.sha256 if master.body else None,
        frames=frames,
        unseen_parts=missing,
        quality=dict(
            repeated_frames=[
                b["frame"]
                for a, b in zip(frames[:-1], frames[1:], strict=True)
                if a["sha256"] == b["sha256"]
            ]
        ),
        timings_s=dict(solve_worker_sum=solve_s, draw_worker_sum=draw_s),
        workers=jobs,
        bind_keys_checked=len(keys),
    )


def command(args):
    start = perf_counter()
    out = args.out
    if out.exists() or out.is_symlink():
        raise FileExistsError("Use a fresh take directory")
    pins = Pins()
    digest = sha256(args.recipe)
    master = Master.model_validate(read_json(pins.check(args.recipe, digest)))
    faces = master.validate_mesh()
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as folder:
        work = Path(folder)
        (work / "master.json").write_bytes(args.recipe.read_bytes())
        pins.check(work / "master.json", digest)
        report = _render(args, work, master, faces, pins)
        pins.verify()
        report.update(input=str(args.recipe.resolve()), guide_sha256=digest)
        report["timings_s"]["take_before_report"] = perf_counter() - start
        save(work / "report.json", report)
        if out.exists() or out.is_symlink():
            raise FileExistsError("Use a fresh take directory")
        work.rename(out)
    return {
        **report,
        "frames": len(report["frames"]),
        "report": str(out / "report.json"),
    }
