"""Render node-attached sources to the existing movie harness's stereo master format."""

import math
import os
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from astrally.movie import media

from .observe import node_at, pose

RATE = 48000


def _gains(world, camera, node, t):
    view = pose(world, camera, t)
    eye = np.array(view["position"])
    direction = np.cross(np.array(view["target"], float) - eye, [0, 0, 1])
    direction /= max(1e-9, np.linalg.norm(direction))
    offset = node_at(node, t) - eye
    distance = np.linalg.norm(offset)
    pan = np.clip(offset @ direction / max(1e-9, distance), -1, 1)
    return np.sqrt([0.5 - 0.5 * pan, 0.5 + 0.5 * pan]) / max(1, distance)


def _wind(t, seed, rate):
    # Interpolate octave noise on the absolute clock, continuous across audio blocks.
    x = t * rate
    k = np.floor(x)
    u = x - k
    u = u * u * (3 - 2 * u)

    def key(i):
        v = np.sin(i * 42.157 + seed) * 27129.13
        return v - np.floor(v) - 0.5

    return key(k) * (1 - u) + key(k + 1) * u


def soundtrack(world, camera, path, frames, fps):
    # Hash each absolute sample for noise so seeking or changing block size cannot reseed it.
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, RATE, 0, "NONE", ""))
        count = frames * RATE // fps
        for start in range(0, count, 480):
            end = min(start + 480, count)
            samples = np.arange(start, end)
            block = np.zeros((len(samples), 2))
            u = ((samples - start) / (end - start))[:, None]
            for i, s in enumerate(world["sounds"]):
                t = samples / RATE - s["start"]
                length = min(s["seconds"], world["duration"] - s["start"])
                if t[-1] < 0 or t[0] >= length:
                    continue
                node = world["nodes"][s["source"]]
                a = _gains(world, camera, node, start / RATE)
                b = _gains(world, camera, node, min(world["duration"], end / RATE))
                x = (samples + world["recipe"]["seed"] + i * 2309).astype(np.uint32)
                x = (x ^ (x >> 16)) * np.uint32(0x7FEB352D)
                x = (x ^ (x >> 15)) * np.uint32(0x846CA68B)
                noise = (x ^ (x >> 16)).astype(float) / 2**31 - 1
                phase = math.tau * s["frequency"] * t
                if s["kind"] == "impact":
                    signal = (
                        0.5 * np.sin(phase) + 0.28 * np.sin(phase * 2.75) + noise * 0.19
                    ) * np.exp(-18 * np.maximum(0, t))
                elif s["kind"] in ("breeze", "current"):
                    hz = 140 if s["kind"] == "current" else 960
                    signal = sum(
                        _wind(t, world["recipe"]["seed"] + i + k, hz * 2**k) / 2 ** (0.6 * k)
                        for k in range(4)
                    )
                    signal *= 0.85 + 0.35 * np.sin(3 * t + i)
                    if s["kind"] == "current":
                        signal += 0.14 * np.sin(phase + 0.65 * np.sin(t * 8))
                elif s["kind"] == "rain":
                    signal = 0.59 * noise + 0.36 * _wind(t, i, 4800)
                elif s["kind"] == "rail":
                    signal = (
                        0.5 * np.sin(phase)
                        + 0.22 * np.sin(phase * 2.01)
                        + noise * (0.1 + 0.5 * np.exp(-30 * (t % 0.33)))
                    )
                else:
                    signal = np.sin(phase)
                envelope = np.clip(
                    np.minimum(t, length - t) * (1800 if s["kind"] == "impact" else 80), 0, 1
                )
                block += (signal * envelope * s["gain"])[:, None] * (a * (1 - u) + b * u)
            wav.writeframes((np.clip(block, -1, 1) * 32767).astype("<i2").tobytes())


def assemble(world, camera, out, frames, fps, width, height):
    # Encode away from the published files. A failed encoder leaves the sealed
    # frames available for a second attempt without consuming any Cycles work.
    with TemporaryDirectory(dir=out) as folder:
        stage = Path(folder)
        receipt = _encode(world, camera, out, stage, frames, fps, width, height)
        for name in ("picture.mov", "master.wav", "film.mov"):
            os.replace(stage / name, out / name)
        return receipt


def _encode(world, camera, out, stage, frames, fps, width, height):
    pcm = stage / "master.wav"
    video = stage / "picture.mov"
    soundtrack(world, camera, pcm, frames, fps)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-n",
            "-framerate",
            str(fps),
            "-i",
            str(out / "frame-%06d.png"),
            "-frames:v",
            str(frames),
            "-vf",
            "setsar=1",
            *media.LOSSLESS_VIDEO,
            str(video),
        ],
        check=True,
        timeout=1800,
    )
    return media.assemble(
        [video], pcm, stage / "film.mov", counts=[frames], fps=fps, width=width, height=height
    )
