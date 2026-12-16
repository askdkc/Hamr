"""Editorial cues and local motion evidence on the world edit clock."""

from __future__ import annotations

import math
from itertools import groupby
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from astrally.movie import media
from astrally.movie.project import Name, Record, Sha, Text, fingerprint, read_json, sha256
from astrally.reference_video.media import local_input, probe

from .contracts import Unit, World

RATE = 48_000


def cues(world: World) -> dict[str, Any]:
    """Plan an inspection without resolving assets, starting Blender or assigning approval."""
    shots = world.timeline()
    notes = world.score.notes if world.score else []
    rows = []
    for i, (name, shot) in enumerate(shots):
        beat = shot.beat
        frame = beat.frame if beat else (shot.start + shot.end) // 2
        row: dict[str, Any] = dict(
            shot=name,
            intent=shot.intent,
            start=shot.start,
            end=shot.end,
            beat=beat.model_dump(exclude_none=True) if beat else None,
            inspect_frame=frame,
            sample=frame * RATE // world.fps,
            score_onsets=[n.model_dump() for n in notes if n.frame == frame],
        )
        if i + 1 < len(shots):
            row["cut"] = dict(
                to=shots[i + 1][0],
                outgoing=shot.end - 1,
                incoming=shot.end,
                sample=shot.end * RATE // world.fps,
            )
        rows.append(row)
    return dict(brief=world.brief, fps=world.fps, sample_rate=RATE, shots=rows)


class CutNote(Record):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    change: Text
    preserve: Text
    region: list[Unit] | None = Field(default=None, min_length=4, max_length=4)

    @model_validator(mode="after")
    def bounds(self) -> CutNote:
        if self.start >= self.end:
            raise ValueError("empty note interval")
        if self.region:
            left, top, right, bottom = self.region
            if left >= right or top >= bottom:
                raise ValueError("expected left, top, right, bottom in preview coordinates")
        return self


class CutNotes(Record):
    version: Literal["astrally.cut-notes/1"]
    world_sha256: Sha
    preview_sha256: Sha
    notes: dict[Name, CutNote]


def preview_cues(
    source: Path, preview: Path, notes: Path | None = None, new_notes: Path | None = None
) -> dict[str, Any]:
    """Keep director feedback outside the world, media cache and review receipts."""
    video_input = local_input(preview)
    pins = dict(world_sha256=sha256(source), preview_sha256=sha256(preview))
    world = World.model_validate(read_json(source))
    sheet = cues(world)
    end = sheet["shots"][-1]["end"]
    document = (
        CutNotes.model_validate(read_json(notes))
        if notes
        else CutNotes(version="astrally.cut-notes/1", notes={}, **pins)
    )
    if (
        document.world_sha256 != pins["world_sha256"]
        or document.preview_sha256 != pins["preview_sha256"]
    ):
        raise ValueError("notes belong to a different world or preview")
    if any(note.end > end for note in document.notes.values()):
        raise ValueError("note extends beyond the cut")
    info, clock = probe(video_input)
    if len(clock.pts) != end + 1 or any(
        (pts - clock.pts[0]) * clock.tick * world.fps != i for i, pts in enumerate(clock.pts)
    ):
        raise ValueError("preview does not match the edit clock")
    video = info["video"]
    if (
        video["width"] * world.height != video["height"] * world.width
        or video.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A")
        or any(s.get("rotation") for s in video.get("side_data_list", []))
    ):
        raise ValueError("preview must preserve the original aspect and orientation")
    if sha256(source) != pins["world_sha256"] or sha256(preview) != pins["preview_sha256"]:
        raise ValueError("world or preview changed during inspection")
    if new_notes:
        with new_notes.open("x", encoding="utf-8") as stream:
            stream.write(document.model_dump_json(indent=2) + "\n")
    sheet["preview"] = {**pins, "has_audio": bool(info["audio_streams"])}
    for row in sheet["shots"]:
        row["notes"] = {}
        for name, note in document.notes.items():
            a, b = max(row["start"], note.start), min(row["end"], note.end)
            if a < b:
                row["notes"][name] = dict(
                    **note.model_dump(exclude_none=True),
                    edit_frames=[a, b],
                    local_frames=[a - row["start"], b - row["start"]],
                    samples=[a * RATE // world.fps, b * RATE // world.fps],
                )
    return sheet


def review_target(plan: dict[str, Any], cut_digest: str) -> str:
    """Keep the original digest for projects without authored beats."""
    target = [plan["art"], plan["brief"], plan["intent"], plan["world_key"], cut_digest]
    beats = [row["beat"] for row in plan["cues"]["shots"]]
    if plan.get("original_video"):
        target.append(plan["original_video"])
    if any(beats):
        target.append(beats)
    return fingerprint(target)


def region_holds(cut: Path, sheet: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Find identical adjacent RGB crops in the decoded master, resetting at every cut."""
    results = {}
    for row in sheet["shots"]:
        region = (row["beat"] or {}).get("region")
        if not region:
            continue
        left, top, right, bottom = region
        x, y = math.floor(left * width), math.floor(top * height)
        w, h = math.ceil(right * width) - x, math.ceil(bottom * height) - y
        start, end = row["start"], row["end"]
        filters = f"trim=start_frame={start}:end_frame={end},format=rgb24,crop={w}:{h}:{x}:{y}"
        args = [*media._FFMPEG, *media._input(cut), "-map", "0:v:0", "-vf", filters]
        args += ["-fps_mode", "passthrough", "-threads:v", "1", "-f", "framehash", "-"]
        lines = media._run(args).splitlines()
        hashes = [line.rsplit(",", 1)[-1].strip() for line in lines if line and line[0] != "#"]
        if len(hashes) != end - start or any(len(item) != 64 for item in hashes):
            raise ValueError(f"{row['shot']}: incomplete region hashes")
        cursor = start
        holds = []
        for _, group in groupby(hashes):
            stop = cursor + sum(1 for _ in group)
            if stop - cursor > 1:
                holds.append([cursor, stop])
            cursor = stop
        results[row["shot"]] = dict(crop_xywh=[x, y, w, h], holds=holds)
    return results
