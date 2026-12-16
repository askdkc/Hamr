"""Gothic arcade and a roofless, buttressed hall of lancets."""

from math import cos, hypot, pi, sin, tau
from random import Random

from .botany import overgrowth
from .shapes import Mesh


def _half(start, apex, steps):
    # One half of a two-centred arch. Scale the rise to the specified vault.
    for i in range(steps + 1):
        t = i * pi / (3 * steps)
        f = 2 * (1 - cos(t))
        yield (
            start[0] * (1 - f) + apex[0] * f,
            start[1] * (1 - f) + apex[1] * f,
            start[2] + (apex[2] - start[2]) * sin(t) / sin(pi / 3),
        )


def _arch(m, start, apex, r, steps):
    # Sweep the roll moulding along the vault. A single frame at each
    # joint keeps the curved underside continuous across masonry courses.
    dx, dy = apex[0] - start[0], apex[1] - start[1]
    run = hypot(dx, dy)
    ux, uy = dx / run, dy / run
    rolls = [(0, 0, 1)]
    if steps >= 8:
        rolls += [(-0.69, -0.62, 0.39), (0.69, -0.62, 0.39), (0, -0.94, 0.28)]
    for lateral, height, radius in rolls:
        rings = []
        for i, (x, y, z) in enumerate(_half(start, apex, steps)):
            t = i * pi / (3 * steps)
            along = 2 * run * sin(t)
            rise = (apex[2] - start[2]) * cos(t) / sin(pi / 3)
            length = hypot(along, rise)
            ring = []
            for j in range(8):
                u = r * (lateral + radius * cos(tau * j / 8))
                v = r * (height + radius * sin(tau * j / 8))
                offset = -v * rise / length
                ring.append(
                    (x - uy * u + ux * offset, y + ux * u + uy * offset, z + v * along / length)
                )
            rings.append(ring)
        m.loft(rings)


def _ashlar(m, x, y, z, w, d, h, bevel):
    # Cut back the arrises so that sunlight picks out the joints.
    m.loft(
        [
            [
                (x + a * (0.5 * w - inset), y + b * (0.5 * d - inset), z + dz)
                for a, b in [(-1, -1), (1, -1), (1, 1), (-1, 1)]
            ]
            for dz, inset in [(-0.5 * h, 0), (0.5 * h - bevel, 0), (0.5 * h, bevel)]
        ]
    )


def _pier(m, x, spring, r, detail):
    m.stem((x, 0, 0), (x, 0, spring), r, n=12 if detail else 6)
    if not detail:
        return
    for i in range(8):
        u = x + r * cos(tau * i / 8)
        v = r * sin(tau * i / 8)
        m.stem((u, v, r), (u, v, spring - 0.6 * r), 0.21 * r, n=6)
    for top in (False, True):
        for i, rad in enumerate((1.82, 1.56, 1.38, 1.52)):
            z = spring - (i + 1) * 0.34 * r if top else i * 0.34 * r
            m.stem((x, 0, z), (x, 0, z + 0.34 * r), rad * r, n=12)


def _buttress(m, x, spring, r):
    foot = x + 4 * r
    m.box((foot, 0, 0.26 * spring), (2.35 * r, 1.6 * r, 0.52 * spring))
    m.stem((foot, 0, 0.52 * spring), (foot, 0, 0.72 * spring), r, 0.055 * r)
    m.stem((foot, 0, 0.45 * spring), (x, 0, 0.86 * spring), 0.6 * r)
    m.stem((foot, 0, 0.3 * spring), (x, 0, 0.62 * spring), 0.43 * r)


