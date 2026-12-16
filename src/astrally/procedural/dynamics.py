"""Fixed-step, translation-only rigid boxes with swept contacts on the world clock."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, pairwise
from math import copysign, hypot, sqrt

from astrally.direct.timeline import PHYSICS_HZ

from .runtime import rigid_state

_EPS = 1e-9


@dataclass
class _Box:
    name: str
    p: list[float]
    v: list[float]
    inv_mass: float
    gravity: float
    az: float = 0.0

    def advance(self, dt):
        for i in range(3):
            self.p[i] += self.v[i] * dt
        self.p[2] += 0.5 * self.az * dt * dt
        self.v[2] += self.az * dt

    def record(self, track, t):
        if track:
            p, v = rigid_state(track, t)
            if track[-1][7] == self.az and all(
                abs(x - y) < _EPS for x, y in zip(p + v, self.p + self.v, strict=True)
            ):
                return
            if track[-1][0] == t:
                track.pop()
        track.append([t, *self.p, *self.v, self.az])


@dataclass
class _Pair:
    a: _Box
    b: _Box  # Empty name denotes the body's private horizontal floor.
    reach: list[float]
    bounce: float
    friction: float
    active: bool = False
    support: float = 0

    def contact(self):
        if not self.b.name:
            depth = self.b.p[2] - self.a.p[2]
            return (2, 1, depth) if depth >= -_EPS else None
        delta = [self.a.p[i] - self.b.p[i] for i in range(3)]
        depth = [self.reach[i] - abs(delta[i]) for i in range(3)]
        shallow = min(depth)
        if shallow < -_EPS:
            return None
        # At a flush seam the box slides along the common face. Only block an
        # edge crossing if it would enter both slabs.
        axis = min(
            (i for i in range(3) if depth[i] <= shallow + _EPS),
            key=lambda i: copysign(1, delta[i]) * (self.b.v[i] - self.a.v[i]),
        )
        return axis, copysign(1, delta[axis]), depth[axis]

    def sweep(self, limit):
        """Earliest inward crossing of a face, checked against the two remaining slabs."""
        a, b = self.a, self.b
        p = [a.p[i] - b.p[i] for i in range(3)]
        v = [a.v[i] - b.v[i] for i in range(3)]
        az = a.az - b.az
        for axis in range(3) if b.name else (2,):
            acc = az if axis == 2 else 0
            speed = v[axis]
            if abs(speed) + abs(acc) * limit < _EPS:
                continue
            for sign in (1, -1) if b.name else (1,):
                gap = sign * p[axis] - self.reach[axis]
                u, g = sign * speed, sign * acc
                if abs(g) < _EPS:
                    if u >= -_EPS:
                        continue
                    t = -gap / u
                else:
                    # Select the root with negative derivative. Rationalise for
                    # an approaching body close to a surface.
                    disc = u * u - 2 * g * gap
                    if disc <= 0:
                        continue
                    t = 2 * gap / (sqrt(disc) - u) if u < 0 else (-u - sqrt(disc)) / g
                if not 0 < t < limit or (self.active and abs(gap) < _EPS and u <= _EPS):
                    continue
                if not b.name or all(
                    abs(p[j] + v[j] * t + (0.5 * az * t * t if j == 2 else 0))
                    <= self.reach[j] + _EPS
                    for j in range(3)
                    if j != axis
                ):
                    limit = t
        return limit

    def slide(self, axis, impulse):
        """Clamp tangential impulse to the Coulomb cone, never reversing slip."""
        a, b = self.a, self.b
        i, j = (axis + 1) % 3, (axis + 2) % 3
        slip = hypot(a.v[i] - b.v[i], a.v[j] - b.v[j])
        if slip < _EPS:
            return
        scale = min(1 / (a.inv_mass + b.inv_mass), self.friction * impulse / slip)
        for k in (i, j):
            drag = (a.v[k] - b.v[k]) * scale
            a.v[k] -= drag * a.inv_mass
            b.v[k] += drag * b.inv_mass

    def resolve(self, axis, sign, depth, grounded):
        a, b = self.a, self.b
        weight = a.inv_mass + b.inv_mass
        if depth > _EPS:
            a.p[axis] += sign * depth * a.inv_mass / weight
            b.p[axis] -= sign * depth * b.inv_mass / weight
        approach = sign * (b.v[axis] - a.v[axis])
        if approach <= _EPS:
            return 0
        # Stop sub-tick gravity bounces from producing an infinite sequence of impacts.
        top, bottom = (a, b) if sign > 0 else (b, a)
        supported = axis == 2 and top.inv_mass and bottom.name in grounded
        gravity = top.gravity if supported else abs(a.gravity - b.gravity)
        threshold = gravity / PHYSICS_HZ if axis == 2 else 0
        bounce = self.bounce if approach > threshold else 0
        if supported:
            # Transmit a downward hit through an already supported column in
            # one pass, even when the falling body outweighs its support.
            impulse = (1 + bounce) * approach / top.inv_mass
            top.v[2] += impulse * top.inv_mass
            while bottom.name in grounded:
                bottom, support, event = grounded[bottom.name]
                event["impulse_ns"] += impulse
                support.slide(axis, impulse)
        else:
            impulse = (1 + bounce) * approach / weight
            a.v[axis] += sign * impulse * a.inv_mass
            b.v[axis] -= sign * impulse * b.inv_mass
        self.slide(axis, impulse)
        return impulse


def _grounded(contacts):
    """Trace resting columns from static bases upward, independent of name order."""
    grounded = {}
    for pair, axis, sign, event in sorted(contacts, key=lambda c: max(c[0].a.p[2], c[0].b.p[2])):
        if axis != 2:
            continue
        top, bottom = (pair.a, pair.b) if sign > 0 else (pair.b, pair.a)
        if (
            top.inv_mass
            and abs(top.v[2]) < _EPS
            and (not bottom.inv_mass or bottom.name in grounded)
        ):
            grounded.setdefault(top.name, (bottom, pair, event))
    return grounded


def _resolve(pairs, t, events, defects):
    contacts = []
    for pair in pairs:
        face = pair.contact()
        if face is None:
            pair.active = False
            continue
        axis, sign, depth = face
        a, b = pair.a.name, pair.b.name
        if depth > 1e-5:
            if b:
                defects.setdefault(
                    f"{a}/{b}", dict(kind="overlap", nodes=[a, b], time=t, depth_m=depth)
                )
            else:
                defects.setdefault(a, dict(kind="below_floor", node=a, depth_m=depth))
        normal = [0, 0, 0]
        normal[axis] = sign
        event = dict(
            node=a, kind="contact" if b else "floor", time=t, normal=normal, impulse_ns=0.0
        )
        if b:
            event["other"] = b
        contacts.append((pair, axis, sign, event))
        pair.support = 0
    # Propagate impulses through simultaneous contacts, including supported stacks.
    for _ in range(512):
        changed = False
        grounded = _grounded(contacts)
        for pair, axis, sign, event in contacts:
            face = pair.contact()
            if face is None:
                continue
            impulse = pair.resolve(axis, sign, face[2], grounded)
            if impulse or face[2] > _EPS:
                changed = True
                event["impulse_ns"] += impulse
        if not changed:
            break
    else:
        raise ValueError("rigid contact constraints did not converge")
    for pair, _axis, _sign, event in contacts:
        if not pair.active or event["impulse_ns"] > _EPS:
            events.append(event)
        pair.active = True
    return contacts


def _support(contacts):
    """Project gravity along touching faces and accumulate normal load for friction."""
    grounded = _grounded(contacts)
    for name, (bottom, pair, _event) in reversed(grounded.items()):
        top = pair.a if pair.a.name == name else pair.b
        top.az = 0.0
        pair.support += top.gravity / top.inv_mass
        if bottom.name in grounded:
            grounded[bottom.name][1].support += pair.support
    # Unsupported touching bodies can still have different free-fall accelerations.
    for _ in range(512):
        changed = False
        for pair, axis, sign, _event in contacts:
            a, b = pair.a, pair.b
            if axis != 2 or abs(a.v[2] - b.v[2]) > _EPS:
                continue
            closing = sign * (b.az - a.az)
            if closing <= _EPS:
                continue
            force = closing / (a.inv_mass + b.inv_mass)
            a.az += sign * force * a.inv_mass
            b.az -= sign * force * b.inv_mass
            pair.support += force
            changed = True
        if not changed:
            break
    else:
        raise ValueError("rigid support constraints did not converge")


def _include_extrema(track, duration):
    """The renderer bounds the swept box from keys, so include every apex and endpoint."""
    if track[-1][0] < duration:
        p, v = rigid_state(track, duration)
        track.append([duration, *p, *v, track[-1][7]])
    keys = []
    for key, following in pairwise(track):
        keys.append(key)
        if key[7] < 0 and key[6] > 0:
            apex = key[0] - key[6] / key[7]
            if key[0] < apex < following[0]:
                p, v = rigid_state(track, apex)
                keys.append([apex, *p, *v, key[7]])
    keys.append(track[-1])
    return keys


def solve(nodes, specs, duration):
    """Bake immutable, random-access ballistic segments, independent of render cadence."""
    boxes = []
    pairs = []
    moving = []
    for name, node in sorted(nodes.items()):
        if "mode" not in node:
            continue
        spec = specs[name]
        dynamic = spec.mode == "dynamic"
        box = _Box(
            name,
            node["origin"].copy(),
            node["velocity"].copy(),
            1 / spec.mass_kg if dynamic else 0,
            spec.gravity_m_s2 if dynamic else 0,
        )
        boxes.append(box)
        if dynamic:
            moving.append(box)
            node["track"] = []
            if "floor" in node:
                floor = _Box("", [0, 0, node["floor"]], [0, 0, 0], 0, 0)
                pairs.append(_Pair(box, floor, [0, 0, 0], spec.restitution, spec.friction))
    for a, b in combinations(boxes, 2):
        if not (a.inv_mass or b.inv_mass):
            continue
        sa, sb = specs[a.name], specs[b.name]
        reach = [(sa.size_m[i] + sb.size_m[i]) * 0.5 for i in range(3)]
        pairs.append(
            _Pair(a, b, reach, max(sa.restitution, sb.restitution), sqrt(sa.friction * sb.friction))
        )

    events, defects = [], {}
    if len(boxes) ** 2 * duration * PHYSICS_HZ > 20_000_000:
        raise ValueError("split the rigid body simulation into smaller worlds")
    t = 0.0
    tick = 1
    impacts = 0
    while True:
        stop = min(tick / PHYSICS_HZ, duration)
        contacts = _resolve(pairs, t, events, defects)
        for box in moving:
            box.az = -box.gravity
        _support(contacts)
        for box in moving:
            if abs(box.v[2]) < _EPS:
                box.v[2] = 0.0
            if abs(box.az) < _EPS:
                box.az = 0.0
            box.record(nodes[box.name]["track"], t)
        if t >= duration:
            break
        dt = stop - t
        for pair in pairs:
            dt = pair.sweep(dt)
        for box in moving:
            box.advance(dt)
        for pair, axis, _sign, _event in contacts:
            if pair.support:
                pair.slide(axis, pair.support * dt)
        if dt == stop - t:
            t = stop
            tick += 1
            impacts = 0
        else:
            t += dt
            impacts += 1
            if impacts > 64:
                raise ValueError("too many impacts in one physics step")
    for box in moving:
        node = nodes[box.name]
        node["track"] = _include_extrema(node["track"], duration)
    return dict(hz=PHYSICS_HZ, contacts=events, defects=defects)
