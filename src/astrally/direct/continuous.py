"""V3. A stroke graph on evaluated geometry, with independently exposed materials."""

import os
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

from astrally.movie.project import read_json, sha256

from .backends import save
from .curves3 import attach, graph, ink_layer, native_attach, schedules
from .fields import Fields, Mesh
from .motion import _write
from .sakuga import Pins, _prepare, _world, fingerprint_pixels
from .sakuga_render import Renderer
from .sakuga_rig import Master, cage, check_pose
from .temporal import _archive


def bind_graph(mesh, master, keys, ids, fast=False):
    strokes = graph(mesh, master, keys, ids, native_attach if fast else attach)
    for key in keys:
        for sid, stroke in strokes.items():
            if key.tick not in stroke.samples:
                continue
            pts = stroke.samples[key.tick]
            # Use material vertices on this chart, independent of the other drawings' topology.
            delta = key.domain.rest[None] - pts[:, None]
            index = np.einsum("ijk,ijk->ij", delta, delta).argmin(axis=1)
            key.domain.stroke_samples[sid] = (index, pts)
    return strokes


def style(master, strokes):
    result = {}
    for sid, stroke in strokes.items():
        kind = sid.split("/")[-1]
        if kind == "ink":
            result[sid] = SimpleNamespace(weight=4.0)
        elif kind == "boundary":
            # The partition mask may include a crop or a cut seam.
            weight = 0.32 if stroke.owner.startswith(("hair", "fringe", "curl")) else 0.12
            result[sid] = SimpleNamespace(weight=weight)
        else:
            result[sid] = master.strokes[kind.removeprefix("guide_")]
    return result


def material_pass(
    renderer, key, other, tick, controls, targets, styles, crop=None, project_only=False
):
    domain = key.domain
    u = (tick - key.tick) / (other.tick - key.tick)
    active = {name: v for name, v in targets.items() if name in domain.stroke_samples}
    pose, actual, errors = domain.deform(key.bind, controls, active, styles, u, other.bind, crop)
    area = check_pose(pose, domain.faces)
    if project_only:
        return None, None, area, errors, actual, 0.0
    draw_start = perf_counter()
    draw = copy(renderer)
    draw.faces = domain.faces
    draw.groups = {"all": domain.faces}
    atlas = key.textures if tick == key.tick else key.derived
    canvas = draw.draw(pose, domain.bind, atlas)
    if tick == key.tick and fingerprint_pixels(np.asarray(canvas)) != key.pixel_pin:
        raise ValueError("Registered key lost its visible artwork")
    return np.asarray(canvas), draw.ids, area, errors, actual, perf_counter() - draw_start


def composite(first, second, choice, hidden):
    """Select pigment by part. Never blend between two RGBA frames."""
    a, x = first[:2]
    b, y = second[:2]
    use_a = (x != 0) & ~hidden[x]
    use_b = (y != 0) & ~hidden[y]
    # At a shared edge prefer the scheduled owner. Resolve small gaps inside
    # the union from the other chart. An empty preferred silhouette stays empty.
    select = choice[x]
    select = np.where((x != y) & use_b & choice[y] & (~use_a | (y > x)), True, select)
    select = np.where((x == 0) & use_b, choice[y], select)
    select = np.where(hidden[x], True, select)
    labels = np.where(select, y, x)
    color = np.where(select[:, :, None], b, a)
    gone = hidden[labels]
    color[gone] = 0
    labels[gone] = 0
    return color, labels


def check_materials(a, b, x, y, choice, hidden):
    if (
        x.ndim != 2
        or x.shape != y.shape
        or a.shape != (*x.shape, 4)
        or b.shape != a.shape
        or choice.ndim != 1
        or hidden.shape != choice.shape
        or not x.size
        or x.size >= 2**31
        or max(x.max(), y.max()) >= len(choice)
    ):
        raise ValueError("Incompatible material buffers or part indices")


def select_paint(first, second, choice, hidden):
    from .sakuga_render import _arr, _i, _library

    a, x = first[:2]
    b, y = second[:2]
    check_materials(a, b, x, y, choice, hidden)
    color, labels = np.empty_like(a), np.empty_like(x)
    select = _library(False).select_paint
    byte, integer, flag = map(_arr, (np.uint8, np.uint32, np.bool_))
    select.argtypes = [_i, byte, byte, integer, integer, flag, flag, byte, integer]
    select.restype = None
    select(x.size, a, b, x, y, choice, hidden, color, labels)
    return color, labels


