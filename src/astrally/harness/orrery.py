"""Solstice, an original clockwork armillary for Astrally's world harness.

Dimensions in the workshop below are millimetres. The export boundary converts
each vertex and pivot to metres. Parts sharing a spindle use the same pivot and
angular rate, so the harness can evaluate any shot without a prior simulation.
"""

from __future__ import annotations

import json
from math import cos, pi, sin, tau
from pathlib import Path
from random import Random
from typing import Any

from astrally.movie.project import sha256

from .contracts import World
from .score import theme

Point = tuple[float, float, float]
Origin = (0.0, 0.0, 0.0)
Hub = (0.0, 0.0, 375.0)
Data = dict[str, Any]


def _metres(p: Point) -> list[float]:
    return [round(v * 0.001, 8) for v in p]


def _radial(radius: float, angle: float, z: float = 0) -> Point:
    return radius * cos(angle), radius * sin(angle), z


class _Mesh:
    """One editable mesh per finish and moving assembly."""

    def __init__(self) -> None:
        self.points: list[Point] = []
        self.faces: list[tuple[int, ...]] = []

    def _band(self, first: int, last: int, n: int) -> None:
        for i in range(n):
            j = (i + 1) % n
            self.faces.append((first + i, first + j, last + j, last + i))

    def turn(
        self,
        profile: list[tuple[float, float]],
        center: Point = Origin,
        n: int = 112,
        *,
        loop: bool = False,
        axis: str = "z",
        flutes: int = 0,
    ) -> None:
        """Turn a section in ascending Z, or a closed counter-clockwise section."""
        x, y, z = center
        start = len(self.points)
        for k, (radius, height) in enumerate(profile):
            for j in range(n):
                a = tau * j / n
                r = radius + (1.45 * cos(flutes * a) if flutes else 0)
                s, t = r * cos(a), r * sin(a)
                if axis == "x":
                    self.points.append((x + height, y + s, z + t))
                elif axis == "y":
                    self.points.append((x + s, y - height, z + t))
                else:
                    self.points.append((x + s, y + t, z + height))
            if k:
                self._band(start + (k - 1) * n, start + k * n, n)
        last = len(self.points) - n
        if loop:
            self._band(last, start, n)
            return
        for a, b in ((start, profile[0][1]), (last, profile[-1][1])):
            idx = len(self.points)
            if axis == "x":
                self.points.append((x + b, y, z))
            elif axis == "y":
                self.points.append((x, y - b, z))
            else:
                self.points.append((x, y, z + b))
            for j in range(n):
                p, q = a + j, a + (j + 1) % n
                self.faces.append((idx, q, p) if a == start else (idx, p, q))

    def sphere(self, center: Point, r: float, n: int = 24) -> None:
        x, y, z = center
        start = len(self.points)
        for k in range(1, n // 2):
            a = tau * k / n
            for i in range(n):
                u, v, w = _radial(r * sin(a), tau * i / n, -r * cos(a))
                self.points.append((x + u, y + v, z + w))
            if k > 1:
                self._band(start + (k - 2) * n, start + (k - 1) * n, n)
        pole = len(self.points)
        self.points.extend([(x, y, z - r), (x, y, z + r)])
        for i in range(n):
            j = (i + 1) % n
            self.faces.extend(
                [(pole, start + j, start + i), (pole + 1, pole - n + i, pole - n + j)]
            )

    def ring(
        self,
        radius: float,
        gauge: float,
        z: float = 0,
        *,
        n: int = 144,
        center: Point = Origin,
        axis: str = "z",
    ) -> None:
        self.turn(
            [
                (radius + gauge * cos(tau * k / 10), z + gauge * sin(tau * k / 10))
                for k in range(10)
            ],
            center,
            n,
            loop=True,
            axis=axis,
        )

    def mark(
        self,
        a: float,
        inner: float,
        outer: float,
        half_width: float,
        z: float,
        relief: float = 0.45,
        *,
        diamond: bool = False,
        plane: str = "z",
    ) -> None:
        """Raised or flush inlay, tapered to four points when requested."""
        m = (inner + outer) * 0.5
        w = half_width
        path = (
            [(inner, 0), (m, -w), (outer, 0), (m, w)]
            if diamond
            else [(inner, -w), (outer, -w), (outer, w), (inner, w)]
        )
        start = len(self.points)
        for h in (z, z + relief):
            for r, t in path:
                x, y = r * cos(a) - t * sin(a), r * sin(a) + t * cos(a)
                self.points.append((x, y, h) if plane == "z" else (x, -h, y))
        self._band(start, start + 4, 4)
        self.faces.extend(
            [(start + 3, start + 2, start + 1, start), (start + 4, start + 5, start + 6, start + 7)]
        )

    def star(self, x: float, y: float, z: float, r: float, points: int = 8) -> None:
        """A compass inlay cut from sheet brass."""
        start = len(self.points)
        self.points.append((x, y, z + 0.32))
        n = 2 * points
        for i in range(n):
            radius = r * (0.23 if i % 2 else (0.62 if points == 8 and i % 4 else 1))
            u, v, _ = _radial(radius, tau * i / n)
            self.points.append((x + u, y + v, z))
        for i in range(n):
            self.faces.append((start, start + 1 + i, start + 1 + (i + 1) % n))

    def yoke(self, r: float, tilt: float) -> None:
        """An arc at constant radius clears the smaller mechanism below it.

        In ring space start at the inverse-tilted north pole, so the first
        socket stays on the fixed vertical shaft as the assembly precesses.
        """
        origin = len(self.points)
        for k in range(33):
            b = (tilt + (90 - tilt) * k / 32) * pi / 180
            for j in range(8):
                a = tau * j / 8
                rho = r + 1.9 * sin(a)
                self.points.append((-1.9 * cos(a), rho * sin(b), rho * cos(b)))
            if k:
                self._band(origin + (k - 1) * 8, origin + k * 8, 8)
        self.faces.extend(
            [
                tuple(range(origin + 7, origin - 1, -1)),
                tuple(range(len(self.points) - 8, len(self.points))),
            ]
        )
        angle = tilt * pi / 180
        self.sphere((0, r * sin(angle), r * cos(angle)), 6.5, 20)
        self.sphere((0, r, 0), 5.2, 20)


class _Workshop:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.models: dict[str, Data] = {}

    def set(
        self,
        name: str,
        mesh: _Mesh,
        paint: str,
        *,
        position: Point = Origin,
        rotation: Point = Origin,
        spin: float = 0,
        smooth: bool = True,
        bevel: float = 0,
    ) -> None:
        path = self.folder / f"{name}.json"
        packet = dict(
            version="astrally.world-mesh/1",
            vertices=[_metres(p) for p in mesh.points],
            faces=mesh.faces,
        )
        with path.open("x", encoding="utf-8") as stream:
            json.dump(packet, stream, separators=(",", ":"), allow_nan=False)
        self.models[name] = dict(
            geometry="mesh",
            material=paint,
            position=_metres(position),
            rotation_degrees=list(rotation),
            spin_degrees_s=[0, 0, spin],
            smooth=smooth,
            bevel_mm=bevel,
            scale=[1, 1, 1],
            mesh=dict(file="assets/" + path.name, sha256=sha256(path)),
        )


def _pedestal(w: _Workshop) -> None:
    case, gold, wires, engraving = _Mesh(), _Mesh(), _Mesh(), _Mesh()
    case.turn(
        [
            (166, 0),
            (176, 2),
            (181, 6),
            (182, 8),
            (182, 14),
            (179, 18),
            (163, 21),
            (161, 27),
            (155, 31),
            (149, 33),
            (149, 44),
            (154, 46),
            (154, 50),
            (148, 54),
            (142, 55),
            (141, 55.5),
        ]
    )
    gold.turn([(171, 18), (172, 19), (171, 22), (169, 23), (153, 24), (150, 28)])
    gold.turn([(153, 30), (154, 31), (154, 32), (151, 33), (150, 34)])
    gold.turn([(151, 34), (151, 44)], n=384, flutes=64)
    gold.turn([(151, 43), (154, 44), (156, 46), (156, 47), (155, 48), (145, 49)])
    # A fluted stem and two small turned collars under the main bearing.
    gold.turn(
        [
            (84, 55),
            (85, 57),
            (82, 61),
            (70, 63),
            (68, 66),
            (65, 68),
            (56, 70),
            (55, 73),
            (47, 76),
            (31, 86),
            (23, 97),
            (22, 103),
            (24, 105),
            (27, 107),
            (27, 111),
            (22, 114),
            (19, 117),
            (18, 131),
            (14, 136),
        ]
    )
    case.turn(
        [(58, 69), (60, 70), (59, 74), (53, 75), (41, 77), (32, 83), (24, 94), (23, 98)],
        n=192,
        flutes=32,
    )
    for r, z, gauge in (
        (181, 8, 1.2),
        (181, 15, 1),
        (163, 26, 1.7),
        (155, 49, 0.8),
        (148, 54, 1.5),
        (140, 55.4, 0.75),
        (120, 55.5, 0.58),
        (112, 55.5, 0.75),
        (87, 55.4, 0.85),
        (71, 65, 1.5),
        (62, 68, 1.1),
        (24, 103, 1.8),
        (26, 110, 1.6),
        (19, 119, 1.3),
    ):
        wires.ring(r, gauge, z)
    for i in range(180):
        a = tau * i / 180
        engraving.mark(a, 122 if i % 5 == 0 else 131, 138, 0.6 if i % 5 == 0 else 0.34, 55.44)
        if i % 15 == 0:
            engraving.star(*_radial(100, a, 55.55), 11)
        elif i % 3 == 0:
            engraving.mark(a, 96, 104, 1.45, 55.47, diamond=True)
    w.set("plinth", case, "lapis")
    w.set("fluted_stem", gold, "brass")
    w.set("turned_trim", wires, "gold")
    w.set("compass_rose", engraving, "gold", smooth=False)


def _armillary(w: _Workshop) -> None:
    # The graduated face remains upright. Each inner instrument turns about Z.
    for tag, r, width, tilt, azimuth, spin in (
        ("meridian", 238.0, 15.0, 90.0, 5.0, 0.0),
        ("ecliptic", 211.0, 11.0, 33.0, -31.0, 18.0),
        ("nodes", 188.0, 6.0, 68.0, 53.0, -11.0),
    ):
        rim, inlay, scale = _Mesh(), _Mesh(), _Mesh()
        a = width * 0.5
        rim.turn(
            [
                (r + a - 1, -3.2),
                (r + a, -2.3),
                (r + a, 2.3),
                (r + a - 1, 3.2),
                (r - a + 1, 3.2),
                (r - a, 2.3),
                (r - a, -2.3),
                (r - a + 1, -3.2),
            ],
            loop=True,
            n=192,
        )
        if spin:
            rim.yoke(r, tilt)
        if tag != "nodes":
            inlay.turn(
                [(r + a - 2, 3.05), (r + a - 2, 3.45), (r - a + 2, 3.45), (r - a + 2, 3.05)],
                loop=True,
                n=192,
            )
            for i in range(180):
                angle = tau * i / 180
                scale.mark(
                    angle,
                    r - a + 2.3,
                    r + a - 2.3 if i % 5 == 0 else r - 0.15,
                    0.63 if i % 5 == 0 else 0.39,
                    3.39,
                    0.31,
                )
                if i % 15 == 0:
                    scale.star(*_radial(r, angle, 3.72), a - 1.95, points=4)
            for k in (-1, 1):
                rim.ring(r + k * (a - 1.4), 0.68, 3.36)
        else:
            for i in range(48):
                rim.sphere(_radial(r, tau * i / 48, 3.2), 1.65, 10)
        for mesh, label, color in (
            (rim, tag, "brass"),
            (inlay, tag + "_dial", "dial"),
            (scale, tag + "_index", "gold"),
        ):
            if mesh.points:
                w.set(
                    label,
                    mesh,
                    color,
                    position=Hub,
                    rotation=(tilt, 0, azimuth),
                    spin=spin,
                    smooth=mesh != scale,
                )

    pivots, jewels = _Mesh(), _Mesh()
    for sign in (-1, 1):
        x = sign * 238.0
        pivots.turn([(11, -12), (13, -10), (13, 9), (11, 12), (9, 14)], (x, 0, 0), 40, axis="x")
        pivots.turn([(13, -2), (14, 0), (13, 5), (11, 7)], (x, 0, 0), 40, axis="y")
        jewels.sphere((x, -6, 0), 8, 24)
        pivots.sphere((0, 0, sign * 238), 13, 32)
    pivots.turn([(9, 241), (10, 245), (10, 249), (6, 254), (5, 259), (7, 261)], n=36)
    pivots.ring(11, 2.3, 0, center=(0, 0, 271), axis="y", n=56)
    w.set("gimbal_crowns", pivots, "gold", position=Hub, rotation=(0, 0, 5))
    w.set("azure_bearings", jewels, "sapphire", position=Hub, rotation=(0, 0, 5))


def _escapement(w: _Workshop) -> None:
    axle = _Mesh()
    axle.turn(
        [
            (8, 126),
            (8, 154),
            (10, 156),
            (10, 160),
            (6, 163),
            (5, 280),
            (7, 281),
            (8, 284),
            (8, 288),
            (5, 291),
            (5, 355),
        ],
        n=48,
    )
    axle.turn([(4, 413), (4, 592), (6, 595), (7, 599), (6, 605)], n=40)
    for z in (172, 193, 272, 300, 315, 428, 473, 568, 587):
        axle.ring(6, 1.65, z, n=48)
    w.set("polar_shaft", axle, "gold")
    for i, (r, z, teeth, rate) in enumerate(
        ((38, 189, 36, 27), (29, 201, 28, -31), (42, 284, 40, 20), (25, 294, 28, -31))
    ):
        wheel = _Mesh()
        wheel.turn([(r, -2), (r, 2), (r - 6, 2), (r - 6, -2)], loop=True, n=96)
        wheel.turn([(8, -4), (10, -2), (10, 3), (8, 4)], n=36)
        for j in range(teeth):
            wheel.mark(tau * j / teeth, r - 1, r + 2.8, 1.42, -1.8, 3.6)
        for j in range(6):
            wheel.mark(tau * j / 6, 7, r - 4, 2, -1.4, 2.8)
        w.set(
            f"wheel_{i}",
            wheel,
            "gold" if i % 2 else "brass",
            position=(0.0, 0.0, z),
            spin=rate,
            smooth=False,
            bevel=0.33,
        )


def _sky_clock(w: _Workshop) -> None:
    sphere, bezel, rays = _Mesh(), _Mesh(), _Mesh()
    sphere.sphere(Origin, 45, 80)
    bezel.ring(49, 1.8, axis="y")
    bezel.ring(46.5, 0.62, axis="y")
    for i in range(48):
        a = tau * i / 48
        rays.mark(
            a,
            48,
            71 if i % 6 == 0 else (62 if i % 2 == 0 else 55),
            2.42 if i % 2 == 0 else 1.48,
            -0.74,
            1.48,
            diamond=True,
            plane="y",
        )
        if i % 6 == 0:
            bezel.sphere((74 * cos(a), 0, 74 * sin(a)), 2, 12)
    w.set("helios", sphere, "sun", position=Hub)
    w.set("corona", bezel, "gold", position=Hub)
    w.set("solstice_rays", rays, "gold", position=Hub, bevel=0.22, smooth=False)
    planet, satellite, lines, arm = _Mesh(), _Mesh(), _Mesh(), _Mesh()
    center = (130.0, 0.0, 22.0)
    planet.sphere(center, 32, 64)
    # An enamel terrestrial globe with an individually editable brass graticule.
    for z in (-21.0, -11.0, 0.0, 11.0, 21.0):
        lines.ring((32**2 - z**2) ** 0.5, 0.66 if z == 0 else 0.31, z, center=center, n=64)
    for i in range(6):
        a = pi * i / 6
        local = _Mesh()
        local.ring(32, 0.33, n=64, axis="y")
        base = len(lines.points)
        for x, y, z in local.points:
            lines.points.append(
                (center[0] + x * cos(a) - y * sin(a), x * sin(a) + y * cos(a), center[2] + z)
            )
        lines.faces.extend(tuple(base + j for j in f) for f in local.faces)
    lines.ring(47, 0.88, center=center, n=80)
    # Offset along the rail so the moon clears the globe during the pickup.
    satellite.sphere((130 + 47 * sin(pi / 6), 47 * cos(pi / 6), 22), 12.5, 36)
    arm.turn([(2.6, -72), (2.6, 132)], (0, 0, -81), n=24, axis="x")
    arm.turn(
        [(5, -86), (5, -77), (3, -73), (2.45, -18), (4, -15), (5, -12), (5, -8)], (130, 0, 0), n=32
    )
    arm.sphere((130, 0, -81), 6, 20)
    arm.sphere((130, 0, 54), 4, 20)
    arm.sphere((-72, 0, -81), 11, 26)
    arm.ring(12, 1, center=(-72, 0, -81), axis="x", n=32)
    for tag, mesh, material in (
        ("ocean", planet, "sapphire"),
        ("luna", satellite, "ivory"),
        ("latitude", lines, "gold"),
        ("counterpoise", arm, "brass"),
    ):
        w.set(tag, mesh, material, position=Hub, rotation=(0, 0, -20), spin=-31)


def _observatory(w: _Workshop) -> None:
    stage, filigree = _Mesh(), _Mesh()
    stage.turn([(2500, -32), (2500, -1), (2400, 0)])
    for r in (205, 211, 318, 324, 333, 495, 514, 515):
        filigree.ring(r, 0.63, -0.33, n=192)
    for i in range(72):
        a = tau * i / 72
        filigree.mark(a, 314 if i % 3 else 302, 317, 0.55, -0.2, 0.47)
        if i % 6 == 0:
            filigree.star(*_radial(254, a, 0.08), 19)
        else:
            filigree.mark(a, 248, 260, 1.65, -0.12, 0.32, diamond=True)
    w.set("midnight_table", stage, "slate", smooth=False)
    w.set("inlaid_hours", filigree, "brass", smooth=False)
    rng = Random(1629)
    wall = _Mesh()
    wall.points = [
        (-9000, 5100, -2500),
        (9000, 5100, -2500),
        (9000, 5100, 5200),
        (-9000, 5100, 5200),
    ]
    wall.faces = [(0, 1, 2, 3)]
    w.set("observatory", wall, "midnight", smooth=False)
    # Pinlights at several depths produce real lens blur in both compositions.
    for name, material in (("winter_sky", "starlight"), ("summer_sky", "ember")):
        stars = _Mesh()
        for _ in range(268):
            x, y, z = rng.uniform(-3600, 3600), rng.uniform(920, 4750), rng.uniform(-280, 1760)
            radius = 1.75 + 7.6 * rng.random() ** 3
            stars.sphere((x, y, z), radius, 8)
        w.set(name, stars, material)
    muntins = _Mesh()
    for i in range(-8, 9):
        x = i * 380.0
        muntins.turn([(16, -2000), (16, 2600)], (x, 3930.0, 0.0), n=12)
    w.set("dome_ribs", muntins, "blue_steel")


def _world(w: _Workshop) -> World:
    materials = dict(
        brass=dict(color=[0.67, 0.295, 0.066], roughness=0.276, metal=0.90, coat=0.15),
        gold=dict(color=[0.965, 0.610, 0.218], roughness=0.213, metal=0.88, coat=0.19),
        dial=dict(color=[0.008, 0.026, 0.066], roughness=0.295, metal=0.23, coat=0.34),
        sapphire=dict(
            color=[0.006, 0.066, 0.289],
            roughness=0.2,
            metal=0.29,
            coat=0.64,
            mineral=dict(
                shade=[0.005, 0.022, 0.126], vein=[0.018, 0.185, 0.354], scale=2.6, turbulence=1.4
            ),
        ),
        lapis=dict(color=[0.006, 0.024, 0.088], roughness=0.246, metal=0.25, coat=0.47),
        ivory=dict(color=[0.94, 0.822, 0.617], roughness=0.23, metal=0.05, coat=0.47),
        sun=dict(
            color=[1, 0.37, 0.064],
            roughness=0.285,
            coat=0.19,
            emission=3.0,
            mineral=dict(
                shade=[0.44, 0.076, 0.008], vein=[1.0, 0.78, 0.43], scale=2.35, turbulence=0.93
            ),
        ),
        slate=dict(
            color=[0.009, 0.021, 0.049],
            roughness=0.28,
            metal=0.24,
            bump_mm=0.011,
            texture_scale=185,
        ),
        midnight=dict(color=[0.003, 0.009, 0.029], roughness=0.84, emission=0.43),
        blue_steel=dict(color=[0.013, 0.074, 0.12], roughness=0.39, metal=0.34, emission=0.087),
        starlight=dict(color=[0.46, 0.724, 1.0], roughness=0.4, emission=4.6),
        ember=dict(color=[1.0, 0.515, 0.161], roughness=0.42, emission=6.3),
    )
    lamps = {
        "key": dict(
            kind="area",
            position=[-0.54, -0.59, 0.92],
            target=[0.0, 0.0, 0.35],
            color=[1.0, 0.764, 0.468],
            power=15.0,
            size=0.44,
        ),
        "rim": dict(
            kind="area",
            position=[0.45, 0.41, 0.81],
            target=[0.0, 0.0, 0.32],
            color=[0.28, 0.58, 1.0],
            power=24.0,
            size=0.28,
        ),
        "fill": dict(
            kind="area",
            position=[0.6, -0.43, 0.36],
            target=[0.0, 0.0, 0.27],
            color=[0.53, 0.765, 1.0],
            power=4.0,
            size=0.53,
        ),
    }
    cameras = dict(
        macro=dict(
            position=[0.22, -0.728, 0.458],
            target=[0.065, -0.025, 0.38],
            position_end=[0.06, -0.777, 0.421],
            target_end=[0.035, -0.061, 0.38],
            lens_mm=86.0,
            f_stop=5.6,
            focus_m=0.689,
            end_focus_m=0.773,
            ease=True,
        ),
        reveal=dict(
            position=[-0.19, -2.207, 0.721],
            target=[0.0, 0.0, 0.312],
            position_end=[0.32, -2.42, 0.612],
            target_end=[0.0, 0.0, 0.312],
            lens_mm=58.0,
            f_stop=2.2,
            focus_m=2.214,
            end_focus_m=2.44,
            ease=True,
        ),
    )
    shots = dict(
        escapement=dict(
            start=0,
            end=36,
            camera="macro",
            intent="Follow the enamel globe. Pull focus to the luminous sun as the moon passes.",
            beat=dict(
                frame=26,
                focus="Read the sun's mineral veins as the blue enamel softens.",
                motion="The brass equator must sweep left without a hitch.",
                sound="Let the last high glass note hang over the moving globe.",
                bridge="Carry the globe left across the cut. The bell reveals a tabletop sky.",
                region=[0.49, 0.2, 0.87, 0.64],
            ),
        ),
        orbits=dict(
            start=36,
            end=96,
            camera="reveal",
            intent=(
                "Reveal the brass armillary, counterweights and star map against a field of light."
            ),
            beat=dict(
                frame=36,
                focus="Keep the tiny sun legible between the crown and the foot.",
                motion="Follow the same orbit until the globe clears the sun on the left.",
                sound="Open the space with the low fifth and glass strike on the wide frame.",
                region=[0.36, 0.3, 0.62, 0.55],
            ),
        ),
    )
    return World.model_validate(
        dict(
            version="astrally.world/1",
            brief="Solstice. A clockmaker's miniature sky wakes in a midnight observatory.",
            seed=1629,
            width=960,
            height=540,
            samples=16,
            score=theme(96, 24, 36),
            fps=24,
            sky=[0.047, 0.089, 0.182],
            sky_power=0.28,
            finish=dict(exposure=0.16, bloom=0.15, denoise=True, contrast=True),
            materials=materials,
            models=w.models,
            lights=lamps,
            cameras=cameras,
            shots=shots,
        )
    )


def create(out: Path) -> Path:
    """Write Solstice and all its content-addressed mesh packets to a fresh directory."""
    out.mkdir(parents=True, exist_ok=False)
    folder = out / "assets"
    folder.mkdir()
    bench = _Workshop(folder)
    _pedestal(bench)
    _armillary(bench)
    _escapement(bench)
    _sky_clock(bench)
    _observatory(bench)
    world = _world(bench)
    path = out / "world.json"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(world.model_dump_json(indent=2, exclude_none=True))
    return path
