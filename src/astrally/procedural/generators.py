"""Typed, reusable construction rules for the world compiler."""

from math import atan2, cos, hypot, prod, sin, tau
from typing import Annotated, Literal

from pydantic import Field, model_validator

from astrally.harness.contracts import Positive, Vec
from astrally.movie.project import Record

from .architecture import district, gothic
from .botany import canopy, falling_drop, habit, litter, thickets
from .railway import station, train
from .schooling import sardine, school_cloud
from .shapes import Mesh, grid

Extent = Annotated[list[Positive], Field(min_length=3, max_length=3)]
Footprint = Annotated[
    list[Annotated[float, Field(ge=0, le=1000)]], Field(min_length=2, max_length=2)
]


class District(Record):
    type: Literal["architecture.district"]
    blocks: int = Field(default=5, ge=1, le=32)
    floors: int = Field(default=7, ge=3, le=24)
    bays: int = Field(default=4, ge=2, le=12)
    lit: float = Field(default=0.36, ge=0, le=1)


class Gothic(Record):
    ivy: bool = False
    ruin_fraction: float = Field(default=0, ge=0, le=0.8)
    type: Literal["architecture.gothic"]
    length_m: float = Field(default=36, ge=8, le=300)
    width_m: float = Field(default=18, ge=6, le=100)
    vault_height_m: float = Field(default=17, ge=6, le=100)
    bay_count: int = Field(default=6, ge=1, le=48)
    material: Literal["limestone", "sandstone"] = "limestone"

    @model_validator(mode="after")
    def spacing(self):
        if self.length_m / self.bay_count < 2:
            raise ValueError("Gothic bays need at least two metres of clearance")
        return self


class Forest(Record):
    type: Literal["ecology.temperate"]
    leaf_blades: bool = False
    undergrowth: bool = False
    forms: int = Field(default=1, ge=1, le=4)
    area_m2: float = Field(default=3600, ge=1, le=1000000)
    age_years: float = Field(default=100, ge=1, le=600)
    count: int = Field(default=120, ge=1, le=100000)
    exclude_m: Footprint = Field(default_factory=lambda: [0, 0])


class Terrain(Record):
    type: Literal["terrain.heightfield"]
    size_m: Positive = 100
    relief_m: float = Field(default=2, ge=0, le=100)
    resolution: int = Field(default=32, ge=4, le=256)
    flat_m: Footprint = Field(default_factory=lambda: [0, 0])


class Station(Record):
    fittings: bool = False
    approach_m: float = Field(default=0, ge=0, le=500)
    type: Literal["transport.station"]
    length_m: float = Field(default=60, ge=8, le=500)
    platform_width_m: float = Field(default=5, ge=2, le=20)
    gauge_m: float = Field(default=1.435, ge=1, le=1.8)


class Train(Record):
    interior: bool = False
    type: Literal["mechanical.train"]
    cars: int = Field(default=2, ge=1, le=24)
    car_length_m: float = Field(default=18, ge=12, le=26)
    gauge_m: float = Field(default=1.435, ge=1, le=1.8)


class Path(Record):
    type: Literal["path.road", "path.waterway"]
    points: list[Vec] = Field(
        default_factory=lambda: [[0, -20, 0], [0, 20, 0]], min_length=2, max_length=1024
    )
    width_m: float = Field(default=6, ge=0.25, le=100)

    @model_validator(mode="after")
    def check_bends(self):
        _sections(self)
        return self


class Water(Record):
    type: Literal["water.surface"]
    size_m: Positive = 100
    amplitude_m: float = Field(default=0.16, ge=0, le=2)
    period_s: float = Field(default=3, ge=0.25, le=60)


class Rain(Record):
    type: Literal["particles.rain"]
    count: int = Field(default=1000, ge=1, le=100000)
    width_m: Positive = 35
    length_m: Positive = 60
    height_m: Positive = 10
    speed_m_s: float = Field(default=7, gt=0, le=15)


class Dust(Rain):
    type: Literal["particles.dust"]
    speed_m_s: float = Field(default=0.25, gt=0, le=15)


