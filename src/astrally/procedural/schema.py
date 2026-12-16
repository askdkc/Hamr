"""Authoring contract. Generator names own stable prototype and instance namespaces."""

from __future__ import annotations

import math
from functools import reduce
from operator import or_
from typing import Annotated, Literal

from pydantic import Field, create_model, model_validator

from astrally.direct.shot import Asset
from astrally.harness.contracts import RGB, Camera, Positive, Unit, Vec
from astrally.movie.project import Name, Record

from .generators import TYPES
from .profiles import Lathe, Packet, Sweep


class Environment(Record):
    sky: RGB = [0.38, 0.49, 0.66]
    sun_color: RGB = [1, 1, 1]
    exposure: float = Field(default=0, ge=-8, le=8)
    contrast: Literal["neutral", "medium", "high"] = "neutral"
    horizon: RGB | None = None
    sun: Vec = [0.7, -0.4, 0.8]
    power: float = Field(default=3, ge=0, le=200)
    sun_rate: float = Field(default=0, ge=-3, le=3)
    fog: Unit = 0.008
    wind: Vec = [0.4, 0, 0]


class Placement(Record):
    origin: Vec = [0, 0, 0]
    velocity_m_s: Vec = [0, 0, 0]
    parent: Name | None = None


class Solid(Record):
    type: Literal["solid.sculta"]
    source: Asset
    size_m: list[Positive] = Field(min_length=3, max_length=3)
    tolerance_m: Positive = 0.0001
    positions_m: list[Vec] = Field(default=[[0, 0, 0]], min_length=1, max_length=100000)
    color: RGB
    roughness: Unit = 0.4
    metal: Unit = 0.5


class Body(Record):
    """Centred, axis-aligned box. Proxies are audited but never exchange impulses."""

    type: Literal["physics.body"]
    size_m: list[Positive] = Field(min_length=3, max_length=3)
    mode: Literal["proxy", "dynamic", "static"] = "proxy"
    mass_kg: float = Field(default=1, ge=0.001, le=1e6)
    restitution: Unit = 0
    friction: Unit = 0.4
    gravity_m_s2: float = Field(default=9.81, ge=0, le=1000)
    hidden: bool = True
    floor_m: Annotated[float, Field(ge=-1000, le=1000)] | None = None
    color: RGB = [0.5, 0.2, 0.04]

    @model_validator(mode="after")
    def check_body(self):
        if self.mode == "static" and self.floor_m is not None:
            raise ValueError("a static body cannot fall onto a floor")
        if self.mode == "proxy" and (
            self.mass_kg != 1
            or self.restitution
            or self.friction != 0.4
            or self.gravity_m_s2 != 9.81
        ):
            raise ValueError("material and dynamics parameters require dynamic or static mode")
        return self


class Weather(Record):
    type: Literal["surface.weathering"]
    target: Name
    exposure_years: float = Field(default=50, ge=0, le=5000)
    moisture: Unit = 0.6


class Sound(Record):
    source: Name
    start: float = Field(default=0, ge=0, le=600)
    seconds: Positive
    kind: Literal["tone", "rain", "rail", "impact", "breeze", "current"] = "tone"
    frequency: Positive = 350
    gain: Unit = 0.4


# A discriminated union keeps all generator-specific constraints in world schema.
_RULES = [*dict.fromkeys(TYPES.values()), Solid, Body, Lathe, Packet, Sweep]
_PLACED = [create_model(f"Placed{rule.__name__}", __base__=(rule, Placement)) for rule in _RULES]
Generator = Annotated[reduce(or_, _PLACED, Weather), Field(discriminator="type")]


class WorldV2(Record):
    version: Literal["astrally.world/2"]
    seed: int = Field(ge=0, le=2**32 - 1)
    board: Asset | None = None
    go: Asset | None = None
    units: Literal["meters"] = "meters"
    up_axis: Literal["Z"] = "Z"
    duration: float = Field(default=4, ge=0.01, le=600)
    chunk_m: float = Field(default=16, ge=2, le=512)
    generators: dict[Name, Generator] = Field(min_length=1, max_length=256)
    environment: Environment = Environment()
    cameras: dict[Name, Camera] = Field(
        default={"main": Camera(position=[8, -15, 5], target=[0, 0, 3], lens_mm=28)},
        min_length=1,
        max_length=32,
    )
    sounds: list[Sound] = Field(default=[], max_length=64)

    def order(self):
        remaining = set(self.generators)
        while remaining:
            ready = []
            for name in sorted(remaining):
                g = self.generators[name]
                dep = g.target if isinstance(g, Weather) else g.parent
                if dep and not isinstance(self.generators.get(dep), Placement):
                    raise ValueError(f"{name}: unknown scene parent or target {dep}")
                if dep not in remaining:
                    ready.append(name)
            if not ready:
                raise ValueError("generator dependency cycle")
            yield from ready
            remaining.difference_update(ready)

    @model_validator(mode="after")
    def check_graph(self):
        if (self.board is None) != (self.go is None):
            raise ValueError("supply both a locked board and its GO file")
        if math.hypot(*self.environment.sun) < 1e-6:
            raise ValueError("invalid sun direction")
        list(self.order())
        for sound in self.sounds:
            if (
                sound.kind == "impact"
                and getattr(self.generators.get(sound.source), "mode", None) != "dynamic"
            ):
                raise ValueError("impact sounds require a dynamic body")
            if (
                not isinstance(self.generators.get(sound.source), Placement)
                or sound.start >= self.duration
            ):
                raise ValueError("sound needs a scene node and an onset inside the timeline")
        population = sum(
            len(g.sites)
            if isinstance(g, (Lathe, Sweep, Packet))
            else len(g.positions_m)
            if isinstance(g, Solid)
            else getattr(g, "count", 1)
            for g in self.generators.values()
        )
        if population > 1_000_000:
            raise ValueError("population budget exceeded")
        return self