def components(colors, labels, fast=False):
    """Lossless working separation in stored RGB. Tonal classes are inferred."""
    import cv2

    if colors.shape != (*labels.shape, 4) or labels.ndim != 2 or labels.size >= 2**30:
        raise ValueError("Incompatible appearance buffers")
    base = cv2.medianBlur(colors[:, :, :3], 5)
    luma = cv2.cvtColor(colors, cv2.COLOR_RGBA2GRAY)
    dark = (cv2.morphologyEx(luma, cv2.MORPH_BLACKHAT, np.ones((5, 5), np.uint8)) > 15) & (
        labels > 0
    )
    if fast:
        from .sakuga_render import _arr, _i, _library

        tones = _library(False).tones
        byte, signed = _arr(np.uint8), _arr(np.int16)
        tones.argtypes = [_i, byte, byte, _arr(np.bool_), signed, signed, byte]
        tones.restype = None
        line = np.empty(base.shape, np.int16)
        shadow = np.empty_like(line)
        highlight = np.empty_like(base)
        tones(labels.size, colors, base, dark, line, shadow, highlight)
        return dict(base=base, shadow=shadow, highlight=highlight, line=line, alpha=colors[:, :, 3])
    delta = colors[:, :, :3].astype(np.int16) - base
    line = np.where(dark[:, :, None], delta, 0)
    paint = delta - line
    return dict(
        base=base.astype(np.uint8),
        shadow=np.minimum(paint, 0).astype(np.int16),
        highlight=np.maximum(paint, 0).astype(np.uint8),
        line=line.astype(np.int16),
        alpha=colors[:, :, 3],
    )


def corrections(strokes, values, ticks):
    """Validate localized, transient edits. Each original drawing remains locked."""
    tracks = {}
    for sid, entries in values.items():
        if sid not in strokes or not isinstance(entries, dict):
            raise ValueError("Unknown stroke or invalid correction track")
        s = strokes[sid]
        count = len(next(iter(s.samples.values())))
        track = {t: np.zeros((count, 2)) for t in ticks}
        for k, deltas in entries.items():
            t = int(k)
            i = bisect_right(ticks, t) - 1
            a = np.asarray(deltas, float)
            if (
                i < 0
                or i >= len(ticks) - 1
                or t in track
                or not (ticks[i] in s.samples and ticks[i + 1] in s.samples)
                or a.shape != (count, 2)
                or not np.isfinite(a).all()
            ):
                raise ValueError(
                    "Edits require a visible interval, a non-key tick and finite XY pairs"
                )
            track[t] = a
        tracks[sid] = dict(sorted(track.items()))
    return tracks


def apply_edits(curves, tracks, tick):
    for sid, track in tracks.items():
        if sid in curves and tick not in track:
            ordered = list(track)
            i = bisect_right(ordered, tick)
            a, b = ordered[i - 1 : i + 1]
            u = (tick - a) / (b - a)
            curves[sid] += (1 - u) * track[a] + u * track[b]
        elif sid in curves:
            curves[sid] += track[tick]


