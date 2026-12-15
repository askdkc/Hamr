"""Content-addressed instance pages and conservative time-dependent cell bounds."""

from __future__ import annotations

import hashlib
import re

import numpy as np

from .runtime import rigid_state

PAGE_SIZE = 4096


def read_block(root, pin, byte_count):
    if not re.fullmatch("[0-9a-f]{64}", pin):
        raise ValueError("invalid cell hash")
    path = root / "cells" / (pin + ".bin")
    if (
        path.is_symlink()
        or path.resolve().parent != root.resolve() / "cells"
        or path.stat().st_size != byte_count
    ):
        raise ValueError(f"invalid cell: {pin}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin:
        raise ValueError(f"changed cell: {pin}")
    return data


def read_cell(root, cell):
    if cell["file"] != f"cells/{cell['sha256']}.bin":
        raise ValueError("invalid cell path")
    return np.frombuffer(read_block(root, cell["sha256"], 32 * cell["count"]), "<f4").reshape(-1, 8)


def instance(root, world, identifier):
    """Each lookup page maps stable slot numbers to prototype-local cell ordinals."""
    key, _, tail = identifier.rpartition("/")
    if key not in world["prototypes"] or not re.fullmatch("0|[1-9][0-9]{0,8}", tail):
        raise ValueError(f"object not found: {identifier}")
    index = int(tail)
    cells = [c for c in world["chunks"] if c["prototype"] == key]
    table = world.get("lookup", {}).get(key)
    if table:
        if index >= table["count"]:
            raise ValueError(f"object not found: {identifier}")
        page, slot = divmod(index, PAGE_SIZE)
        size = min(PAGE_SIZE, table["count"] - page * PAGE_SIZE)
        data = read_block(root, table["pages"][page], size * 4)
        ordinal = int(np.frombuffer(data, "<u4")[slot])
        if ordinal >= len(cells):
            raise ValueError(f"invalid cell index for {identifier}")
        cells = [cells[ordinal]]
    for cell in cells:
        rows = read_cell(root, cell)
        selected = rows[rows[:, 6] == index]
        if len(selected):
            return world["prototypes"][key], selected
    raise ValueError(f"object not found: {identifier}")


def may_contain(chunk, proto, env, t, point, radius):
    """Query instance pivots. Include all phases, using swept bounds for periodic rules."""
    motion = proto["motion"] or {}
    kind = motion.get("kind")
    if kind == "rigid":
        centre, _ = rigid_state(motion["track"], t)
        return np.linalg.norm(point - centre) <= radius
    offset = np.asarray(proto["velocity"], float) * t
    low = np.asarray(chunk["min"]) + offset
    high = np.asarray(chunk["max"]) + offset
    a = motion.get("amplitude", 0)
    if kind == "school":
        low += [motion["speed"] * t, -2 * a, -0.6 * a]
        high += [motion["speed"] * t, 2 * a, 0.6 * a]
    elif kind == "sway":
        extent = np.abs(env["wind"]) * a
        low -= extent
        high += extent
    elif kind == "rain":
        drift = np.array([*env["wind"][:2], -motion["speed"]]) * a / motion["speed"]
        low += np.minimum(drift, 0)
        high += np.maximum(drift, 0)
    elif kind == "gravity":
        low[2] = max(a, low[2] - 4.905 * t * t)
        high[2] = max(a, high[2] - 4.905 * t * t)
    elif kind not in (None, "wave"):
        return True
    # Positions are evaluated in float32, including at large offsets.
    tolerance = (
        8 * np.finfo(np.float32).eps * (1 + np.max(np.abs(offset) + np.abs(low) + np.abs(high)))
    )
    return np.linalg.norm(point - np.clip(point, low, high)) <= radius + tolerance