class School(Record):
    tail_hz: float = Field(default=0, ge=0, le=15)
    tail_phase: float = Field(default=0, ge=-100, le=100)
    strands: bool = False
    variants: int = Field(default=1, ge=1, le=5)
    type: Literal["fauna.school"]
    count: int = Field(default=100000, ge=1, le=500000)
    length_m: float = Field(default=0.22, ge=0.05, le=3)
    speed_m_s: float = Field(default=1, gt=0, le=20)
    size_m: Extent = Field(default_factory=lambda: [36, 18, 10])


def _fish(length, detailed):
    body = Mesh()
    # Lengthwise sections model the narrow peduncle and deeper silver forebody.
    n = 7 if detailed else 4
    sections = (
        [(-0.36, 0.21), (-0.1, 0.92), (0.22, 1), (0.4, 0.67), (0.5, 0.11)]
        if detailed
        else [(-0.36, 0.18), (0.14, 1), (0.5, 0.13)]
    )
    body.loft(
        [
            [
                (
                    x * length,
                    0.066 * r * length * cos(tau * i / n),
                    0.12 * r * length * sin(tau * i / n),
                )
                for i in range(n)
            ]
            for x, r in sections
        ]
    )
    for sign in (-1, 1):
        body.stem(
            (-0.34 * length, 0, 0),
            (-0.5 * length, 0, sign * 0.135 * length),
            0.029 * length,
            0.006 * length,
            4,
        )
    if detailed:
        body.stem(
            (0.04 * length, 0, 0.092 * length),
            (-0.06 * length, 0, 0.175 * length),
            0.036 * length,
            0.005 * length,
            4,
        )
    return body


def _school_slots(g, s, body, amplitude, period):
    """Jitter within cells whose swept envelopes remain disjoint at all times.

    Fish share X speed. Phase varies with Y alone, so the relative oscillation
    in Y is at most 2A*gradient*abs(delta_y). If that fails to separate a
    pair, the same gradient bounds the additional Z clearance needed.
    """
    depth = s.size_m[1]
    gradient = min(4 / depth, 0.09 / amplitude)
    sine = sin(atan2(amplitude * tau / period, s.speed_m_s))
    max_scale = 1.2
    dx = 2 * max_scale * max(hypot(x, y) for x, y, z in body)
    dy = 2 * max_scale * max(abs(x) * sine + abs(y) for x, y, z in body)
    dy /= 1 - 2 * amplitude * gradient
    z_values = [v[2] for v in body]
    dz = max_scale * (max(z_values) - min(z_values)) + 0.6 * amplitude * gradient * dy
    if s.tail_hz:
        dx += 0.11 * s.length_m * max_scale
        dy += 0.11 * s.length_m * max_scale / (1 - 2 * amplitude * gradient)
    clearance = [v * 1.01 for v in (dx, dy, dz)]
    if s.strands:
        yield from school_cloud(g, s, clearance, gradient)
        return
    # Aim for spare cells to avoid lattice artefacts in moderately dense schools.
    room = prod(s.size_m) * tau / 12
    stretch = max(1.0, (room / (2 * s.count * prod(clearance))) ** (1 / 3))
    counts = [
        max(1, int(size / (gap * stretch))) for size, gap in zip(s.size_m, clearance, strict=True)
    ]
    if prod(counts) < s.count:
        raise ValueError("increase school size_m to avoid fish collisions")
    step = [size / n for size, n in zip(s.size_m, counts, strict=True)]
    jitter = [max(0.0, (d - gap) / 2) for d, gap in zip(step, clearance, strict=True)]
    used = set()
    for _ in range(s.count):
        for _attempt in range(128):
            cell = tuple(g.rng.randrange(n) for n in counts)
            if cell in used:
                continue
            u, v, w = [(2 * i + 1) / n - 1 for i, n in zip(cell, counts, strict=True)]
            if u * u + v * v + w * w > 1:
                continue
            used.add(cell)
            break
        else:
            raise ValueError("increase school size_m to avoid fish collisions")
        position = [
            (i + 0.5) * d - size * 0.5 + g.rng.uniform(-j, j)
            for i, d, size, j in zip(cell, step, s.size_m, jitter, strict=True)
        ]
        yield position, position[1] * gradient