class Drawing:
    def __init__(self, args, mesh, folder):
        self.pins = Pins()
        self.master = master = Master.model_validate(
            read_json(self.pins.check(args.recipe, sha256(args.recipe)))
        )
        if (
            not master.body
            or master.world_sha256 != mesh.meta["world_sha256"]
            or master.character != mesh.meta["character"]
        ):
            raise ValueError("Require matched geometry, body registration and stage")
        self.mesh = mesh
        self.world, self.clock, self.rows = _world(args.world, master, self.pins, args.native)
        if self.world["size"] != [832, 832]:
            raise ValueError("Geometry and artwork need the same 832 square camera")
        self.renderer = Renderer(self.world["size"], master, master.validate_mesh(), None, None)
        self.ids, self.keys = _prepare(
            master,
            master.validate_mesh(),
            self.rows,
            self.clock,
            self.world["size"],
            args.recipe.parent,
            self.pins,
            self.renderer,
        )
        self.ticks = [k.tick for k in self.keys]
        if (
            len(self.ticks) < 2
            or self.ticks[0] > self.clock.tick(master.start)
            or self.ticks[-1] < self.clock.tick(master.end) - self.clock.stride
        ):
            raise ValueError("Bidirectional drawing requires bracketing keys")
        self.fast = getattr(args, "fast_export", False)
        self.strokes = bind_graph(mesh, master, self.keys, self.ids, self.fast)
        # Register the right drawing against the left explicitly. A previous
        # solve may have matched that same drawing to a third, future key.
        from .sakuga_landmarks import bind as bind_ink

        self.backward = {}
        for left, right in zip(self.keys[:-1], self.keys[1:], strict=True):
            if hasattr(left, "alternate"):
                self.backward[right.tick] = left.alternate
                continue
            source = copy(right)
            source.domain = copy(right.domain)
            source.domain.landmarks = None
            controls = np.zeros(len(self.ids) + 1, dtype=int)
            for part in right.parts:
                controls[self.ids[part.name]] = master.joints.index(part.joint)
            bind_ink(source.domain, source, left, controls)
            self.backward[right.tick] = source
        self.styles = style(master, self.strokes)
        for key in self.keys:
            tex, labels = key.textures["all"]
            key.pigments = {
                s.owner: np.percentile(tex[labels == self.ids[s.owner], :3], 8, axis=0)
                for s in self.strokes.values()
                if s.id.endswith("/ink") and s.owner in key.names
            }
        self.schedule = schedules(self.strokes, self.keys)
        path = getattr(args, "corrections", None)
        edits = read_json(self.pins.check(path, sha256(path))) if path else {}
        self.tracks = corrections(self.strokes, edits, self.ticks)
        self.protected = set()
        if args.events:
            override = read_json(self.pins.check(args.events, sha256(args.events)))
            for row in self.schedule:
                changes = override.pop(str(row["start"]), {})
                for name, t in changes.items():
                    if (
                        name not in row["parts"]
                        or type(t) is not int
                        or not row["start"] < t <= row["end"]
                    ):
                        raise ValueError("Invalid component event")
                    row["parts"][name]["tick"] = t
                    self.protected.add((row["start"], name))
            if override:
                raise ValueError("Unknown exposure interval")
        self.solutions = None
        if getattr(args, "coherent", False):
            from .coherent import solve

            self.solutions = solve(self.strokes, mesh, self.schedule, self.protected)
        self.registration = None
        if any(
            getattr(args, name, None)
            for name in ("flow_model", "trusted_flow_library", "paint_profile")
        ):
            from .field_motion import Registration

            if (
                not all(
                    getattr(args, name, None)
                    for name in ("flow_model", "trusted_flow_library", "paint_profile")
                )
                or self.solutions is None
                or self.tracks
            ):
                raise ValueError(
                    "Dense registration requires --coherent, a trusted library, model and "
                    "paint profile, without transient stroke edits"
                )
            self.registration = Registration(self, args)
        save(
            folder / "strokes.json",
            dict(
                components=self.ids,
                events=self.schedule,
                corrections=edits,
                curves={
                    s.id: dict(
                        owner=s.owner,
                        surface=s.part,
                        keys={
                            str(t): dict(points=points.tolist(), anchor=s.anchors[t].record())
                            for t, points in s.samples.items()
                        },
                    )
                    for s in self.strokes.values()
                },
            ),
        )

    def paint(self, tick, motion=None):
        start = perf_counter()
        i = min(bisect_right(self.ticks, tick) - 1, len(self.keys) - 2)
        left, right = self.keys[i : i + 2]
        events = self.schedule[i]["parts"]
        choice = np.zeros(len(self.ids) + 1, bool)
        hidden = np.zeros_like(choice)
        for name, e in events.items():
            past = tick >= e["tick"]
            choice[self.ids[name]] = past
            hidden[self.ids[name]] = (
                past if e["event"] == "hide" else not past and e["event"] == "appear"
            )
        solution = self.solutions[i] if self.solutions else {}
        curves = {
            sid: solution[sid][tick - left.tick].copy()
            if sid in solution
            else s.between(self.mesh, left.tick, right.tick, tick)
            for sid, s in self.strokes.items()
            if s.owner in events and not hidden[self.ids[s.owner]]
        }
        apply_edits(curves, self.tracks, tick)
        # The protected joints and saved high-rate dynamics are independent
        # of which approved pigment source a component is exposing.
        row = self.rows[tick]
        controls, _ = cage(self.master, row, self.keys[0].row, self.clock.source)
        u = (tick - left.tick) / (right.tick - left.tick)
        for name, c in self.master.follow.items():

            def offset(r, c=c):
                joints = r["characters"][self.master.character]["joints"]
                return np.array(joints[c.particle][:2]) - joints[c.root][:2]

            controls[self.master.joints.index(name), :2] += c.weight * (
                offset(row) - (1 - u) * offset(left.row) - u * offset(right.row)
            )
        curve_s = perf_counter() - start

        # Both materials see the same curve positions and have independent UVs.
        project_only = motion is not None and all(
            e["event"] == "persist" and (left.tick, name) not in self.protected
            for name, e in events.items()
        )

        def render(key, other):
            return material_pass(
                self.renderer,
                key,
                other,
                tick,
                controls,
                curves,
                self.styles,
                self.world["size"] if self.solutions else None,
                project_only,
            )

        first = render(left, right) if tick < right.tick else None
        second = render(self.backward[right.tick], left) if tick > left.tick else None
        composite_start = perf_counter()
        if first is None or second is None:
            color, labels = (first or second)[:2]
        elif motion is not None:
            color, labels, contour = self.registration.paint(
                motion, left, right, tick, controls, first, second, events, choice, hidden
            )
        elif self.solutions:
            from .coherent import paint

            locked = np.zeros_like(hidden)
            for name, e in events.items():
                locked[self.ids[name]] = (
                    e["event"] != "persist" or (left.tick, name) in self.protected
                )
            color, labels = paint(first, second, u, choice, hidden, locked)
        else:
            color, labels = (select_paint if self.fast else composite)(
                first, second, choice, hidden
            )
        if tick not in (left.tick, right.tick) and not self.solutions:
            pigments = {
                name: (right if choice[self.ids[name]] else left).pigments.get(name)
                for name in events
            }
            ink_layer(self.strokes, self.ids, labels, curves, pigments, color)
        raster_s = perf_counter() - composite_start + sum(p[5] for p in (first, second) if p)
        area = min(p[2] for p in [first, second] if p is not None)
        errors = {}
        applied = {}
        for sid in curves:
            name = self.strokes[sid].owner
            source = second if choice[self.ids[name]] else first
            if source and sid in source[3]:
                errors[sid] = source[3][sid]
                applied[sid] = source[4][sid].round(3).tolist()
        counts = np.bincount(labels.ravel(), minlength=len(self.ids) + 1)
        missing = [
            name for name in events if not hidden[self.ids[name]] and not counts[self.ids[name]]
        ]
        row = dict(
            kind="continuous",
            tick_120=tick,
            minimum_area2=area,
            missing=missing,
            errors_px=errors,
            controls=controls.tolist(),
            material={
                name: right.tick if choice[self.ids[name]] else left.tick
                for name in events
                if not hidden[self.ids[name]]
            },
            target_curves={k: v.round(3).tolist() for k, v in curves.items()},
            curves=applied,
            approved_tick=tick in (left.tick, right.tick),
            curve_s=curve_s,
            deform_s=composite_start - start - curve_s - sum(p[5] for p in (first, second) if p),
            raster_s=raster_s,
        )
        if motion is not None:
            row["dense_registration"] = dict(fraction=u, contour=contour)
        elif self.solutions and not row["approved_tick"]:
            row["registered_paint"] = dict(
                fraction=u, discrete=[name for name in events if locked[self.ids[name]]]
            )
        return color, labels, row


