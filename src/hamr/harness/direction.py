"""Editorial cues and local motion evidence on the world edit clock."""

from __future__ import annotations

import math
from itertools import groupby
from pathlib import Path
from typing import Any

from hamr.movie import media
from hamr.movie.project import fingerprint

from .contracts import World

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
