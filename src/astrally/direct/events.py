"""Map source exposures and edit cues to exact, zero-based delivery samples."""

from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
from itertools import pairwise
from math import ceil
from typing import Literal

from pydantic import Field

from astrally.movie.project import Name, Record, Sha, Text

from .backends import Data


class Segment(Record):
    until: int = Field(gt=0)
    source: Name
    camera: Text
    first: int = Field(ge=0)
    stop: int = Field(ge=0)
    join: Literal["edit", "continuous"] = "edit"


class Shot(Record):
    id: Text
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    segments: list[Segment] = Field(default_factory=list)


class Exposure(Record):
    source: Name
    frame: int = Field(ge=0)
    character: Text
    part: Text
    cel: Text | None  # null while out of view


class Cue(Record):
    tick: int = Field(ge=0)
    kind: Literal[
        "contact",
        "reentry",
        "speed",
        "flash",
        "title",
        "subtitle",
        "hold",
        "edit",
        "costume",
        "motion",
        "sound",
        "takeoff",
        "landing",
    ]
    note: Text
    character: Text | None = None
    part: Text | None = None
    until: int | None = Field(default=None, gt=0)
    effect: Literal["scene", "lens", "transition"] | None = None


class Take(Record):
    report: Text
    sha256: Sha


class Plan(Record):
    ticks_per_second: int = Field(gt=0)
    fps: int | Text = 60
    compare_fps: int | Text | None = None
    shots: list[Shot] = Field(min_length=1)
    takes: dict[Name, Take] = Field(default_factory=dict)
    exposures: list[Exposure] = Field(default_factory=list)
    cues: list[Cue] = Field(default_factory=list)


def rate(value: int | str) -> Fraction:
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("Invalid frame rate") from exc
    if not 1 <= result <= 240:
        raise ValueError("Expected 1 to 240 fps")
    return result


def ranges(windows, start, end):
    """Union half-open windows and retain every gap."""
    merged, gaps = [], []
    cursor = start
    for a, b in sorted(windows):
        if a > cursor:
            gaps.append([cursor, a])
        if merged and a <= cursor:
            merged[-1][1] = max(cursor, b)
        else:
            merged.append([a, b])
        cursor = max(cursor, b)
    if cursor < end:
        gaps.append([cursor, end])
    return dict(ranges=merged, gaps=gaps, frames=sum(b - a for a, b in merged), total=end - start)


