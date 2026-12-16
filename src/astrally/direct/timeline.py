"""Compile authored frames to exact 120 Hz keys. Delivery samples never drive physics."""

from dataclasses import dataclass

from .backends import Data
from .pose import Rig

MOTION_HZ = 120
PHYSICS_HZ = 240
RATES = (24, 30, 60, 120)


@dataclass(frozen=True)
class Timeline:
    source: int
    output: int
    start: int
    end: int

    def __post_init__(self):
        if self.source not in RATES or self.output not in RATES or self.end <= self.start:
            raise ValueError("Native clock requires 24, 30, 60 or 120 fps and a positive duration")
        for n in (self.start, self.end):
            if n * self.output % self.source or n * self.output // self.source > 1000000:
                raise ValueError("Shot boundaries must land exactly on the delivery clock")

    def tick(self, frame: int) -> int:
        return frame * (MOTION_HZ // self.source)

    def display(self, tick: int) -> int:
        return (tick + self.stride - 1) // self.stride

    @property
    def stride(self) -> int:
        return MOTION_HZ // self.output

    @property
    def frames(self) -> range:
        return range(self.display(self.tick(self.start)), self.display(self.tick(self.end)))

    def info(self) -> Data:
        return dict(
            source_fps=self.source,
            source_start=self.start,
            source_end=self.end,
            motion_hz=MOTION_HZ,
            physics_hz=PHYSICS_HZ,
            output_fps=self.output,
        )

    def tracks(self, tracks) -> None:
        for track in tracks:
            if isinstance(track, list):
                for key in track:
                    key.frame = self.tick(key.frame)

    def compile_rig(self, rig: Rig) -> None:
        tracks = [rig.x, rig.y]
        for bone in rig.bones:
            tracks.append(bone.angle)
            if bone.ik:
                tracks.extend((bone.ik.x, bone.ik.y))
            self.tracks([bone.cels])
            displayed = [self.display(c.frame) for c in bone.cels]
            if len(set(displayed)) != len(displayed) or (
                displayed and displayed[-1] >= self.frames.stop
            ):
                raise ValueError(f"Output clock loses approved cels on {bone.name}")
        for lock in rig.hair:
            tracks.extend((lock.wind_x, lock.wind_y))
        self.tracks(tracks)
        rig.start, rig.end, rig.fps = self.tick(self.start), self.tick(self.end), MOTION_HZ