def school(g, s):
    length = s.length_m
    coarse = _fish(length, False)
    amplitude = 0.95 * length
    period = 3.8
    envelope = coarse.vertices.copy()
    names = []
    for i in range(min(s.count, s.variants)):
        body, colors = sardine(length, i) if s.tail_hz else (_fish(length, True), None)
        envelope.extend(body.vertices)
        model = body if g.detail else coarse
        motion = dict(kind="school", speed=s.speed_m_s, amplitude=amplitude, period=period)
        if s.tail_hz:
            motion.update(
                length=length, beat_hz=s.tail_hz * (1 - 0.028 * i), offset=s.tail_phase + i * 2.4
            )
        name = "fish" if not i else f"fish{i}"
        names.append(name)
        model.register(
            g,
            name,
            [0.29, 0.48, 0.56],
            roughness=0.29 + 0.036 * i,
            metal=0.48 - 0.07 * i,
            surface="scales" if s.tail_hz else None,
            smooth=True,
            motion=motion,
            colors=colors if g.detail else None,
            lod=coarse.geometry() if g.detail else None,
        )
    for i, (position, phase) in enumerate(_school_slots(g, s, envelope, amplitude, period)):
        g.place(names[i % len(names)], position, scale=g.rng.uniform(0.8, 1.2), phase=phase)


def particles(g, s):
    rain = isinstance(s, Rain) and not isinstance(s, Dust)
    mesh = Mesh()
    if rain:
        falling_drop(mesh)
    else:
        mesh.crown((0, 0, 0), (0.008, 0.008, 0.008), 4)
    motion = dict(
        kind="rain" if rain else "sway",
        speed=s.speed_m_s,
        amplitude=s.height_m if rain else s.speed_m_s,
        period=tau,
    )
    mesh.register(
        g,
        "drop" if rain else "mote",
        [0.55, 0.72, 0.77],
        roughness=0.09,
        emission=0.12 if rain else 0.15,
        transmission=0.93 if rain else 0.0,
        motion=motion,
    )
    rand = g.rng.uniform
    for _ in range(s.count):
        p = [
            rand(-0.5, 0.5) * s.width_m,
            rand(-0.5, 0.5) * s.length_m,
            s.height_m if rain else rand(0, s.height_m),
        ]
        g.place("drop" if rain else "mote", p, scale=rand(0.5, 1.5), phase=rand(0, tau))