class Timeline:
    def __init__(self, plan: Plan):
        self.plan = plan
        self.fps = rate(plan.fps)
        self.step = Fraction(plan.ticks_per_second) / self.fps
        self.multiple = 1
        if plan.compare_fps is not None:
            ratio = rate(plan.compare_fps) / self.fps
            if ratio.denominator != 1 or ratio <= 1:
                raise ValueError("compare_fps must be an integer multiple above fps")
            self.multiple = int(ratio)
        self.start = ceil(plan.shots[0].start / self.step)
        self.end = ceil(plan.shots[-1].end / self.step)
        self.compare_start = ceil(plan.shots[0].start * self.multiple / self.step)
        self.compare_end = ceil(plan.shots[-1].end * self.multiple / self.step)
        if self.end > 1_000_000 or self.compare_end > 1_000_000:
            raise ValueError("Frame number exceeds the six-digit sequence range")
        self.events: list[Data] = []
        self.starts: list[int] = []
        self.parts: list[tuple[Shot, Segment | None]] = []
        self.tracks: dict[str, dict[tuple[str, str], list[Exposure]]] = {}
        for key in plan.exposures:
            track = self.tracks.setdefault(key.source, {}).setdefault((key.character, key.part), [])
            if track and track[-1].frame >= key.frame:
                raise ValueError("Expected increasing source frames per character and part")
            track.append(key)
        for tracks in self.tracks.values():
            for part, keys in tracks.items():
                tracks[part] = [keys[0], *(b for a, b in pairwise(keys) if a.cel != b.cel)]
        self._compile()
        for event in self.events:
            self._display(event)

    def _compile(self):
        plan = self.plan
        cursor = plan.shots[0].start
        ids = set()
        mapped = set()
        for shot in plan.shots:
            if shot.id in ids or shot.start != cursor or shot.start >= shot.end:
                raise ValueError("Expected contiguous shots with unique IDs and positive spans")
            if ids:
                self.add(cursor, "edit", note=shot.id)
            ids.add(shot.id)
            prev = None
            for seg in shot.segments or [None]:
                end = seg.until if seg else shot.end
                if end > shot.end or ceil(cursor / self.step) >= ceil(end / self.step):
                    raise ValueError(f"Empty or undisplayed segment on {shot.id}")
                self.starts.append(cursor)
                self.parts.append((shot, seg))
                if seg:
                    if seg.stop < seg.first:
                        raise ValueError("Expected forward playback or a hold")
                    if prev and seg.join == "continuous":
                        if (prev.source, prev.stop, prev.camera) != (
                            seg.source,
                            seg.first,
                            seg.camera,
                        ):
                            raise ValueError("Continuous retime must preserve camera and source")
                        self.add(cursor, "speed")
                    elif prev:
                        self.add(cursor, "edit", note=seg.camera)
                    if seg.stop == seg.first:
                        self.add(cursor, "hold", until=end)
                    mapped.add(seg.source)
                    self._changes(
                        seg,
                        cursor,
                        bool(prev and prev.first != prev.stop and seg.join == "continuous"),
                    )
                prev = seg
                cursor = end
            if cursor != shot.end:
                raise ValueError(f"Incomplete segments on {shot.id}")
            mid = int((shot.start + shot.end) / (2 * self.step))
            self.add(max(shot.start, mid * self.step), "regular")
        if self.tracks.keys() - mapped:
            raise ValueError("Exposure source is absent from edit")
        for cue in plan.cues:
            if not plan.shots[0].start <= cue.tick < cursor or (
                cue.until is not None and not cue.tick < cue.until <= cursor
            ):
                raise ValueError("Cue outside edit")
            self.add(**cue.model_dump(exclude_none=True))
        self.events.sort(key=lambda e: (e["frame"], e["kind"]))

    def _changes(self, seg, start, continuous):
        for keys in self.tracks.get(seg.source, {}).values():
            for old, key in pairwise(keys):
                if key.frame < seg.first or key.cel == old.cel:
                    continue
                if key.frame == seg.first and not continuous:
                    continue
                if key.frame >= seg.stop and not (seg.first == seg.stop == key.frame):
                    break
                tick = start + Fraction(
                    (key.frame - seg.first) * (seg.until - start), max(1, seg.stop - seg.first)
                )
                kind = "reentry" if old.cel is None else "exit" if key.cel is None else "cel_change"
                self.add(
                    tick,
                    kind,
                    source=seg.source,
                    camera=seg.camera,
                    character=key.character,
                    part=key.part,
                    previous=old.cel,
                    cel=key.cel,
                    source_frame=key.frame,
                )

    def locate(self, frame: int) -> Data:
        tick = frame * self.step
        idx = bisect_right(self.starts, tick) - 1
        cut, seg = self.parts[idx]
        row = dict(cut=cut.id, frame=frame, seconds=str(frame / self.fps))
        if seg:
            start = self.starts[idx]
            speed = Fraction(seg.stop - seg.first, seg.until - start)
            number = seg.first + int((tick - start) * speed)
            cels = []
            for keys in self.tracks.get(seg.source, {}).values():
                pos = bisect_right(keys, number, key=lambda k: k.frame)
                if pos:
                    key = keys[pos - 1]
                    cels.append(
                        dict(character=key.character, part=key.part, cel=key.cel, since=key.frame)
                    )
            row.update(
                camera=seg.camera,
                source=seg.source,
                source_frame=number,
                source_frames_per_tick=str(speed),
                cels=cels,
            )
        return row

    def add(self, tick, kind, **fields):
        frame = ceil(tick / self.step)
        radius = ceil(self.fps / 5)
        a = max(self.start, frame - radius)
        b = min(self.end, frame + radius + int(kind != "regular"))
        row = dict(
            kind=kind,
            tick=str(tick),
            frame=frame,
            seconds=str(frame / self.fps),
            window=[a, b],
            **fields,
        )
        if self.multiple > 1:
            row["compare_frame"] = ceil(tick * self.multiple / self.step)
            row["compare_window"] = self.compare_range(a, b)
        self.events.append(row)

    def compare_range(self, a, b):
        return [
            self.compare_start if a == self.start else a * self.multiple,
            min(self.compare_end, b * self.multiple),
        ]

    def _display(self, event):
        origin = bisect_right(self.starts, Fraction(event["tick"])) - 1
        event["cut"] = self.parts[origin][0].id
        frame = event["frame"]
        event["displayed"] = self.start <= frame < self.end
        if not event["displayed"]:
            return
        sample = self.locate(frame)
        sampled = bisect_right(self.starts, frame * self.step) - 1
        if sampled != origin:
            event["displayed"] = False
            event["sampled_cut"] = sample["cut"]
            return
        if "source_frame" in event:
            event["displayed_source_frame"] = sample.get("source_frame")
            event["displayed"] = sample.get("source") == event["source"] and any(
                all(c[k] == event[k] for k in ("character", "part", "cel"))
                and c["since"] == event["source_frame"]
                for c in sample.get("cels", [])
            )
        if "until" in event and frame * self.step >= event["until"]:
            event["displayed"] = False

    def report(self):
        def coverage(events):
            return ranges((e["window"] for e in events), self.start, self.end)

        regular = coverage(e for e in self.events if e["kind"] == "regular")
        return dict(
            fps=str(self.fps),
            compare_fps=str(self.fps * self.multiple) if self.multiple > 1 else None,
            start=self.start,
            endExclusive=self.end,
            regular=regular,
            planned=coverage(self.events),
            events=self.events,
            review="pending",
            independent_review="pending",
            director_approval="pending",
        )
