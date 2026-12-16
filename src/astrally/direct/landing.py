"""World-locked shallow water and sample-accurate footstep stems for hybrid previews."""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np
from PIL import Image
from pydantic import Field

from astrally.movie.audio import wav_layout
from astrally.movie.project import Record, Text, sha256

from .backends import Data
from .pose import Positive
from .rife import _png

RATE = 48_000


class Water(Record):
    mask: Text
    sound: Text
    speed_m_s: Positive = Field(default=0.72, le=20)
    lifetime_s: Positive = Field(default=0.8, le=10)


def active(events: Data, frame: int, fps: int, water: Water) -> Data:
    states = {}
    for key, event in events.items():
        # Subtract integer cross-products first, including off-grid native impacts.
        hz = event["fps"]
        age = (frame * hz - event["frame"] * fps) / (fps * hz)
        if 0 <= age < water.lifetime_s:
            states[key] = dict(
                age_s=age,
                radius_m=water.speed_m_s * age,
                strength=1 - age / water.lifetime_s,
            )
    return states


def _ripple(
    rgb: np.ndarray, mask: np.ndarray, matrix: np.ndarray, center: list[float], state: Data
) -> None:
    # Invert the projection restricted to the horizontal plane through the impact.
    # Only sample visible water, including at the displaced reflection coordinate.
    x, y, z = center
    plane = matrix[:, [0, 2, 3]].copy()
    plane[:, 2] += y * matrix[:, 1]
    try:
        inverse = np.linalg.inv(plane)
    except np.linalg.LinAlgError as exc:
        raise ValueError("Water plane passes through the camera") from exc
    height, width = mask.shape
    radius = state["radius_m"]
    strength = state["strength"]
    source = rgb.copy()
    for top in range(0, height, 128):
        v, u = np.nonzero(mask[top : top + 128])
        v += top
        coords = inverse @ np.array([u + 0.5, v + 0.5, np.ones(len(u))])
        valid = coords[2] > 1e-9
        u, v = u[valid], v[valid]
        dx, dz = coords[:2, valid] / coords[2, valid] - np.array([[x], [z]])
        offset = (np.hypot(dx, dz) - radius) / 0.035
        near = np.abs(offset) < 3
        offset, u, v = offset[near], u[near], v[near]
        wavelet = np.exp(-(offset**2)) * strength
        shift = np.rint(height * 0.018 * offset * wavelet).astype(int)
        sample = np.clip(v + shift, 0, height - 1)
        sample = np.where(mask[sample, u] > 0, sample, v)
        reflected = source[sample, u] + 50 * wavelet[:, None]
        mix = mask[v, u, None] / 255
        rgb[v, u] = np.rint(source[v, u] * (1 - mix) + reflected * mix).clip(0, 255)


def _spray(
    rgb: np.ndarray,
    depth: np.ndarray,
    matrix: np.ndarray,
    center: list[float],
    age: float,
    focal: float,
) -> None:
    # Stable particle IDs. Project the same ballistic trajectories for every camera.
    height, width = depth.shape
    for i in range(18):
        dy = age * (1.0 + 0.22 * (i % 5) - 4.905 * age)
        if dy <= 0:
            continue
        radius = (0.38 + 0.07 * (i % 7)) * age
        angle = i * 2.39996
        point = center + np.array([radius * math.cos(angle), dy, radius * math.sin(angle)])
        u, v, z = matrix[:, :3] @ point + matrix[:, 3]
        if z <= 1e-6:
            continue
        u, v = u / z, v / z
        r = max(0.65, focal * 0.005 / z)
        left, right = max(0, math.floor(u - r)), min(width, math.ceil(u + r))
        top, bottom = max(0, math.floor(v - r)), min(height, math.ceil(v + r))
        if right <= left or bottom <= top:
            continue
        yy, xx = np.ogrid[top:bottom, left:right]
        visible = (xx + 0.5 - u) ** 2 + (yy + 0.5 - v) ** 2 <= r**2
        visible &= depth[top:bottom, left:right] >= z
        rgb[top:bottom, left:right][visible] = (207, 235, 248)


def draw(
    plate: Image.Image, depth: np.ndarray, mask_path: Path, row: Data, events: Data, states: Data
) -> None:
    if not states:
        return
    mask = np.asarray(_png(mask_path, plate.size).convert("L"))
    rgb = np.array(plate)
    matrix = np.array(row["projection"])
    for key, state in states.items():
        _ripple(rgb, mask, matrix, events[key]["position_m"], state)
    for key, state in states.items():
        _spray(
            rgb, depth, matrix, events[key]["position_m"], state["age_s"], row["camera"]["focal_px"]
        )
    plate.paste(Image.fromarray(rgb))


def stem(source: Path, out: Path, events: Data, start: int, end: int, fps: int) -> Data:
    channels, rate, count, offset = wav_layout(source)
    if rate != RATE:
        raise ValueError("Expected a 48 kHz landing sound")
    sound = np.memmap(source, dtype="<i2", mode="r", offset=offset, shape=(count, channels))
    first, stop = start * RATE // fps, end * RATE // fps
    cues = {key: event["frame"] * RATE // event["fps"] - first for key, event in events.items()}
    with wave.open(str(out), "wb") as wav:
        wav.setparams((channels, 2, RATE, stop - first, "NONE", ""))
        for a in range(0, stop - first, RATE):
            b = min(stop - first, a + RATE)
            block = np.zeros((b - a, channels), dtype=np.int64)
            for onset in cues.values():
                lo, hi = max(a, onset), min(b, onset + count)
                if lo < hi:
                    block[lo - a : hi - a] += sound[lo - onset : hi - onset]
            if np.any(block < -32768) or np.any(block > 32767):
                raise ValueError("Overlapping landing sounds clip, reduce source level")
            wav.writeframesraw(block.astype("<i2").tobytes())
    return dict(file=out.name, sha256=sha256(out), rate=RATE, samples=stop - first, onsets=cues)