def _pane(m, x, outline, rng, broken=False):
    """Loft one convex piece in the YZ plane, bevelled on both faces."""
    cy, cz = (sum(axis) / len(outline) for axis in zip(*outline, strict=True))
    half = rng.uniform(0.0037, 0.0061)
    # Shards pivot on the edge still embedded in the lead. Separate shallow
    # slopes on intact quarries break up the reflected image of the canopy.
    (y0, z0), (y1, z1) = outline[:2]
    slope = rng.uniform(-0.088, 0.088) if broken else rng.uniform(-0.007, 0.007)
    slope /= hypot(y1 - y0, z1 - z0)
    bevel = rng.uniform(0.034, 0.076) if broken else 0.015
    rings = []
    for offset, inset in [(-1, bevel), (-0.46, 0), (0.39, 0), (1, 0.71 * bevel)]:
        ring = []
        for a, b in outline:
            y, z = a + inset * (cy - a), b + inset * (cz - b)
            lift = slope * ((y1 - y0) * (z - z0) - (z1 - z0) * (y - y0))
            ring.append((x + lift + offset * half, y, z))
        rings.append(ring)
    m.loft(rings)


def _between(a, b, t):
    return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])


def _fracture(m, x, outline, rng):
    # Off-centre impact. Two adjacent rays bound a wedge with a heel on
    # the came. Vary both fracture depths and let whole wedges fall out.
    centre = tuple(sum(axis) / len(outline) for axis in zip(*outline, strict=True))
    impact = _between(centre, rng.choice(outline), rng.uniform(0.11, 0.56))
    loss = rng.uniform(0.08, 0.47)
    for i, a in enumerate(outline):
        b = outline[(i + 1) % len(outline)]
        count = rng.randint(2, 5)
        cuts = [0, *((j + rng.uniform(-0.38, 0.38)) / count for j in range(1, count)), 1]
        for left, right in zip(cuts[:-1], cuts[1:], strict=True):
            if rng.random() < loss:
                continue
            # A hairline gap opens between separately tilted shards.
            u = _between(a, b, left + 0.002)
            v = _between(a, b, right - 0.002)
            p = _between(impact, v, rng.uniform(0.27, 0.92))
            q = _between(impact, u, rng.uniform(0.18, 0.92))
            shape = [u, v, p]
            if rng.random() < 0.41:
                tip = _between(p, q, rng.uniform(0.19, 0.81))
                shape.append(_between(tip, impact, rng.uniform(0.19, 0.71)))
            _pane(m, x, [*shape, q], rng, broken=True)


def _diamond(y, z, w, h):
    return [(y, z - h), (y + w, z), (y, z + h), (y - w, z)]


def _glazing(glass, x, d, sill, dz, rng):
    for i in range(3):
        y = (i - 1) * d
        broken = {rng.randrange(1, 5)}
        if rng.random() < 0.32:
            broken.add(rng.randrange(6))
        for j in range(6):
            z = sill + (j + 0.5) * dz
            jewel = _diamond(y, z, d / 2, dz / 2)
            centre = glass[(i + j) % 3]
            if j in broken:
                _fracture(centre, x, jewel, rng)
            else:
                _pane(centre, x, jewel, rng)
            for k, a in enumerate(jewel):
                b = jewel[(k + 1) % 4]
                corner = (a[0] + b[0] - y, a[1] + b[1] - z)
                pane = glass[(i + j + 1 + k % 2) % 3]
                outline = [a, corner, b]
                if j in broken and rng.random() < 0.42:
                    _fracture(pane, x, outline, rng)
                else:
                    _pane(pane, x, outline, rng)


