"""Leaf blades, vine cascades and colonization of openings in a ruined arcade."""

from math import cos, sin, tau
from random import Random

from .shapes import Mesh


def blade(m, base, angle, size, slope, width=0.4):
    """Fold a blade around its midrib, with stem attachment at the narrow end."""
    x, y, z = base
    u, v = cos(angle), sin(angle)
    # A diamond cross section gives the two sides different normals.
    m.loft(
        [
            [
                (
                    x + size * (u * t + v * a),
                    y + size * (v * t - u * a),
                    z + size * (b + t * slope - 0.26 * t * t),
                )
                for a, b in [(-w, 0), (0, 0.09 * w), (w, 0), (0, -0.16 * w)]
            ]
            for t, w in [(0, 0.006), (0.37, width), (0.82, width * 0.57), (1, 0.003)]
        ]
    )


def canopy(m, base, scale, angle):
    """Generate one crown in object space, independent of population sampling."""
    rng = Random(round(angle * 1000))
    for i in range(16):
        a = angle + i * 2.4
        dz = rng.uniform(-0.58, 1.0)
        radial = (1 - dz * dz) ** 0.5
        twig = [
            base[0] + cos(a) * scale * radial,
            base[1] + sin(a) * scale * radial,
            base[2] + scale * dz,
        ]
        m.stem(base, twig, 0.003, 0.00075, n=4)
        for j in range(7):
            u = (j + 1) / 7
            root = [x + u * (y - x) for x, y in zip(base, twig, strict=True)]
            blade(
                m,
                root,
                a + (-1) ** j * rng.uniform(0.3, 1.8),
                scale * rng.uniform(0.15, 0.36),
                rng.uniform(-0.33, 0.79),
            )


def overgrowth(g, w, span, spring, bay, count, ruin):
    rng = g.rng
    vine = Mesh()
    for i in range(7):
        a = i * tau / 7
        vine.stem(
            (0.13 * cos(a), 0.13 * sin(a), 0.05),
            (0.13 * cos(a), 0.13 * sin(a), -1.43),
            0.012,
            0.006,
            n=5,
        )
        for j in range(15):
            blade(
                vine,
                (0.13 * cos(a) + 0.003 * sin(j), 0.13 * sin(a), -0.1 * j),
                a + j * 2.39,
                rng.uniform(0.12, 0.23),
                rng.uniform(-0.8, 0.2),
            )
    vine.register(g, "ivy", [0.074, 0.16, 0.021], roughness=0.52, surface="leaf")
    for side in (-1, 1):
        for i in range(count):
            for _ in range(14):
                y = -span / 2 + bay * (i + rng.random())
                g.place("ivy", (side * (w - 0.18), y, spring), scale=rng.uniform(0.4, 2.75), yaw=y)
    fern = Mesh()
    for j in range(11):
        a = j * 2.4
        start = [0, 0, 0]
        height = rng.uniform(0.32, 0.78)
        for i in range(1, 9):
            t = i / 8
            end = (0.57 * t * cos(a), 0.57 * t * sin(a), height * t * (2 - 1.2 * t))
            fern.stem(start, end, 0.009, 0.005, n=4)
            if i > 1:
                for sign in (-1, 1):
                    blade(fern, end, a + 1.1 * sign, (10 - i) * 0.021, 0.2, 0.22)
            start = end
    fern.register(g, "fern", [0.11, 0.24, 0.022], surface="leaf")
    stones = Mesh()
    stones.crown((0, 0, 0.03), (0.13, 0.16, 0.086), n=5)
    stones.register(g, "rubble", [0.24, 0.21, 0.13], surface="limestone")
    for i in range(int(min(2600, span * w * 3.2))):
        u = rng.random()
        x = (w - 0.15 - w * 0.35 * u**3) * rng.choice([-1, 1])
        y = rng.uniform(-span / 2, span / 2)
        if y > span * (0.5 - ruin):
            x = rng.uniform(-w, w)
        g.place(
            "fern" if i % 3 == 0 else "rubble",
            (x, y, -0.01),
            scale=rng.uniform(0.3, 1.55),
            yaw=rng.random() * tau,
        )


def litter(mesh):
    rng = Random(51552)
    mesh.crown((0, 0, -0.011), (0.139, 0.105, 0.019), n=12)
    for _ in range(89):
        angle = rng.random() * tau
        radius = rng.uniform(0.045, 0.177)
        z = max(-0.001, 0.007 - 0.072 * radius)
        blade(
            mesh,
            (radius * cos(angle), radius * sin(angle), z),
            rng.random() * tau,
            rng.uniform(0.006, 0.022),
            rng.uniform(0.06, 0.36),
        )


def thickets(g, plots):
    """Undergrowth for a shadowed forest floor, with open paths left unplanted."""
    brush = Mesh()
    rng = Random(38)
    for _ in range(24):
        a = rng.random() * tau
        u, v = cos(a), sin(a)
        length = rng.uniform(0.33, 0.89)
        brush.stem((0, 0, -0.04), (u * 0.41, v * 0.41, length), 0.014, 0.003, 5)
        for j in range(3, 9):
            blade(
                brush,
                (u * 0.41 * j / 8, v * 0.41 * j / 8, length * j / 8 - 0.04 * (1 - j / 8)),
                a + j * 2.39,
                0.205,
                rng.uniform(0.17, 1.1),
                0.3,
            )
    brush.register(g, "brush", [0.094, 0.174, 0.024], surface="leaf")
    for x, y in plots:
        for _ in range(9):
            a = g.rng.random() * tau
            d = g.rng.uniform(0.42, 1.9)
            g.place(
                "brush",
                (x + d * cos(a), y + d * sin(a), -0.02),
                scale=g.rng.uniform(0.42, 1.43),
                yaw=a,
            )


def habit(mesh, variant):
    """Apply the same stature, taper, lean and branch lift to wood and shoots."""
    lean = [-0.11, 0.035, 0.14, -0.03][variant]
    girth = [1.1, 0.86, 0.73, 1.04][variant]
    for i, (x, y, z) in enumerate(mesh.vertices):
        t = max(0, z)
        width = girth + 0.24 * sin(5 * t + variant) * min(1, 4 * t)
        # Nonlinear lift starts above the root flare and never displaces the foot.
        rise = t + min(1, t * 6) * (
            0.084 * sin(3 * t + variant * 1.57) - 0.084 * sin(variant * 1.57)
        )
        mesh.vertices[i] = (
            x * width + lean * t * t,
            y * width + lean * t * 0.31 + sin(8 * t) * 0.013,
            rise if z > 0 else z,
        )


def falling_drop(mesh):
    """Fine stream of water with meniscus at the head and a tapered trailing film."""
    mesh.loft(
        [
            [(radius * cos(tau * j / 6), radius * sin(tau * j / 6), z) for j in range(6)]
            for z, radius in [
                (0, 0.00014),
                (0.0007, 0.00083),
                (0.002, 0.00098),
                (0.004, 0.00044),
                (0.007, 0.0001),
            ]
        ]
    )
