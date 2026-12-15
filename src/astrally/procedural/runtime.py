"""Absolute-time evaluation. Also imported directly by Blender's Python."""

import math
from bisect import bisect_right

import numpy as np


def sunlight(env, t):
    x, y, z = env["sun"]
    a = t * env["sun_rate"]
    return [x * math.cos(a) - y * math.sin(a), y * math.cos(a) + x * math.sin(a), z]


def wave(vertices, motion, t):
    result = np.array(vertices, dtype=float)
    q = math.tau * t / motion["period"]
    result[:, 2] += motion["amplitude"] * np.sin(q + 0.65 * result[:, 0] + 0.32 * result[:, 1])
    return result


def rigid_state(track, t):
    """Sparse right-continuous keys store absolute position, velocity and vertical acceleration."""
    i = bisect_right(track, t, key=lambda key: key[0]) - 1
    start, x, y, z, vx, vy, vz, az = track[max(0, i)]
    dt = t - start
    return (
        [x + vx * dt, y + vy * dt, z + (vz + 0.5 * az * dt) * dt],
        [vx, vy, vz + az * dt],
    )


def sample(rows, proto, env, t):
    """Evaluate immutable rest rows at any time, including fractional shutter times."""
    if (proto["motion"] or {}).get("kind") == "rigid":
        state = rows.astype(float)
        state[:, :3] = rigid_state(proto["motion"]["track"], t)[0]
        return state
    state = rows.copy()
    state[:, :3] += np.asarray(proto["velocity"]) * t
    motion = proto["motion"]
    if not motion:
        return state
    kind = motion["kind"]
    a = motion["amplitude"]
    if kind == "gravity":
        state[:, 2] = np.maximum(a, state[:, 2] - 4.905 * t**2)
        return state
    speed = motion["speed"]
    omega = math.tau / motion["period"]
    phase = rows[:, 5].astype(float)
    q = phase + omega * t
    if kind == "school":
        state[:, 0] += speed * t
        state[:, 1] += a * (np.sin(q) - np.sin(phase))
        state[:, 2] += 0.3 * a * (np.cos(q) - np.cos(phase))
        state[:, 4] += np.arctan2(a * omega * np.cos(q), speed)
    elif kind == "rain":
        drop = (speed * t + phase / math.tau * a) % a
        state[:, :2] += (drop / speed)[:, None] * np.asarray(env["wind"][:2])
        state[:, 2] -= drop
    elif kind == "sway":
        state[:, :3] += (a * np.sin(q))[:, None] * np.asarray(env["wind"])
    elif kind != "wave":
        raise ValueError(f"unknown motion {kind}")
    return state


def velocity(rows, proto, env, t):
    motion = proto["motion"]
    if motion and motion["kind"] == "rigid":
        return np.tile(rigid_state(motion["track"], t)[1], (len(rows), 1))
    v = np.tile(np.array(proto["velocity"], dtype=float), (len(rows), 1))
    if not motion:
        return v
    kind = motion["kind"]
    if kind == "gravity":
        z = rows[:, 2] + v[:, 2] * t - 4.905 * t**2
        vertical = v[:, 2] - 9.81 * t
        airborne = (z > motion["amplitude"]) | ((z == motion["amplitude"]) & (vertical > 0))
        v[:, 2] = np.where(airborne, vertical, 0)
    elif kind == "rain":
        v += [*env["wind"][:2], -motion["speed"]]
    else:
        omega = math.tau / motion["period"]
        q = rows[:, 5].astype(float) + omega * t
        factor = motion["amplitude"] * omega
        if kind == "school":
            v[:, 0] += motion["speed"]
            v[:, 1] += factor * np.cos(q)
            v[:, 2] -= 0.3 * factor * np.sin(q)
        elif kind == "sway":
            v += (factor * np.cos(q))[:, None] * np.asarray(env["wind"])
    return v