def _lancet(m, lead, x, bay, spring, r):
    d, sill, dz = (bay - 2 * r) / 3, 0.19 * spring, 0.08 * spring
    shoulder = sill + 6 * dz
    # Stagger masonry courses capped by a sill and three recessed lights.
    for i in range(5):
        y0 = -bay / 2
        for j in range(5):
            y1 = min(bay / 2, ((j + 1 - 0.5 * (i % 2)) / 4 - 0.5) * bay)
            if y1 <= y0:
                break
            width = (1.33 + 0.053 * sin(8 * i + 17 * j)) * r
            _ashlar(
                m,
                x,
                (y0 + y1) * 0.5,
                sill * (i + 0.5) / 5,
                width,
                y1 - y0 - 0.012,
                sill / 5 - 0.011,
                0.012,
            )
            y0 = y1
    _ashlar(m, x, 0, sill, 1.79 * r, bay, 0.31 * r, 0.07 * r)
    _ashlar(m, x, 0, sill - 0.26 * r, 1.56 * r, bay, 0.21 * r, 0.04 * r)
    for i in range(4):
        y = (i - 1.5) * d
        m.stem((x, y, sill), (x, y, shoulder), 0.2 * r)
        for sign in (-1, 1):
            u = x + sign * 0.19 * r
            m.stem((u, y, sill), (u, y, shoulder), 0.104 * r, n=10)
        for level in (sill + 0.15 * r, shoulder - 0.31 * r):
            m.stem((x, y, level), (x, y, level + 0.33 * r), 0.34 * r, 0.31 * r, n=12)
    for i in range(3):
        y = (i - 1) * d
        for sign in (-1, 1):
            _arch(m, (x, y + sign * 0.5 * d, shoulder), (x, y, spring * 0.89), 0.19 * r, 5)
        # Iron saddle bars hold the glazed panels. A finer lead came
        # surrounds each diamond with solder at the principal junctions.
        for j in range(7):
            z = sill + j * dz
            lead.stem((x, y - d / 2, z), (x, y + d / 2, z), min(0.022, 0.066 * r))
            lead.crown((x, y, z), (0.029, 0.033, 0.026), n=8)
            if j < 6:
                jewel = _diamond(y, z + dz / 2, d / 2, dz / 2)
                for k, a in enumerate(jewel):
                    lead.stem((x, *a), (x, *jewel[(k + 1) % 4]), 0.011, n=8)
    # Radial stone tracery in the tympanum between adjoining lights.
    for sign in [-1, 1]:
        cy = sign * d * 0.5
        z = shoulder + (spring * 0.89 - shoulder) * 0.81
        for i in range(16):
            a = tau * i / 16
            b = tau * (i + 1) / 16
            m.stem(
                (x, cy + d * 0.28 * cos(a), z + d * 0.28 * sin(a)),
                (x, cy + d * 0.28 * cos(b), z + d * 0.28 * sin(b)),
                r * 0.115,
                n=6,
            )
            if i % 2 == 0:
                m.stem(
                    (x, cy, z), (x, cy + d * 0.28 * cos(a), z + d * 0.28 * sin(a)), r * 0.057, n=4
                )
    return d, sill, dz


def _paving(g, w, depth, span):
    nx, ny = max(4, round(w * 2 / 0.9)), max(4, round(depth / 0.76))
    p = Mesh()
    dx, dy = w * 2 / nx, depth / ny
    _ashlar(p, 0, 0, -0.009, dx - 0.009, dy - 0.009, 0.042, 0.009)
    p.register(g, "paver", [0.33, 0.30, 0.21], roughness=0.84, surface="limestone")
    for j in range(ny):
        for i in range(nx):
            g.place(
                "paver", (-w + (i + 0.5) * dx, -span / 2 + (j + 0.5) * dy, g.rng.uniform(-0.005, 0))
            )


