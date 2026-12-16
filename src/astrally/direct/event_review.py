"""Collect overlapping review windows once. Keep clock and motion evidence separate."""

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from astrally.finish.storage import new_take
from astrally.movie.project import read_json, sha256

from .backends import save
from .events import Exposure, Plan, Timeline
from .rife import _png
from .vfx import Pulses


def capture(plan, root):
    """Read actual displayed cel IDs from native motion or sakuga rows."""
    pins = {}
    for source, take in plan.takes.items():
        path = root / take.report
        if sha256(path) != take.sha256:
            raise ValueError(f"Changed source report: {path}")
        data = read_json(path)
        start, end = data["start"], data["endExclusive"]
        rows = data["frames"]
        spans = [seg for shot in plan.shots for seg in shot.segments if seg.source == source]
        if (
            not spans
            or data["cuts"]
            or not rows
            or end - start != len(rows)
            or any(seg.first < start or seg.first >= end or seg.stop > end for seg in spans)
            or any(key.source == source for key in plan.exposures)
        ):
            raise ValueError("Expected one mapped take without manual exposure overrides")
        previous = {}
        parts = set()
        for n, row in enumerate(rows, start):
            if row["frame"] != n or row["kind"] != "rig":
                raise ValueError("Expected contiguous native rig frames")
            pins[source, n] = row["sha256"]
            active = (
                {"drawing": row["drawing"]}
                if "drawing" in row
                else {layer["bone"]: layer["cel"] for layer in row["layers"] if "cel" in layer}
            )
            for name in sorted(active.keys() | previous.keys()):
                if previous.get(name) == active.get(name):
                    continue
                if name not in parts and n > start:
                    plan.exposures.append(
                        Exposure(
                            source=source,
                            character=data["character"],
                            part=name,
                            frame=start,
                            cel=None,
                        )
                    )
                parts.add(name)
                plan.exposures.append(
                    Exposure(
                        source=source,
                        character=data["character"],
                        part=name,
                        frame=n,
                        cel=str(active[name]) if name in active else None,
                    )
                )
            previous = active
        if not parts or sha256(path) != take.sha256:
            raise ValueError("Missing cel IDs or changed take report")
    return pins


def inspect(work, timeline, report, frames, compare, sources, source_pins):
    pins = {}
    edits = {e["frame"] for e in timeline.events if e["kind"] == "edit"}
    other_edits = {e["compare_frame"] for e in timeline.events if e["kind"] == "edit" and compare}
    scale = timeline.multiple
    size = None
    rows = []
    other_rows = []
    mismatches = []
    low = Pulses(None)
    high = Pulses(None)

    def read(root, n, target=None, expected=None):
        path = root / f"frame-{n:06d}.png"
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or linked frame: {path}")
        if target:
            data = path.read_bytes()
            pins[path] = hashlib.sha256(data).hexdigest()
            (work / target).write_bytes(data)
            path = work / target
        else:
            pins[path] = sha256(path)
        return _png(path, expected).convert("RGBA")

    for a, b in report["planned"]["ranges"]:
        last = last_other = None
        low.reset_history()
        high.reset_history()
        first, stop = timeline.compare_range(a, b)
        for n in range(a, b):
            info = timeline.locate(n)
            info["picture"] = f"edit-{n:06d}.png"
            pic = read(frames, n, info["picture"], size)
            size = pic.size
            if sources and "source" in info:
                key = info["source"]
                src = info["source_frame"]
                info["original"] = f"source-{key}-{src:06d}.png"
                if not (work / info["original"]).exists():
                    read(sources / key, src, info["original"])
                    if (key, src) in source_pins and sha256(work / info["original"]) != source_pins[
                        key, src
                    ]:
                        raise ValueError(f"Changed source frame: {key} {src}")
            info.update(adjacency(n, edits, last, pic, low))
            rows.append(info)
            last = pic
            if compare:
                for j in range(first if n == a else n * scale, min(stop, (n + 1) * scale)):
                    other = read(compare, j, expected=size)
                    other_rows.append(
                        dict(frame=j, **adjacency(j, other_edits, last_other, other, high))
                    )
                    if j == n * scale and pic.tobytes() != other.tobytes():
                        mismatches.append(n)
                    last_other = other
    for path, digest in pins.items():
        if sha256(path) != digest:
            raise ValueError(f"Input changed during review: {path}")
    report.update(
        inspected=report["planned"],
        samples=rows,
        luma=low.result(),
        source_samples=sum("original" in r for r in rows),
        unmapped_shots=[s.id for s in timeline.plan.shots if not s.segments],
        inputs={str(path.resolve()): digest for path, digest in pins.items()},
    )
    if compare:
        report.update(
            clock_comparison=dict(pairs=len(rows), mismatched=mismatches),
            compare_samples=other_rows,
            compare_luma=high.result(),
        )


