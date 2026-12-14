"""Versioned SI scene and shot declarations. No callable names or executable input."""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from astrally.direct.shot import Asset
from astrally.movie.project import Name, Record, Text

from .score import Score

Coordinate = Annotated[float, Field(ge=-10000, le=10000, allow_inf_nan=False)]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]
Vec = Annotated[list[Coordinate], Field(min_length=3, max_length=3)]
RGB = Annotated[list[Unit], Field(min_length=3, max_length=3)]


class Mineral(Record):
    """Two local pigments with a narrow luminous or reflective vein."""

    shade: RGB
    vein: RGB
    scale: float = Field(default=3.0, gt=0, le=80, allow_inf_nan=False)
    turbulence: float = Field(default=0.8, ge=0, le=6, allow_inf_nan=False)


class Material(Record):
    mineral: Mineral | None = None
    color: RGB | None = None
    catalog: Name | None = None
    albedo: Asset | None = None
    roughness: Unit = 0.55
    metal: Unit = 0.0
    emission: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    coat: Unit = 0.0
    transmission: Unit = 0.0
    texture_scale: Positive = 1.0
    bump_mm: Annotated[float, Field(ge=0, le=20, allow_inf_nan=False)] = 0.0

    @model_validator(mode="after")
    def input_mode(self) -> Material:
        if (self.color is None) == (self.catalog is None):
            raise ValueError("select a catalog material or a linear base color")
        if self.mineral and (self.catalog or self.albedo):
            raise ValueError("mineral requires a solid base color without an albedo image")
        if self.catalog and (
            self.albedo
            or self.texture_scale != 1
            or self.bump_mm
            or self.roughness != 0.55
            or self.metal
            or self.emission
            or self.coat
            or self.transmission
        ):
            raise ValueError("simple PBR controls do not apply to an atlas material")
        return self


class Model(Record):
    geometry: Literal["box", "sphere", "sheet", "mesh", "scene"] = "box"
    mesh: Asset | None = None
    material: Name | None = None
    position: Vec
    scale: Annotated[list[Positive], Field(min_length=3, max_length=3)]
    rotation_degrees: Vec = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    # Wind displacement in metres at peak, rotated around the object's pivot.
    wind: Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)] = 0.0
    wind_mode: Literal["translate", "flutter"] = "translate"
    velocity_m_s: Vec = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    spin_degrees_s: Vec = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    bevel_mm: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    smooth: bool = False

    @model_validator(mode="after")
    def mesh_input(self) -> Model:
        if self.wind_mode == "flutter" and (self.geometry != "sheet" or not self.wind):
            raise ValueError("flutter needs a wind-coupled sheet")
        if self.geometry == "scene":
            if not self.mesh or not self.mesh.file.lower().endswith((".sculta", ".glb")):
                raise ValueError("scene requires a pinned .sculta or .glb file")
            if self.material is not None or self.bevel_mm or self.smooth:
                raise ValueError("scene materials and surface settings belong to the source")
        elif self.material is None:
            raise ValueError("expected a world material")
        if (self.mesh is not None) != (self.geometry in ("mesh", "scene")):
            raise ValueError("mesh geometry requires exactly one pinned mesh asset")
        if "smooth" not in self.model_fields_set:
            self.smooth = self.geometry == "sphere" or self.wind_mode == "flutter"
        return self


class Light(Record):
    kind: Literal["area", "sun"]
    position: Vec
    target: Vec
    color: RGB
    power: Annotated[float, Field(ge=0, le=200000, allow_inf_nan=False)]
    size: Positive = 2.0

    @model_validator(mode="after")
    def distance(self) -> Light:
        if math.dist(self.position, self.target) < 0.0001:
            raise ValueError("light target equals position")
        if self.kind == "sun" and self.size > 90:
            raise ValueError("Sun size is angular diameter in degrees (0–90)")
        return self


Lens = Annotated[float, Field(ge=14, le=250, allow_inf_nan=False)]


class Camera(Record):
    position: Vec
    target: Vec
    position_end: Vec | None = None
    target_end: Vec | None = None
    lens_mm: Lens = 50.0
    end_lens_mm: Lens | None = None
    f_stop: Annotated[float, Field(ge=0, le=40, allow_inf_nan=False)] = 0.0
    focus_m: Positive | None = None
    end_focus_m: Positive | None = None
    ease: bool = False

    @model_validator(mode="after")
    def endpoints(self) -> Camera:
        if not self.f_stop and (self.focus_m is not None or self.end_focus_m is not None):
            raise ValueError("focus distances require a positive f_stop")
        # A straight motion from offset a to b must never cross its look point.
        a = [x - y for x, y in zip(self.position, self.target, strict=True)]
        b = [
            x - y
            for x, y in zip(
                self.position_end or self.position, self.target_end or self.target, strict=True
            )
        ]
        d = [y - x for x, y in zip(a, b, strict=True)]
        n = sum(v * v for v in d)
        u = min(1.0, max(0.0, -sum(x * v for x, v in zip(a, d, strict=True)) / n)) if n else 0.0
        if math.hypot(*(x + u * v for x, v in zip(a, d, strict=True))) < 0.005:
            raise ValueError("camera path crosses its look point")
        return self