def gothic(g, s):
    h = s.vault_height_m
    w = s.width_m / 2
    bay = s.length_m / s.bay_count
    floor = Mesh()
    depth = s.length_m * (1 - s.ruin_fraction)
    floor.box((0, (depth - s.length_m) / 2, -0.15), (2 * w, depth, 0.3))
    floor.register(g, "floor", [0.25, 0.21, 0.14], roughness=0.94)
    g.place("floor", [0, 0, 0])
    stone = [0.55, 0.49, 0.37] if s.material == "limestone" else [0.52, 0.31, 0.15]
    r = min(0.041 * w, 0.095 * bay, 0.05 * h)
    spring = h * 0.56
    frame = Mesh()
    for sign in (-1, 1):
        _pier(frame, sign * w, spring, r, g.detail)
        _arch(frame, (sign * w, 0, spring), (0, 0, h), r * 0.77, 10 if g.detail else 3)
    if g.detail:
        frame.crown((0, 0, h), (1.21 * r, 1.22 * r, 1.32 * r), n=12)
        frame.stem((0, 0, h - 1.41 * r), (0, 0, h - 0.95 * r), 0.51 * r, 0.84 * r, n=12)
    frame.register(g, "rib", stone, surface="limestone")
    for i in range(s.bay_count + 1):
        g.place("rib", [0, -s.length_m / 2 + i * bay, 0])
    if not g.detail:
        return
    if s.ivy:
        overgrowth(g, w, s.length_m, spring, bay, s.bay_count, s.ruin_fraction)
        _paving(g, w, depth, s.length_m)
    foot = Mesh()
    _buttress(foot, w, spring, r)
    foot.register(g, "buttress", stone, surface="limestone")
    for i in range(s.bay_count + 1):
        for yaw in (0, pi):
            g.place("buttress", [0, -s.length_m / 2 + i * bay, 0], yaw=yaw)
    side = Mesh()
    lead = Mesh()
    d, sill, dz = _lancet(side, lead, w, bay, spring, r)
    for sign in (-1, 1):
        _arch(side, (w, sign * bay / 2, spring), (0, 0, h), r * 0.36, 10)
        _arch(side, (w, sign * bay / 2, spring), (w, 0, spring * 1.29), r * 0.62, 8)
    side.stem((w, -bay / 2, spring), (w, bay / 2, spring), 0.86 * r)
    side.register(g, "tracery", stone, surface="limestone")
    lead.register(g, "leading", [0.123, 0.119, 0.093], roughness=0.34, metal=0.79)
    colors = [[0.031, 0.24, 0.68], [0.61, 0.048, 0.035], [0.85, 0.48, 0.105]]
    for i in range(s.bay_count):
        y = -s.length_m / 2 + (i + 0.5) * bay
        for wall, yaw in enumerate((0, pi)):
            g.place("tracery", [0, y, 0], yaw=yaw)
            g.place("leading", [0, y, 0], yaw=yaw)
            # Each window has an independent damage history. The lead and
            # masonry remain instanced, even across opposite walls.
            glass = [Mesh(), Mesh(), Mesh()]
            _glazing(glass, w, d, sill, dz, Random(g.rng.getrandbits(64)))
            suffix = f"_{i}_{wall}" if i or wall else ""
            for k, pane in enumerate(glass):
                name = pane.register(
                    g,
                    f"glass{k}{suffix}",
                    colors[k],
                    roughness=0.095,
                    transmission=0.86,
                    surface="glass",
                )
                g.place(name, [0, y, 0], yaw=yaw)


def district(g, s):
    """Rows of apartment blocks on a street running along Y, at grade Z=0."""
    structure = Mesh()
    frame = Mesh()
    glazing = Mesh()
    if g.detail:
        glazing.box((0, 0, 0), (0.08, 2.45, 2.16))
        glazing.register(g, "lit", [0.97, 0.69, 0.37], emission=1.5)
        glazing.register(g, "window", [0.04, 0.1, 0.14], roughness=0.12, metal=0.43)
    bay = 3.6
    width = bay * s.bays
    for i in range(s.blocks):
        y = (i - (s.blocks - 1) / 2) * (width + 3)
        n = g.rng.randint(max(2, s.floors // 2), s.floors)
        height = n * 3.1
        structure.box((0, y, height / 2), (10, width, height))
        structure.box((0, y, height + 0.14), (10.5, width + 0.4, 0.28))
        structure.box((1, y, height + 1), (4, 5, 2))
        if not g.detail:
            continue
        for side in [-1, 1]:
            for j in range(n):
                z = j * 3.1
                if j > 0:
                    frame.box((5.51 * side, y, z), (1.04, width, 0.18))
                    frame.box((5.96 * side, y, z + 1.08), (0.085, width, 0.1))
                for k in range(s.bays):
                    cy = y + bay * (k - (s.bays - 1) / 2)
                    if j > 0:
                        frame.box((5.94 * side, cy, z + 0.54), (0.085, 0.09, 1.08))
                    g.place(
                        "lit" if g.rng.random() < s.lit else "window", (5.04 * side, cy, z + 1.45)
                    )
    structure.register(g, "concrete", [0.23, 0.21, 0.19], roughness=0.86, surface="concrete")
    g.place("concrete", (0, 0, 0))
    if g.detail:
        frame.register(g, "balcony", [0.16, 0.19, 0.20], metal=0.42)
        g.place("balcony", (0, 0, 0))
