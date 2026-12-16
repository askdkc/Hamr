"""Colour and relief stay attached to the shared, deforming fish mesh."""

from math import cos, sin, tau

import numpy as np

# Station along the fish, half-width, back and belly heights, in body lengths.
# The shoulder has extra stations for the folded edge of the gill cover.
_PROFILE = (
    (-0.385, 0.009, 0.018, -0.018),
    (-0.337, 0.014, 0.021, -0.020),
    (-0.259, 0.022, 0.035, -0.032),
    (-0.168, 0.031, 0.053, -0.049),
    (-0.059, 0.042, 0.078, -0.071),
    (0.039, 0.049, 0.090, -0.088),
    (0.135, 0.055, 0.094, -0.099),
    (0.218, 0.055, 0.091, -0.097),
    (0.266, 0.051, 0.086, -0.090),
    (0.276, 0.053, 0.084, -0.088),
    (0.292, 0.053, 0.082, -0.085),
    (0.350, 0.047, 0.071, -0.072),
    (0.401, 0.040, 0.058, -0.054),
    (0.451, 0.029, 0.038, -0.032),
    (0.487, 0.015, 0.019, -0.011),
    (0.501, 0.004, 0.009, 0.001),
)


def _flank(mesh, variant):
    # A narrow blue-green shoulder blends into a pearly band just above midline.
    # Move the band with the underlying section to vary both pigment and reflection.
    pigment = np.array(
        [
            (0.62, 0.73, 0.75),
            (0.86, 0.90, 0.88),
            (0.64, 0.75, 0.76),
            (0.38, 0.57, 0.62),
            (0.82, 0.92, 0.95),
            (0.27, 0.59, 0.63),
            (0.039, 0.21, 0.27),
            (0.013, 0.105, 0.155),
            (0.005, 0.035, 0.061),
        ]
    )
    angles = (-tau / 4, -1.02, -0.56, -0.09, 0.22, 0.39, 0.57, 0.93, tau / 4)
    girth = (1.0, 0.94, 1.035, 0.97, 1.065)[variant]
    rings, colors = [], []
    for i, (x, width, top, base) in enumerate(_PROFILE):
        ring = []
        swell = 1 + (girth - 1) * max(0, 1 - abs(x - 0.04) * 3.7)
        phase = 1.82 * variant + 17 * x
        wave = 0.058 * sin(phase) + 0.023 * cos(phase * 2.7)
        for k in range(16):
            j = min(k, 16 - k)
            a = angles[j] + (wave if 3 <= j <= 7 else 0)
            h = sin(a)
            z = ((top + base) + h * (top - base)) * 0.5 * swell
            y = width * cos(a) * swell * (1 if k <= 8 else -1)
            # Recess the curved gill slit; continue the cheek over its forward lip.
            bend = 0.023 * h**2 if 8 <= i <= 10 else 0
            ring.append((x + bend, y, z))
            rgb = pigment[j].copy()
            if j >= 4:
                rgb *= 0.91 + 0.20 * sin(phase + j * 0.71) + 0.09 * cos(41 * x - j)
            if i == 8:
                rgb *= 0.18 if 1 <= j <= 6 else 0.78
            elif i >= 9:
                rgb = rgb * 0.64 + np.array([0.28, 0.26, 0.18]) * (1 - h)
            colors.append(rgb)
        rings.append(ring)
    mesh.loft(rings)
    return colors


def _skin_depth(mesh):
    """Project details onto the same triangles used by the viewer, before posing."""
    tris = [tri for a, b, c, d in mesh.faces[1:-1] for tri in ((a, b, c), (a, c, d))]
    triangles = np.asarray(mesh.vertices)[tris]
    # Only the positive-Y half is needed, since the body is symmetric.
    triangles = triangles[triangles[:, :, 1].mean(axis=1) > 0]
    origin, u, v = triangles.transpose(1, 0, 2)
    u = u - origin
    v = v - origin
    det = u[:, 0] * v[:, 2] - v[:, 0] * u[:, 2]

    def depth(x, z):
        dx, dz = x - origin[:, 0], z - origin[:, 2]
        a = (dx * v[:, 2] - dz * v[:, 0]) / det
        b = (dz * u[:, 0] - dx * u[:, 2]) / det
        inside = (a >= -1e-8) & (b >= -1e-8) & (a + b <= 1.00000001)
        return (origin[:, 1] + a * u[:, 1] + b * v[:, 1])[inside].max()

    return depth


