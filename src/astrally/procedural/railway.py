"""Platform and rolling stock share a railhead datum of Z=0, track runs along Y."""

from math import cos, pi, sin, tau

from .shapes import Mesh


def station(g, s):
    deck = Mesh()
    rail = Mesh()
    length = s.length_m
    track = length + 2 * s.approach_m
    w = s.platform_width_m
    x = 1.68 + w / 2
    if g.detail and s.fittings:
        deck.box((x, 0, 0.349), (w, length, 1.498))
    else:
        deck.box((x, 0, 0.36), (w, length, 1.52))
    deck.box((x, 0, 4.9), (w, length, 0.24))
    n = int(length // 6)
    for i in range(n + 1):
        rail.box((x, (length - 0.6) * (i / n - 0.5), 2.95), (0.21, 0.21, 3.66))
    for sign in (-1, 1):
        rail.box((sign * (s.gauge_m + 0.07) * 0.5, 0, -0.08), (0.07, track, 0.16))
    deck.register(g, "platform", [0.205, 0.22, 0.25], roughness=0.22)
    rail.register(g, "steel", [0.19, 0.25, 0.28], metal=0.74, roughness=0.27)
    g.place("platform", [0, 0, 0])
    g.place("steel", [0, 0, 0])
    if not g.detail:
        return
    if s.fittings:
        facilities(g, s, n, x)
    bed = Mesh()
    bed.box((0, 0, -0.53), (3.34, track, 0.44))
    bed.register(g, "ballast", [0.083, 0.066, 0.052], roughness=0.74, surface="ballast")
    g.place("ballast", [0, 0, 0])
    tie = Mesh()
    tie.box((0, 0, -0.235), (2.75, 0.24, 0.15))
    tie.register(g, "sleeper", [0.25, 0.24, 0.21], roughness=0.91)
    count = int(track / 0.61)
    for i in range(count):
        g.place("sleeper", [0, track * ((i + 0.5) / count - 0.5), 0])
    truss = Mesh()
    for side in (-1, 1):
        truss.stem((0, 0, 3.62), (side * w * 0.42, 0, 4.67), 0.062)
    truss.box((0, 0, 4.7), (w, 0.14, 0.16))
    truss.box((w * 0.5 - 0.048, 0, 2.02), (0.09, 0.09, 1.8))
    truss.register(g, "truss", [0.26, 0.35, 0.41], metal=0.58)
    for i in range(n + 1):
        g.place("truss", [x, (length - 0.6) * (i / n - 0.5), 0])
    light = Mesh()
    light.box((0, 0, 4.71), (0.15, (length - 0.6) / n * 0.71, 0.14))
    light.register(g, "strip", [0.995, 0.86, 0.61], emission=6)
    for i in range(n):
        for side in (-1, 1):
            g.place("strip", [x + side * w * 0.31, (length - 0.6) * ((i + 0.5) / n - 0.5), 0])
    edge = Mesh()
    edge.box((2.13, 0, 1.124), (0.3, length, 0.008))
    edge.box((1.71, 0, 1.124), (0.055, length, 0.008))
    edge.register(g, "warning", [0.82, 0.48, 0.045], roughness=0.41)
    g.place("warning", [0, 0, 0])
    barrier = Mesh()
    for z in (1.48, 2.16, 2.9):
        barrier.stem((1.62 + w, -length / 2, z), (1.62 + w, length / 2, z), 0.044)
    barrier.register(g, "barrier", [0.51, 0.62, 0.7], metal=0.68, roughness=0.26)
    g.place("barrier", [0, 0, 0])


def _coach(length, interior):
    glass = Mesh()
    trim = Mesh()
    door = Mesh()
    for sign in (-1, 1):
        trim.box((sign * 1.453, 0, 1.83), (0.012, length - 0.48, 0.24))
        trim.box((sign * 1.453, 0, 3.54), (0.012, length - 0.48, 0.083))
        for bay in range(3):
            y = (bay - 1) * length * 0.307
            pitch = length * 0.295
            for half in (-1, 1):
                centre = y + half * 0.35
                if interior:
                    for z, h in [(1.725, 1.14), (3.26, 0.23)]:
                        door.box((sign * 1.462, centre, z), (0.024, 0.675, h))
                    for edge in [-1, 1]:
                        door.box((sign * 1.462, centre + edge * 0.3, 2.72), (0.024, 0.075, 0.85))
                else:
                    door.box((sign * 1.462, centre, 2.265), (0.024, 0.675, 2.22))
                glass.box((sign * 1.478, y + half * 0.35, 2.72), (0.018, 0.525, 0.85))
                glass.box(
                    (sign * 1.463, y + half * (pitch * 0.25 + 0.36), 2.68),
                    (0.034, pitch * 0.5 - 0.96, 1.02),
                )
        end = sign * (length / 2 - 0.225)
        glass.box((0, end + sign * 0.018, 2.84), (2.57, 0.047, 1.09))
        trim.box((0, end + sign * 0.018, 2.08), (2.85, 0.045, 0.205))
        door.box((0, end + sign * 0.052, 2.84), (0.082, 0.055, 1.11))
        door.box((0, end + sign * 0.095, 3.455), (2.72, 0.21, 0.09))
        door.box((0, end + sign * 0.08, 1.26), (2.74, 0.16, 0.18))
        for x in (-0.63, 0.63):
            iron_y = end + sign * 0.068
            door.stem((x - 0.42, iron_y, 2.31), (x + 0.35, iron_y, 2.69), 0.021)
        door.box((0, sign * length * 0.23, 3.825), (1.94, length * 0.28, 0.29))
    return [
        (
            glass,
            "windows",
            [0.53, 0.76, 0.79] if interior else [0.023, 0.087, 0.108],
            dict(roughness=0.019, metal=0.012, transmission=0.983, surface="glazing")
            if interior
            else dict(roughness=0.08, metal=0.47),
        ),
        (trim, "livery", [0.019, 0.27, 0.245], dict(roughness=0.25, metal=0.42, surface="enamel")),
        (door, "doors", [0.3, 0.34, 0.38], dict(roughness=0.24, metal=0.67)),
    ]


def _bellows():
    """Continuous folded skin around the gap, just inside the car corner posts."""
    skin = Mesh()
    rings = []
    # The folds run under the end canopies. Round the shoulders and each crest.
    for i in range(6):
        y = (i - 3) * 0.056
        for dy, lift in ((0, 0), (0.016, 0.03), (0.023, 0.035), (0.033, 0.035), (0.04, 0.03)):
            w = 1.354 + lift
            h = 0.982 + lift
            rings.append(
                [
                    (
                        sx * (w - 0.085) + 0.085 * cos(t),
                        y + dy,
                        2.38 + sz * (h - 0.085) + 0.085 * sin(t),
                    )
                    for k, (sx, sz) in enumerate(((1, 1), (1, -1), (-1, -1), (-1, 1)))
                    for j in range(4)
                    for t in [(1 - k - j / 3) * pi / 2]
                ]
            )
    rings.append([(x, 0.168, z) for x, _, z in rings[0]])
    skin.loft(rings)
    return skin


def _jumper(hose, frame, fittings, x, span, top, bend, radius):
    """Sweep a round jumper down from two crimped sockets and around a U bend."""
    rings = []
    path = [(-span, top, 0)]
    for i in range(17):
        angle = i * pi / 16
        path.append((-span * cos(angle), bend - span * sin(angle), angle))
    path.append((span, top, pi))
    for y, z, angle in path:
        rings.append(
            [
                (
                    x + radius * cos(t),
                    y - radius * sin(t) * cos(angle),
                    z - radius * sin(t) * sin(angle),
                )
                for t in (tau * j / 12 for j in range(12))
            ]
        )
    hose.loft(rings)
    for sign in (-1, 1):
        y = sign * span
        frame.box((x, sign * (0.225 + span) / 2, top + 0.024), (0.069, 0.225 - span, 0.056))
        fittings.stem((x, y, top - 0.023), (x, y, top + 0.054), radius * 1.68, n=6)
        for offset in (0.027, 0.058):
            fittings.stem((x, y, top - offset), (x, y, top - offset - 0.012), radius * 1.26)


def _connection(g):
    frame, fittings, hose = Mesh(), Mesh(), Mesh()
    frame.box((0, 0, 1.31), (2.726, 0.17, 0.116))
    frame.box((0, 0, 3.427), (2.68, 0.08, 0.066))
    for end in (-1, 1):
        # Backing plates join the folds to both end walls.
        frame.box((0, end * 0.196, 2.38), (2.77, 0.061, 2.057))
        frame.box((0, end * 0.35, 0.94), (0.6, 0.24, 0.365))
        frame.stem((0, end * 0.36, 0.86), (0, end * 0.052, 0.86), 0.11, n=12)
        fittings.stem((0, end * 0.114, 0.86), (0, end * 0.056, 0.86), 0.138, n=12)
        for side in (-1, 1):
            x, y = side * 1.402, end * 0.196
            frame.box((x, y, 2.376), (0.061, 0.064, 2.272))
            fittings.stem((x, y - end * 0.03, 1.25), (x, y - end * 0.03, 3.48), 0.014)
            for z in (1.32, 1.49, 1.95, 2.19, 2.43, 2.67, 2.91, 3.15, 3.39):
                fittings.stem((side * 1.43, y, z), (side * 1.446, y, z), 0.014, n=6)
    frame.box((0, 0, 0.86), (0.32, 0.148, 0.26))
    fittings.stem((0, 0, 0.706), (0, 0, 1.026), 0.047)
    for side in (-1, 1):
        _jumper(hose, frame, fittings, side * 1.419, 0.13, 1.605, 1.301, 0.022)
        _jumper(hose, frame, fittings, side * 1.419, 0.074, 1.806, 1.422, 0.015)
    return (
        _bellows().register(g, "gangway", [0.069, 0.085, 0.094], roughness=0.46),
        frame.register(g, "drawgear", [0.127, 0.15, 0.17], metal=0.52, roughness=0.35),
        fittings.register(g, "couplings", [0.49, 0.5, 0.46], metal=0.77, roughness=0.27),
        hose.register(g, "jumpers", [0.016, 0.021, 0.025], roughness=0.32, smooth=True),
    )


def _underframe(g, length):
    chassis, steel = Mesh(), Mesh()
    # Leave the bogie envelopes clear even on the shortest coach.
    bay = (length - 8.8) / 3
    for side in (-1, 1):
        chassis.box((side * 1.272, 0, 1.055), (0.116, length - 0.48, 0.134))
        steel.box((side * 1.27, 0, 0.984), (0.148, length - 0.5, 0.017))
        for i in (-1, 0, 1):
            y = i * bay
            chassis.box((side * 0.87, y, 0.818), (0.66, bay - 0.11, 0.61))
            for end in (-1, 1):
                steel.box((side * 1.202, y + end * (bay / 2 - 0.108), 0.816), (0.026, 0.053, 0.55))
            for row in range(5):
                chassis.box((side * 1.214, y, 0.637 + row * 0.056), (0.04, bay * 0.62, 0.025))
        for end in (-1, 1):
            y = end * (length / 2 - 2.7)
            chassis.box((side * 1.043, y, 0.588), (0.16, 2.56, 0.175))
            for shift in (-1, 1):
                axle = y + shift
                if side == 1:
                    chassis.stem((-1.12, axle, 0.4), (1.12, axle, 0.4), 0.083, n=12)
                chassis.stem((side * 1.013, axle, 0.4), (side * 1.134, axle, 0.4), 0.171, n=16)
                steel.stem((side * 1.13, axle, 0.4), (side * 1.16, axle, 0.4), 0.107, n=12)
                x, spring = side * 1.06, y + shift * 0.53
                chassis.stem((x, spring, 0.66), (x, spring, 1.121), 0.102)
                for j in range(5):
                    z = 0.7 + j * 0.074
                    steel.stem((x, spring, z), (x, spring, z + 0.037), 0.134, n=12)
    return (
        chassis.register(g, "chassis", [0.113, 0.135, 0.15], metal=0.43, roughness=0.46),
        steel.register(g, "running_gear", [0.256, 0.282, 0.309], metal=0.68, roughness=0.32),
    )


def train(g, s):
    length = s.car_length_m
    body = Mesh()
    extras = []
    if g.detail and s.interior:
        extras = shell(body, length)
    else:
        body.box((0, 0, 2.4), (2.9, length - 0.45, 2.56))
    iron = Mesh()
    for end in (-1, 1):
        y = end * (length / 2 - 2.7)
        iron.box((0, y, 0.81), (2.0, 3.0, 0.62))
        for axle in (y - 1, y + 1):
            for side in (-1, 1):
                x = side * (s.gauge_m + 0.07) / 2
                iron.stem((x - 0.075, axle, 0.4), (x + 0.075, axle, 0.4), 0.4, n=16)
    body.register(g, "coach", [0.71, 0.72, 0.67], metal=0.57, roughness=0.22, surface="enamel")
    iron.register(g, "bogies", [0.05, 0.065, 0.07], metal=0.67)
    names = ["coach", "bogies"]
    if g.detail:
        names.extend(_underframe(g, length))
        for mesh, name, color, kwargs in _coach(length, s.interior) + extras:
            names.append(mesh.register(g, name, color, **kwargs))
        lamps = Mesh()
        for x in (-1.09, 1.09):
            lamps.stem((x, 0, 1.79), (x, 0.045, 1.79), 0.104, n=20)
        lamps.register(g, "lamps", [1, 0.86, 0.64], emission=5)
        g.place("lamps", (0, s.cars * length / 2 - 0.225, 0))
        lamps.register(g, "rear", [0.86, 0.012, 0.002], emission=2.5)
        g.place("rear", (0, -s.cars * length / 2 + 0.225, 0), yaw=3.141592653589793)
        if s.cars > 1:
            joints = _connection(g)
            for i in range(s.cars - 1):
                for key in joints:
                    g.place(key, (0, length * (i + 1 - s.cars / 2), 0))
    for i in range(s.cars):
        p = [0, length * (i - (s.cars - 1) * 0.5), 0]
        for key in names:
            g.place(key, p)


def facilities(g, s, n, x):
    """Cover the platform with drained paving, studded warning tiles and service lines."""
    length = s.length_m
    width = s.platform_width_m
    panels = Mesh()
    spacing = length / round(length / 0.6)
    lateral = width / round(width / 0.6)
    panels.box((0, 0, -0.011), (lateral - 0.004, spacing - 0.004, 0.022))
    panels.register(g, "slab", [0.24, 0.256, 0.282], roughness=0.48, surface="deck")
    for i in range(round(length / 0.6)):
        for j in range(round(width / 0.6)):
            g.place("slab", (1.68 + (j + 0.5) * lateral, -length / 2 + (i + 0.5) * spacing, 1.12))
    dots = Mesh()
    for i in range(5):
        for j in range(5):
            a, b = (i - 2) * 0.054, (j - 2) * 0.054
            dots.stem((a, b, 0), (a, b, 0.005), 0.015, 0.012, n=8)
    dots.register(g, "stud", [0.86, 0.53, 0.06], roughness=0.39)
    for j in range(int(length / 0.3)):
        g.place("stud", (2.13, -length / 2 + (j + 0.5) * 0.3, 1.128))

    lines = Mesh()
    for dx in [-0.35, 0.25, 0.39, width / 2 - 0.19]:
        lines.stem((x + dx, -length / 2, 4.53), (x + dx, length / 2, 4.53), 0.038, n=8)
    for i in range(round(width / 0.18)):
        lines.box((1.73 + i * 0.18, 0, 4.76), (0.045, length, 0.05))
    for i in range(n + 1):
        y = (length - 0.6) * (i / n - 0.5)
        lines.box((x, y, 1.19), (0.42, 0.42, 0.14))
        lines.box((x, y, 1.39), (0.27, 0.27, 0.38))
        lines.box((x, y, 3.15), (0.225, 0.225, 0.09))
        for dx in [-0.16, 0.16]:
            for dy in [-0.16, 0.16]:
                lines.stem((x + dx, y + dy, 1.25), (x + dx, y + dy, 1.291), 0.023, n=6)
    lines.register(g, "services", [0.085, 0.12, 0.16], metal=0.54)
    g.place("services", (0, 0, 0))

    board, numerals, trim = Mesh(), Mesh(), Mesh()
    board.box((0, 0, 0), (1.64, 0.15, 0.58))
    for dx in [-0.55, 0.55]:
        board.box((dx, 0, 0.685), (0.032, 0.032, 0.8))
    for side in [-1, 1]:
        # Raised enamel wayfinding, platform two and a route arrow.
        for z in [-0.174, 0, 0.174]:
            numerals.box((side * 0.47, 0.081 * side, z), (0.26, 0.014, 0.037))
        for j in [-1, 1]:
            numerals.box(
                (side * (0.47 - 0.111 * j), 0.081 * side, 0.085 * j), (0.038, 0.014, 0.174)
            )
        numerals.box((0, 0.081 * side, 0), (0.31, 0.014, 0.035))
        for j in [-1, 1]:
            numerals.stem(
                (-0.16 * side, 0.081 * side, 0), (-0.05 * side, 0.081 * side, j * 0.094), 0.021, n=6
            )
        trim.box((-0.56 * side, 0.081 * side, 0), (0.32, 0.014, 0.51))
    board.register(g, "sign", [0.009, 0.02, 0.033], metal=0.36)
    numerals.register(g, "number", [1, 0.95, 0.78], emission=2.2)
    trim.register(g, "route", [0.02, 0.49, 0.38], emission=0.85)
    for i in range(1, n, 2):
        for key in ("sign", "number", "route"):
            g.place(key, (x - 0.99, (length - 0.6) * (i / n - 0.5), 3.71))

    masts, wire = Mesh(), Mesh()
    span = length + 2 * s.approach_m
    for i in range(max(2, int(span / 16)) + 1):
        y = span * (i / max(2, int(span / 16)) - 0.5)
        masts.stem((-2.94, y, -0.5), (-2.94, y, 7.2), 0.115, 0.082)
        masts.box((-1.25, y, 6.65), (3.45, 0.108, 0.103))
        masts.stem((-2.94, y, 5.54), (-1.25, y, 6.65), 0.042)
        masts.stem((0, y, 5.7), (0, y, 6.65), 0.037)
        for k in range(5):
            masts.stem((0, y, 6 + 0.09 * k), (0, y, 6.039 + 0.09 * k), 0.105)
    for z in [5.7, 6.54]:
        wire.stem((0, -span / 2, z), (0, span / 2, z), 0.016, n=5)
    for mesh, name in [(masts, "mast"), (wire, "line")]:
        mesh.register(g, name, [0.074, 0.092, 0.11], roughness=0.5, metal=0.52)
        g.place(name, (0, 0, 0))


def shell(body, length):
    """Build a hollow car with glazed openings, straps, rails, seals and seating."""
    span = length - 0.45
    light, seals, seats, fittings = Mesh(), Mesh(), Mesh(), Mesh()
    body.box((0, 0, 1.18), (2.9, span, 0.12))
    body.box((0, 0, 3.615), (2.9, span, 0.13))
    for sign in [-1, 1]:
        x = sign * 1.414
        body.box((x, 0, 1.705), (0.072, span, 0.93))
        body.box((x, 0, 3.365), (0.072, span, 0.37))
        body.box((0, sign * (span / 2 - 0.035), 1.7675), (2.78, 0.07, 1.055))
        body.box((0, sign * (span / 2 - 0.035), 3.4675), (2.78, 0.07, 0.165))
        body.box((sign * 1.326, 0, 3.72), (0.19, span, 0.08))
        light.box((sign * 0.63, 0, 3.51), (0.14, span - 0.35, 0.058))
        fittings.stem((sign * 0.85, -span / 2, 3.285), (sign * 0.85, span / 2, 3.285), 0.019)
        for y in [-span / 2 + 0.095, span / 2 - 0.095]:
            fittings.stem((1.452 * sign, y, 1.19), (1.452 * sign, y, 3.62), 0.029, n=10)
            for j in range(14):
                z = 1.35 + j * 0.147
                fittings.stem(
                    (1.442 * sign, y + 0.063, z), (1.463 * sign, y + 0.063, z), 0.012, n=6
                )
        last = -span / 2
        for bay in range(3):
            y = (bay - 1) * length * 0.307
            for direction in [-1, 1]:
                edge = y + direction * 0.695
                seals.box((1.466 * sign, edge, 2.27), (0.034, 0.036, 2.24))
                fittings.box((1.477 * sign, edge - direction * 0.054, 2.09), (0.016, 0.058, 0.185))
                fittings.box((1.48 * sign, y + direction * 0.35, 1.242), (0.016, 0.634, 0.072))
                for k in [-1, 1]:
                    seals.box(
                        (1.481 * sign, y + direction * 0.35 + k * 0.266, 2.72), (0.022, 0.025, 0.87)
                    )
                    seals.box(
                        (1.481 * sign, y + direction * 0.35, 2.72 + k * 0.425), (0.022, 0.54, 0.029)
                    )
                d = length * 0.295
                centre = y + direction * (d * 0.25 + 0.36)
                half = d * 0.25 - 0.48
                start, stop = centre - half, centre + half
                if start > last:
                    segments = (
                        [(last, y - 0.7), (y + 0.7, start)] if direction > 0 else [(last, start)]
                    )
                    for low, high in segments:
                        if high > low:
                            body.box((x, (low + high) / 2, 2.675), (0.072, high - low, 1.01))
                last = stop
                for k in [-1, 1]:
                    seals.box((1.455 * sign, centre + half * k, 2.68), (0.053, 0.055, 1.11))
                    seals.box((1.455 * sign, centre, 2.68 + k * 0.527), (0.053, half * 2, 0.045))
                seals.box((1.48 * sign, centre, 2.91), (0.012, half * 2, 0.018))
                seats.box((1.07 * sign, centre, 1.625), (0.51, half * 2, 0.17))
                seats.box((1.289 * sign, centre, 1.888), (0.096, half * 2, 0.47))
                fittings.stem((0.81 * sign, start, 1.236), (0.81 * sign, start, 3.55), 0.022)
                for j in range(3):
                    v = centre + (j - 1) * half * 0.69
                    fittings.stem((sign * 0.85, v, 3.285), (sign * 0.85, v, 2.978), 0.012, n=5)
                    fittings.stem(
                        (sign * 0.85, v - 0.07, 2.977), (sign * 0.85, v + 0.07, 2.977), 0.017
                    )
        body.box((x, (last + span / 2) / 2, 2.675), (0.072, span / 2 - last, 1.01))
        for z in [1.34, 1.43, 1.52, 1.61]:
            fittings.box((1.451 * sign, 0, z), (0.008, span, 0.019))
        for y in (-span / 2, span / 2):
            body.box((1.334 * sign, y, 2.86), (0.1, 0.09, 1.25))
    return [
        (light, "ceiling", [1, 0.77, 0.495], dict(emission=4)),
        (seals, "seal", [0.008, 0.012, 0.018], dict(roughness=0.46)),
        (seats, "seats", [0.036, 0.19, 0.21], dict(roughness=0.68)),
        (fittings, "hardware", [0.34, 0.39, 0.415], dict(roughness=0.22, metal=0.74)),
    ]