class Wind(Record):
    direction: Vec
    start: int = Field(ge=0, le=599)
    peak: int = Field(ge=1, le=599)
    end: int = Field(ge=2, le=599)
    intensity: Unit = 1.0

    @model_validator(mode="after")
    def envelope(self) -> Wind:
        if not self.start < self.peak < self.end or math.hypot(*self.direction) < 1e-5:
            raise ValueError("wind needs a direction and ordered start, peak and end frames")
        return self


class Beat(Record):
    """The moment to judge in playback. Frame numbers use the absolute edit clock."""

    frame: int = Field(ge=0, le=599)
    focus: Text
    motion: Text
    sound: Text
    bridge: Text | None = None
    region: Annotated[list[Unit], Field(min_length=4, max_length=4)] | None = None

    @model_validator(mode="after")
    def bounds(self) -> Beat:
        if self.region:
            left, top, right, bottom = self.region
            if left >= right or top >= bottom:
                raise ValueError("region needs ordered left, top, right, bottom edges")
        return self


class Shot(Record):
    start: int = Field(ge=0, le=599)
    end: int = Field(ge=2, le=600)
    camera: Name
    models: Annotated[list[Name], Field(min_length=1, max_length=128)] | None = None
    lights: Annotated[list[Name], Field(min_length=1, max_length=12)] | None = None
    intent: Text
    beat: Beat | None = None


class Finish(Record):
    exposure: float = Field(default=0.0, ge=-32, le=32, allow_inf_nan=False)
    bloom: Unit = 0.0
    contrast: bool = False
    denoise: bool = False


class World(Record):
    version: Literal["astrally.world/1"]
    brief: Text
    board: Asset | None = None
    original_video: Asset | None = None
    seed: int = Field(default=1, ge=0, le=2**31 - 1)
    fps: Literal[12, 24, 25, 30, 48, 50, 60] = 24
    width: int = Field(default=768, ge=64, le=1920, multiple_of=2)
    height: int = Field(default=432, ge=64, le=1080, multiple_of=2)
    samples: int = Field(default=24, ge=1, le=256)
    finish: Finish = Field(default_factory=Finish)
    sky: RGB = Field(default_factory=lambda: [0.11, 0.16, 0.26])
    sky_power: Annotated[float, Field(ge=0, le=10, allow_inf_nan=False)] = 0.3
    wind: Wind | None = None
    score: Score | None = None
    materials: dict[Name, Material] = Field(default_factory=dict, max_length=96)
    models: dict[Name, Model] = Field(min_length=1, max_length=128)
    lights: dict[Name, Light] = Field(min_length=1, max_length=12)
    cameras: dict[Name, Camera] = Field(min_length=1, max_length=24)
    shots: dict[Name, Shot] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def dependencies(self) -> World:
        if self.models.keys() & self.lights.keys():
            raise ValueError("scene object and light names must be disjoint")
        for m in self.models.values():
            if m.material is not None and m.material not in self.materials:
                raise ValueError(f"unknown material {m.material}")
        end = 0
        directed = any(s.beat for s in self.shots.values())
        for index, (shot_id, s) in enumerate(self.timeline()):
            if s.start != end or s.end < s.start + 2:
                raise ValueError(f"{shot_id}: cuts must be contiguous from frame zero")
            if directed:
                if not s.beat or not s.start <= s.beat.frame < s.end:
                    raise ValueError(f"{shot_id}: each shot needs a beat inside its frame range")
                if index + 1 < len(self.shots) and not s.beat.bridge:
                    raise ValueError(f"{shot_id}: describe the bridge into the next shot")
                if index + 1 == len(self.shots) and s.beat.bridge:
                    raise ValueError(f"{shot_id}: omit the bridge on the final shot")
            if s.camera not in self.cameras:
                raise ValueError(f"{shot_id}: unknown camera")
            for selected, names in ((s.models, self.models), (s.lights, self.lights)):
                if selected is not None and (
                    len(set(selected)) != len(selected) or not set(selected) <= names.keys()
                ):
                    raise ValueError(f"{shot_id}: repeated or unknown world member")
            end = s.end
        if self.wind and self.wind.end >= end:
            raise ValueError("wind ends outside the world clock")
        if self.score:
            self.score.check_duration(end)
        if end * self.width * self.height > 160_000_000:
            raise ValueError("world exceeds the local frame/pixel budget")
        return self

    def timeline(self) -> list[tuple[str, Shot]]:
        return sorted(self.shots.items(), key=lambda row: row[1].start)