def surface(g, s):
    # Short cross-swell is baked into the shared surface. Long waves use the world clock.
    def ripple(x, y):
        return s.amplitude_m * (0.21 * cos(1.75 * y - 0.2 * x) + 0.08 * sin(x + 2.2 * y))

    n = max(12, min(192, int(s.size_m * 1.6)))
    mesh = grid(
        lambda x, y: (s.size_m * x, s.size_m * y), ripple, n if g.detail else max(8, n // 3)
    )
    mesh.register(
        g,
        "water",
        [0.025, 0.18, 0.22],
        roughness=0.12,
        transmission=0.77,
        surface="water",
        smooth=True,
        motion=dict(kind="wave", amplitude=s.amplitude_m, speed=0.0, period=s.period_s),
    )
    g.place("water", [0, 0, 0])


def terrain(g, s):
    waves = [(g.rng.random() * tau, g.rng.random() * tau) for _ in range(6)]

    def elevation(x, y):
        outside = max(0.0, abs(x) - s.flat_m[0] / 2, abs(y) - s.flat_m[1] / 2)
        if not any(s.flat_m):
            outside = s.size_m
        u = min(1.0, outside / (0.1 * s.size_m))
        level = 0.0
        for i, (a, b) in enumerate(waves):
            k = 2**i
            level += sin(x * k * 10 / s.size_m + a) * cos(y * k * 12 / s.size_m + b) / k
        return s.relief_m * 0.5 * level * u * u * (3 - 2 * u)

    m = grid(
        lambda x, y: (s.size_m * x, s.size_m * y),
        elevation,
        s.resolution if g.detail else max(4, s.resolution // 4),
    )
    m.register(g, "earth", [0.112, 0.141, 0.067], roughness=0.95, smooth=True, surface="ballast")
    g.place("earth", [0, 0, 0])


def _oak(detail, blades=False, variant=0):
    trunk = Mesh()
    leaves = Mesh()
    trunk.stem((0, 0, -0.025), (0, 0, 0.86), 0.031, 0.005)
    if not detail:
        leaves.crown((0, 0, 0.8), (0.19, 0.18, 0.24))
        return trunk, leaves
    for i in range(7):
        angle = tau * i / 7
        u, v = cos(angle), sin(angle)
        elbow = (u * 0.053, v * 0.053, 0.013)
        trunk.stem((0, 0, 0.085), elbow, 0.022, 0.013, n=9)
        trunk.stem(elbow, (u * 0.14 + v * 0.027, v * 0.14 - u * 0.027, -0.006), 0.014, 0.004, n=10)
        for side in (-1, 1):
            trunk.stem(
                elbow,
                (u * 0.09 + side * v * 0.029, v * 0.09 - side * u * 0.029, -0.002),
                0.009,
                0.003,
                n=4,
            )
    for i in range(12):
        angle = 2.4 * i + variant * 0.53
        u, v = cos(angle), sin(angle)
        z = 0.29 + i * 0.043
        span = (0.16 - 0.008 * i) * (1 + 0.24 * sin(variant * 5.2 + i))
        elbow = (u * span * 0.7, v * span * 0.7, z + 0.13)
        end = (u * span, v * span, z + 0.22)
        trunk.stem((0, 0, z), elbow, 0.016, 0.009, n=9)
        trunk.stem(elbow, end, 0.009, 0.003, n=5)
        if blades:
            canopy(leaves, end, 0.105, angle)
        else:
            leaves.crown(end, (0.089, 0.092, 0.13), 5)
        fork = (end[0] + v * 0.075, end[1] - u * 0.075, z + 0.19)
        trunk.stem(elbow, fork, 0.007, 0.002, n=4)
        if blades:
            canopy(leaves, fork, 0.079, angle + 1.3)
        else:
            leaves.crown(fork, (0.062, 0.061, 0.095), 5)
    return trunk, leaves


def forest(g, s):
    height = 2 + 18 * (1 - 0.986**s.age_years)
    names = []
    for variant in range(min(s.forms, s.count)):
        trunk, leaves = _oak(g.detail, s.leaf_blades, variant)
        trunk_lod, leaves_lod = _oak(False)
        if s.forms > 1:
            for m in (trunk, leaves, trunk_lod, leaves_lod):
                habit(m, variant)
        tag = str(variant) if variant else ""
        trunk.register(
            g,
            "oak" + tag,
            [0.12, 0.064, 0.034],
            roughness=0.93,
            surface="bark",
            smooth=True,
            lod=trunk_lod.geometry() if g.detail else None,
        )
        green = [
            [0.067, 0.175, 0.032],
            [0.099, 0.186, 0.023],
            [0.031, 0.115, 0.035],
            [0.115, 0.198, 0.021],
        ]
        leaves.register(
            g,
            "leaves" + tag,
            green[variant],
            roughness=0.83,
            surface="leaf",
            motion=dict(kind="sway", speed=0.0, amplitude=0.016, period=4.5 + 0.35 * variant),
            lod=leaves_lod.geometry() if g.detail else None,
        )
        names.append(("oak" + tag, "leaves" + tag))
    if s.leaf_blades and g.detail:
        soil = Mesh()
        litter(soil)
        soil.register(g, "humus", [0.098, 0.068, 0.022], surface="bark")
    radius = 0.5 * s.area_m2**0.5
    rand = g.rng.uniform
    # Uniform proposal, sparse grid for root-collar clearance.
    step = height * 0.09
    cells = {}
    plots = []
    for _ in range(s.count):
        for _attempt in range(256):
            x, y = rand(-radius, radius), rand(-radius, radius)
            if abs(x) < s.exclude_m[0] / 2 and abs(y) < s.exclude_m[1] / 2:
                continue
            i, j = int(x // step), int(y // step)
            if all(
                hypot(a - x, b - y) > step
                for u in range(i - 1, i + 2)
                for v in range(j - 1, j + 2)
                for a, b in cells.get((u, v), ())
            ):
                cells.setdefault((i, j), []).append((x, y))
                break
        else:
            raise ValueError("tree planting area exhausted, reduce count or exclude_m")
        plots.append((x, y))
        yaw = rand(0, tau)
        size = height * rand(0.42, 1.07)
        if s.leaf_blades and g.detail:
            g.place("humus", [x, y, 0], scale=size, yaw=yaw + 0.3)
        for name in names[(len(plots) - 1) % len(names)]:
            g.place(name, [x, y, 0], scale=size, yaw=yaw, phase=0.2 * x + 0.14 * y)
    if g.detail and s.undergrowth:
        thickets(g, plots)


def _sections(s):
    normals = []
    for a, b in zip(s.points[:-1], s.points[1:], strict=True):
        x, y = b[0] - a[0], b[1] - a[1]
        d = hypot(x, y)
        if d < 1e-5:
            raise ValueError("path needs distinct XY stations")
        normals.append((-y / d, x / d))
    sections = []
    for p, a, b in zip(s.points, [normals[0], *normals], [*normals, normals[-1]], strict=True):
        dot = 1 + a[0] * b[0] + a[1] * b[1]
        if dot < 0.25:
            raise ValueError("path bend too sharp, insert points")
        sections.append((*p, (a[0] + b[0]) / dot, (a[1] + b[1]) / dot))
    return sections


def path(g, s):
    sections = _sections(s)
    r = s.width_m / 2

    def strip(name, profile, color, **kwargs):
        m = Mesh()
        m.loft([[(x + u * d, y + v * d, z + h) for d, h in profile] for x, y, z, u, v in sections])
        m.register(g, name, color, **kwargs)
        g.place(name, [0, 0, 0])

    if s.type == "path.road":
        strip(
            "asphalt",
            [
                (-r, -0.18 - r * 0.02),
                (r, -0.18 - r * 0.02),
                (r, -r * 0.02),
                (0, 0),
                (-r, -r * 0.02),
            ],
            [0.077, 0.084, 0.10],
            roughness=0.57,
        )
        if g.detail:
            for i, d in enumerate((-0.9 * r, 0, 0.9 * r)):
                h = -0.02 * abs(d)
                w = min(0.055, 0.035 * r)
                strip(
                    f"paint{i}",
                    [
                        (d - w, h - 0.005),
                        (d + w, h - 0.005),
                        (d + w, h + 0.005),
                        (d - w, h + 0.005),
                    ],
                    [0.75, 0.75, 0.62] if i != 1 else [0.92, 0.54, 0.07],
                )
    else:
        strip(
            "channel",
            [(-r, 0), (-0.66 * r, -0.35 * r), (0.66 * r, -0.35 * r), (r, 0)],
            [0.055, 0.23, 0.29],
            roughness=0.09,
            transmission=0.72,
        )
        for i, d in enumerate((-1, 1)):
            profile = [
                (0.66 * r, -0.35 * r),
                (1.5 * r, -0.35 * r),
                (1.5 * r, 0.24 * r),
                (1.24 * r, 0.24 * r),
            ]
            if d < 0:
                profile.reverse()
            strip(f"bank{i}", [(d * x, z) for x, z in profile], [0.129, 0.16, 0.078])


_BUILD = {
    Gothic: gothic,
    District: district,
    Station: station,
    Train: train,
    Forest: forest,
    School: school,
    Terrain: terrain,
    Path: path,
    Water: surface,
    Rain: particles,
    Dust: particles,
}
TYPES = {tag: model for model in _BUILD for tag in model.model_fields["type"].annotation.__args__}


def generate(g, spec):
    _BUILD[TYPES[spec.type]](g, spec)