def _details(mesh, colors, depth, variant, side):
    def point(x, z, lift, rgb):
        mesh.vertices.append((x, side * (depth(x, z) + lift), z))
        colors.append(rgb)
        return len(colors) - 1

    def face(*indices):
        mesh.faces.append(indices[::-side])

    # Domed cornea, dark limbus and a narrow brass iris around the pupil.
    pupil = (0.003, 0.008, 0.014)
    centre = point(0.401, 0.015, 0.009, pupil)
    previous = None
    for radius, lift, rgb in (
        (0.016, 0.008, pupil),
        (0.018, 0.007, (0.73, 0.69, 0.38)),
        (0.025, 0.004, (0.89, 0.86, 0.63)),
        (0.030, 0.001, (0.048, 0.099, 0.108)),
    ):
        ring = [
            point(0.400 + radius * cos(a), 0.015 + radius * sin(a), lift, rgb)
            for a in (tau * i / 12 for i in range(12))
        ]
        for i in range(12):
            if previous is None:
                face(centre, ring[i - 1], ring[i])
            else:
                face(previous[i - 1], ring[i - 1], ring[i], previous[i])
        previous = ring

    # The silver lower jaw meets the upper lip at the upturned tip of the snout.
    for x, z, w in (
        (0.417, -0.011, 0.001),
        (0.431, -0.012, 0.0027),
        (0.456, -0.009, 0.0026),
        (0.484, -0.002, 0.0021),
        (0.500, 0.005, 0.001),
    ):
        low = point(x, z - w, 0.0014, (0.12, 0.19, 0.20))
        high = point(x, z + w, 0.0014, (0.017, 0.052, 0.062))
        if x > 0.417:
            face(low - 2, low, high, high - 2)

    # Each broken row of ocelli follows a shallow arc just under the shoulder.
    for n in range(7 + variant % 3):
        phase = variant * 1.57 + n * 1.3
        x = 0.226 - n * 0.052 + 0.006 * sin(phase)
        z = 0.023 + 0.006 * cos(8 * x) + 0.002 * sin(phase)
        r = 0.009 - n * 0.00055 + 0.0022 * cos(phase)
        centre = point(x, z, 0.0013, (0.009, 0.050, 0.069))
        for j in range(6):
            a = tau * j / 6
            point(x + r * cos(a), z + r * 0.77 * sin(a), 0.0008, (0.17, 0.33, 0.37))
        for j in range(6):
            face(centre, centre + 1 + j, centre + 1 + (j + 1) % 6)


def _fins(mesh, colors, variant):
    """Cambered single sheets. Both targets shade the two sides of a membrane."""

    def membrane(rays, shade, bow):
        first = len(colors)
        for i, (root, tip) in enumerate(rays):
            for t in (0, 0.45, 0.76, 1):
                x, y, z = (a + t * (b - a) for a, b in zip(root, tip, strict=True))
                y += (bow + 0.00065 * (-1) ** i) * 4 * t * (1 - t)
                mesh.vertices.append((x, y, z))
                strength = 0.63 if i in (0, len(rays) - 1) else 1.0 + 0.18 * (-1) ** i
                colors.append(np.array(shade) * strength * (1 - 0.48 * t**4))
                j = len(colors) - 1
                if j >= first + 4 and t:
                    mesh.faces.append([j - 5, j - 4, j, j - 1])

    # One continuous tail web, with a recessed notch and sweeping leading edges.
    # Keep the extreme lobe tips fixed; their swept bounds set the school spacing.
    tail = [((-0.380, 0, 0), (-0.418, 0, 0))]
    for sign in (-1, 1):
        spread = 1 + 0.075 * sin(variant * 1.9 + sign)
        for i, (x, z) in enumerate(
            (
                (-0.425, 0.022),
                (-0.445, 0.048),
                (-0.474, 0.079),
                (-0.496, 0.109),
                (-0.509, 0.140),
                (-0.509, 0.141),
                (-0.464, 0.117),
                (-0.421, 0.080),
                (-0.390, 0.033),
            )
        ):
            root = (-0.380, 0, sign * (0.0015 + i * 0.0015))
            if i < 4:
                z *= spread
            tip = (x, 0.001 if i == 4 else 0, sign * z)
            if sign < 0:
                tail.insert(0, (root, tip))
            else:
                tail.append((root, tip))
    membrane(tail, (0.18, 0.35, 0.37), 0.003 * sin(variant))

    # Dorsal, then smaller anal fin behind the paired pelvic fins.
    reach = 0.012 * cos(1.4 * variant)
    membrane(
        [
            ((0.092, 0, 0.082), (0.015, 0, 0.155 + reach)),
            ((0.068, 0, 0.083), (-0.004, 0, 0.154 + reach)),
            ((0.034, 0, 0.081), (-0.042, 0, 0.122)),
            ((0.002, 0, 0.070), (-0.071, 0, 0.106)),
            ((-0.031, 0, 0.069), (-0.111, 0, 0.089)),
            ((-0.060, 0, 0.062), (-0.128, 0, 0.072)),
        ],
        (0.13, 0.28, 0.30),
        -0.004,
    )
    membrane(
        [
            ((-0.113, 0, -0.050), (-0.193, 0, -0.084)),
            ((-0.140, 0, -0.045), (-0.205, 0, -0.076)),
            ((-0.181, 0, -0.036), (-0.250, 0, -0.055)),
            ((-0.221, 0, -0.029), (-0.287, 0, -0.043)),
            ((-0.257, 0, -0.023), (-0.301, 0, -0.033)),
        ],
        (0.35, 0.51, 0.53),
        0.002,
    )
    for side in (-1, 1):
        membrane(
            [
                ((0.254, side * 0.046, -0.014), (0.095, side * 0.086, -0.029 + reach)),
                ((0.248, side * 0.045, -0.021), (0.111, side * 0.081, -0.041 + reach)),
                ((0.243, side * 0.044, -0.028), (0.143, side * 0.072, -0.049 + reach)),
                ((0.236, side * 0.042, -0.035), (0.165, side * 0.064, -0.051 + reach)),
                ((0.227, side * 0.040, -0.043), (0.183, side * 0.053, -0.054 + reach)),
            ],
            (0.34, 0.49, 0.50),
            side * 0.006,
        )
        membrane(
            [
                ((0.060, side * 0.014, -0.075), (-0.027, side * 0.042, -0.130)),
                ((0.037, side * 0.015, -0.072), (-0.037, side * 0.037, -0.117)),
                ((0.013, side * 0.012, -0.067), (-0.044, side * 0.027, -0.106)),
                ((-0.008, side * 0.010, -0.067), (-0.061, side * 0.017, -0.093)),
            ],
            (0.42, 0.56, 0.56),
            side * 0.003,
        )