def serialize(folder, frame, color, labels, row, buffers, archive_writer=_archive):
    start = perf_counter()
    stem = f"frame-{frame:06d}"
    path = folder / "frames" / (stem + ".png")
    row.update(frame=frame, sha256=_write(Image.fromarray(color), path))
    if buffers is None:
        row["serialization_s"] = perf_counter() - start
        return row
    archive = folder / "passes" / (stem + ".npz")
    archive_writer(archive, art_id=labels.astype(np.uint16), **buffers)
    row["passes_sha256"] = sha256(archive)
    appearance = folder / "appearance" / (stem + ".npz")
    archive_writer(appearance, **components(color, labels, archive_writer is not _archive))
    row["appearance_sha256"] = sha256(appearance)
    row["serialization_s"] = perf_counter() - start
    return row


def command(args):
    start = perf_counter()
    out = args.out
    if out.exists() or out.is_symlink():
        raise FileExistsError("Use a fresh V3 take")
    mesh = Mesh(args.geometry)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as dest:
        folder = Path(dest)
        drawing = Drawing(args, mesh, folder)
        clock = drawing.clock
        (folder / "frames").mkdir()
        full = not getattr(args, "frames_only", False)
        archive_writer = _archive
        if drawing.fast and full:
            from .fast_archive import archive as archive_writer
        if full:
            (folder / "passes").mkdir()
            (folder / "appearance").mkdir()
        rows = []
        fields = Fields(mesh, device=args.device) if full else None
        motion = drawing.registration.batches() if drawing.registration else None
        pending = deque()
        jobs = iter(clock.frames)
        first, last = clock.frames[0] * clock.stride, clock.frames[-1] * clock.stride
        try:
            with (
                ThreadPoolExecutor(3) as render,
                ThreadPoolExecutor(3) as writer,
                ThreadPoolExecutor(1) as estimator,
            ):
                queued = deque()

                # Only the producer thread owns the Metal session. Use one
                # bounded lookahead so the next GPU batch overlaps CPU work.
                samples = deque()
                if motion:
                    for _ in range(8):
                        samples.append(estimator.submit(next, motion, None))

                def submit(frame):
                    tick = frame * clock.stride
                    sample = None
                    if motion and tick not in drawing.ticks:
                        result = samples.popleft().result()
                        if result is None:
                            raise ValueError("Incomplete motion interval")
                        actual, sample = result
                        samples.append(estimator.submit(next, motion, None))
                        if actual != tick:
                            raise ValueError("Motion timestamp mismatch")
                    queued.append((frame, render.submit(drawing.paint, tick, sample)))

                for _ in range(min(3, len(clock.frames))):
                    submit(next(jobs))
                while queued:
                    frame, future = queued.popleft()
                    t = perf_counter()
                    buffers = (
                        fields.sample(frame * clock.stride, first, last, clock.stride)
                        if fields
                        else None
                    )
                    seconds = perf_counter() - t
                    color, ids, row = future.result()
                    row["fields_s"] = seconds if fields else 0.0
                    if (n := next(jobs, None)) is not None:
                        submit(n)
                    pending.append(
                        writer.submit(
                            serialize, folder, frame, color, ids, row, buffers, archive_writer
                        )
                    )
                    if len(pending) >= 3:
                        rows.append(pending.popleft().result())
                rows.extend(f.result() for f in pending)
                if any(f.result() is not None for f in samples):
                    raise ValueError("Unexpected motion sample")
        finally:
            if motion:
                motion.close()
            if fields:
                fields.close()
        drawing.pins.verify()
        mesh.verify()
        report = dict(
            version="astrally.continuous/4-preview"
            if drawing.solutions
            else "astrally.continuous/3",
            character=drawing.master.character,
            guide_sha256=sha256(args.recipe),
            world_sha256=drawing.master.world_sha256,
            start=clock.frames.start,
            endExclusive=clock.frames.stop,
            fps=clock.output,
            edit=drawing.world["edit"],
            cuts=[],
            size=drawing.world["size"],
            geometry=mesh.meta,
            device=args.device if full else "cpu",
            diagnostics=full,
            fast_export=drawing.fast,
            parts=drawing.ids,
            frames=rows,
            clock=clock.info(),
            review="pending",
            graph_sha256=sha256(folder / "strokes.json"),
            elapsed_s=perf_counter() - start,
        )
        if drawing.registration:
            report.update(
                version="astrally.continuous/4-fields", registration=drawing.registration.info
            )
        save(folder / "report.json", report)
        if out.exists() or out.is_symlink():
            raise FileExistsError("Destination appeared during rendering")
        os.rename(folder, out)
    return dict(take=str(out), frames=len(rows), seconds=report["elapsed_s"], review="pending")
