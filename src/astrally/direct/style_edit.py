"""Frame-addressable camera tests and cut previews for the Metal sandbox."""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field

from astrally.harness.score import Score, render
from astrally.movie.project import Name, Record, read_json

from .backends import save

LOOKS = ("enamel", "ink", "paper")


class Shot(Record):
    name: Name
    frames: int = Field(ge=1, le=600)
    look: Literal["enamel", "ink", "paper"]
    yaw: float = Field(ge=-360, le=360)
    sweep: float = Field(ge=-360, le=360)
    elevation: float = Field(ge=-80, le=80)
    distance: float = Field(ge=1.8, le=20)
    fov: float = Field(ge=10, le=110)


class Edit(Record):
    version: Literal["astrally.style-edit/1"] = "astrally.style-edit/1"
    shots: list[Shot] = Field(min_length=1, max_length=600)
    score: Score | None = None

    def ranges(self):
        result = {}
        start = 0
        for shot in self.shots:
            if shot.name in result:
                raise ValueError("duplicate shot name")
            result[shot.name] = (start, shot.frames)
            start += shot.frames
        if start > 600:
            raise ValueError("maximum edit length is 600 frames")
        return result

    def select(self, job, shot=None, frame=None):
        ranges = self.ranges()
        length = sum(s.frames for s in self.shots)
        if self.score:
            self.score.check_duration(length)
        if shot is not None and shot not in ranges:
            raise ValueError(f"unknown shot {shot}")
        start, count = ranges.get(shot, (0, length))
        if frame is not None:
            if not 0 <= frame < count:
                raise ValueError("frame outside selection")
            start, count = start + frame, 1
        elif shot is None:
            start, count = job.start, job.count
        if start + count > length:
            raise ValueError("job extends past edit")
        return job.model_copy(update=dict(start=start, count=count))

    def prepare(self, work: Path, job, out: Path):
        with (work / "camera.txt").open("w") as f:
            for s in self.shots:
                print(
                    s.frames,
                    LOOKS.index(s.look),
                    s.yaw,
                    s.sweep,
                    s.elevation,
                    s.distance,
                    s.fov,
                    file=f,
                )
        if self.score and job.count > 1:
            # Synthesize before trimming so decays survive a cut or a seek.
            track = render(self.score, sum(s.frames for s in self.shots), job.fps, 17)
            step = 48000 // job.fps
            clip = track[job.start * step : (job.start + job.count) * step]
            with wave.open(str(out / "score.wav"), "wb") as stream:
                stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
                stream.writeframes(np.rint(clip * 32767).astype("<i2").tobytes())


def create(project: Path, template: str):
    if template == "night-shift":
        edit = Edit(
            shots=[
                Shot(
                    name="wide",
                    frames=48,
                    look="enamel",
                    yaw=-38,
                    sweep=28,
                    elevation=14,
                    distance=5,
                    fov=38,
                ),
                Shot(
                    name="detail",
                    frames=36,
                    look="enamel",
                    yaw=-10,
                    sweep=20,
                    elevation=32,
                    distance=3.3,
                    fov=29,
                ),
                Shot(
                    name="return",
                    frames=60,
                    look="enamel",
                    yaw=10,
                    sweep=42,
                    elevation=7,
                    distance=4.8,
                    fov=40,
                ),
            ],
            score=Score(
                notes=[
                    dict(frame=f, midi=m, voice=v, pan=p, seconds=1.9, level=0.45)
                    for f, m, v, p in [
                        (0, 45, "velvet", -0.3),
                        (20, 64, "glass", 0.3),
                        (44, 71, "glass", -0.5),
                        (48, 52, "velvet", 0.1),
                        (66, 76, "tick", 0.4),
                        (84, 50, "velvet", -0.1),
                        (91, 69, "glass", 0.35),
                        (112, 74, "glass", -0.25),
                    ]
                ]
            ),
        )
    else:
        edit = Edit(
            shots=[
                Shot(
                    name=look,
                    frames=48,
                    look=look,
                    yaw=-22,
                    sweep=44,
                    elevation=12,
                    distance=4.6,
                    fov=40,
                )
                for look in LOOKS
            ]
        )
    save(project / "edit.json", edit.model_dump())
    return edit.ranges()


def load(project: Path):
    return Edit.model_validate(read_json(project / "edit.json"))