def sardine(length, variant=0):
    from .shapes import Mesh

    mesh = Mesh()
    colors = _flank(mesh, variant)
    depth = _skin_depth(mesh)
    for side in (-1, 1):
        _details(mesh, colors, depth, variant, side)
    _fins(mesh, colors, variant)
    # Variation is attached to the prototype, including a small roll about the spine.
    roll = [0.07, -0.22, 0.32, -0.32, 0.19][variant]
    v = np.asarray(mesh.vertices)
    v[:, 2] *= [1.0, 0.9, 1.09, 0.86, 1.04][variant]
    v[:, 2] += v[:, 0] * [0.12, -0.07, 0.03, -0.13, 0.08][variant]
    v[:, 1:] = v[:, 1:] @ np.array([[cos(roll), sin(roll)], [-sin(roll), cos(roll)]])
    mesh.vertices = (v * length).tolist()
    colors = (
        np.clip(colors, 0, 1)
        * [
            [1, 0.94, 0.84],
            [0.76, 0.86, 0.98],
            [0.66, 0.79, 0.86],
            [0.95, 0.95, 0.9],
            [0.68, 0.86, 0.77],
        ][variant]
    ).tolist()
    return mesh, colors


def swim(vertices, motion, t):
    """The travelling curvature increases caudally. The head anchors the wave."""
    v = np.asarray(vertices, dtype=float).copy()
    length = motion["length"]
    f = np.clip((0.23 - v[:, 0] / length) / 0.74, 0, 1)
    q = tau * motion["beat_hz"] * t + motion["offset"]
    v[:, 1] += length * 0.053 * f**2 * np.sin(q - 4.6 * f)
    return v


def school_cloud(g, s, clearance, gradient):
    """Continuous placement with a sparse exclusion grid, no lattice in the positions."""
    grid = {}
    dx, dy, dz = clearance
    a, b, c = [n * 0.5 for n in s.size_m]
    uniform = g.rng.uniform
    for _ in range(s.count):
        for _try in range(512):
            u, v, w = uniform(-1, 1), uniform(-1, 1), uniform(-1, 1)
            if u * u + v * v + w * w > 1:
                continue
            density = 0.78 + 0.21 * sin(8 * u + 4 * w + sin(v * 6))
            density *= 1 - 0.67 * max(0, 1 - abs(w + 0.22 * sin(6 * u + 2 * v)) / 0.28)
            if g.rng.random() > density:
                continue
            x, y, z = a * u, b * v, c * w
            ix, iy, iz = int(x // dx), int(y // dy), int(z // dz)
            occupied = False
            for i in range(ix - 1, ix + 2):
                for j in range(iy - 1, iy + 2):
                    for k in range(iz - 1, iz + 2):
                        p = grid.get((i, j, k))
                        if p and abs(p[0] - x) < dx and abs(p[1] - y) < dy and abs(p[2] - z) < dz:
                            occupied = True
                            break
                    if occupied:
                        break
                if occupied:
                    break
            if not occupied:
                grid[ix, iy, iz] = (x, y, z)
                yield [x, y, z], y * gradient
                break
        else:
            raise ValueError("increase school size_m to avoid fish collisions")
