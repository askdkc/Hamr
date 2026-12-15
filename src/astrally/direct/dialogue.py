"""Compile frame-aligned phoneme intervals into ordinary approved cel keys."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from astrally.movie.project import Name, Record, read_json, sha256

from .pose import Cel, Frame, Rig

Vowel = Literal["a", "i", "u", "e", "o", "closed"]


class Interval(Record):
    start: Frame
    end: int = Field(alias="endExclusive", gt=0)
    vowel: Vowel


class MouthCel(Cel):
    frame: Frame = 0


class Mouth(Record):
    bone: Name
    cels: dict[Vowel, MouthCel]
    intervals: list[Interval]


class Dialogue(Record):
    character: Name
    fps: int
    mouths: list[Mouth] = Field(min_length=1)


def compile_dialogue(path: Path, rig: Rig):
    digest = sha256(path)
    sheet = Dialogue.model_validate(read_json(path))
    if path.is_symlink() or sheet.character != rig.character or sheet.fps != rig.fps:
        raise ValueError("Mismatched dialogue character, path or rate")
    bones = {b.name: b for b in rig.bones}
    selected = {}
    for mouth in sheet.mouths:
        bone = bones.get(mouth.bone)
        if not bone or bone.cels or "closed" not in mouth.cels:
            raise ValueError("Use a dedicated empty mouth bone and a closed cel")
        events = {rig.start: "closed"}
        end = rig.start
        for row in mouth.intervals:
            if not end <= row.start < row.end <= rig.end or row.vowel not in mouth.cels:
                raise ValueError("Invalid, overlapping or unmapped vowel interval")
            events[row.start] = row.vowel
            end = row.end
            if end < rig.end:
                events[end] = "closed"
        track = {}
        previous = None
        for frame, vowel in sorted(events.items()):
            if vowel != previous:
                bone.cels.append(mouth.cels[vowel].model_copy(update={"frame": frame}))
                track[str(frame)] = vowel
                previous = vowel
        selected[mouth.bone] = track
    return dict(dialogue_sha256=digest, visemes=selected)
