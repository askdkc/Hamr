"""Metric mesh construction helpers. Faces wind outward, Z points up."""

from math import cos, hypot, sin, tau


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def _unit(vector):
    length = hypot(*vector)
    if length < 1e-8:
        raise ValueError("coincident path endpoints")
    return tuple(value / length for value in vector)


class Mesh:
    def __init__(self):
        self.vertices = []
        self.faces = []

    def geometry(self):
        return self.vertices, self.faces

    def register(self, g, name, color, **kwargs):
        g.mesh(name, self.vertices, self.faces, color, **kwargs)
        return name

    def loft(self, rings):
        """Join convex cross sections, each CCW as seen from the end."""
        offset = len(self.vertices)
        n = len(rings[0])
        self.faces.append(list(reversed(range(offset, offset + n))))
        for i, ring in enumerate(rings):
            base = len(self.vertices)
            self.vertices.extend(list(p) for p in ring)
            if not i:
                continue
            for j in range(n):
                a = base + j
                b = base + (j + 1) % n
                self.faces.append([a - n, b - n, b, a])
        self.faces.append(list(range(base, base + n)))

    def box(self, center, size):
        x, y, z = center
        w, d, h = (v * 0.5 for v in size)
        self.loft(
            [
                [(x - w, y - d, t), (x + w, y - d, t), (x + w, y + d, t), (x - w, y + d, t)]
                for t in (z - h, z + h)
            ]
        )

    def stem(self, a, b, r, s=None, n=8):
        axis = _unit(tuple(y - x for x, y in zip(a, b, strict=True)))
        u = _unit(_cross(axis, (0, 0, 1) if abs(axis[2]) < 0.95 else (0, 1, 0)))
        v = _cross(axis, u)
        self.loft(
            [
                [
                    [
                        center[k] + radius * (cos(tau * j / n) * u[k] + sin(tau * j / n) * v[k])
                        for k in range(3)
                    ]
                    for j in range(n)
                ]
                for center, radius in ((a, r), (b, r if s is None else s))
            ]
        )

    def crown(self, center, radius, n=6):
        x, y, z = center
        w, d, h = radius
        self.loft(
            [
                [
                    (x + w * q * cos(tau * j / n), y + d * q * sin(tau * j / n), z + t * h)
                    for j in range(n)
                ]
                for t, q in ((-0.92, 0.32), (-0.2, 1), (0.5, 0.84), (1, 0.21))
            ]
        )


def grid(xy, height, n):
    m = Mesh()
    m.vertices = [
        [x, y, height(x, y)]
        for i in range(n + 1)
        for j in range(n + 1)
        for x, y in [xy(i / n - 0.5, j / n - 0.5)]
    ]
    for i in range(n):
        for j in range(n):
            k = i * (n + 1) + j
            m.faces.extend(([k, k + n + 1, k + n + 2], [k, k + n + 2, k + 1]))
    return m