def adjacency(frame, edits, last, pic, pulses):
    if frame in edits:
        pulses.reset_history()
    pulses.sample(pic, frame)
    if last is None:
        return dict(previous=None)
    delta = ImageStat.Stat(ImageChops.difference(last, pic)).mean
    return dict(previous=frame - 1, intentional_edit=frame in edits, rgba_mae=delta)


def references(work, folder, events):
    """Keep supplied sheets separate from sampled frames and clock comparisons."""
    sheets = {}
    for frame in sorted({e["frame"] for e in events}):
        path = folder / f"frame-{frame:06d}.jpg"
        if not path.exists():
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Invalid reference sheet: {path}")
        target = work / path.name
        target.write_bytes(path.read_bytes())
        with Image.open(target, formats=["JPEG"]) as image:
            image.load()
        sheets[str(frame)] = dict(file=target.name, sha256=sha256(target))
    if not sheets:
        raise ValueError("No reference sheets matched the event frames")
    return sheets


def review(args, *, validate=None):
    digest = sha256(args.plan)
    plan = Plan.model_validate(read_json(args.plan))
    if validate:
        validate(plan)
    source_pins = capture(plan, args.plan.parent)
    timeline = Timeline(plan)
    if args.compare and (not args.frames or timeline.multiple == 1):
        raise ValueError("--compare requires --frames and compare_fps")
    if args.compare and args.compare.resolve() == args.frames.resolve():
        raise ValueError("Compare independent sequences in distinct directories")
    if args.sources and (not args.frames or not any(shot.segments for shot in plan.shots)):
        raise ValueError("--sources requires --frames and explicit segments for at least one shot")
    report = timeline.report()
    report.update(plan_sha256=digest, inspected=None, clock_comparison=None)
    for root in [args.frames, args.sources, args.compare, args.stills]:
        if root:
            if not args.out:
                raise ValueError("Set out to save media evidence")
            if args.out.resolve().is_relative_to(root.resolve()):
                raise ValueError("Keep evidence outside input directories")
    if not args.out:
        if sha256(args.plan) != digest:
            raise ValueError("Review plan changed")
        return report
    with new_take(args.out) as work:
        if args.stills:
            report["references"] = references(work, args.stills, timeline.events)
        if args.frames:
            inspect(work, timeline, report, args.frames, args.compare, args.sources, source_pins)
        if plan.takes:
            if any(
                sha256(args.plan.parent / take.report) != take.sha256
                for take in plan.takes.values()
            ):
                raise ValueError("Source report changed during review")
            save(work / "exposures.json", [key.model_dump() for key in plan.exposures])
        if sha256(args.plan) != digest:
            raise ValueError("Review plan changed")
        (work / "plan.json").write_bytes(args.plan.read_bytes())
        if sha256(work / "plan.json") != digest:
            raise ValueError("Review plan changed")
        save(work / "report.json", report)
        template = Path(__file__).with_name("event_review.html").read_text(encoding="utf8")
        payload = json.dumps(
            {k: v for k, v in report.items() if k not in ("inputs", "compare_samples")}
        )
        (work / "index.html").write_text(
            template.replace("__DATA__", payload.replace("<", r"\u003c")), encoding="utf8"
        )
    return report


def command(args):
    report = review(args)
    return dict(
        report=str(args.out / "report.json"),
        viewer=str(args.out / "index.html"),
        events=len(report["events"]),
        planned=report["planned"]["frames"],
        inspected=report["inspected"]["frames"] if args.frames else 0,
        clock_comparison=report["clock_comparison"],
        review="pending",
    )
