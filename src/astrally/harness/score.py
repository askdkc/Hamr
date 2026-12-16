"""Editable music-box cues on the world's zero-based frame clock."""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import Field

from astrally.movie.project import Record

_RATE = 48_000
_Audio = NDArray[np.float64]
_Voice = Literal["velvet", "glass", "tick"]


class Note(Record):
    """MIDI 69 is A440. Pan goes from left (-1) to right (+1)."""

    frame: int = Field(ge=0, le=599)
    voice: _Voice
    midi: int = Field(ge=24, le=96)
    level: float = Field(ge=0, le=1, allow_inf_nan=False)
    pan: float = Field(default=0.0, ge=-1, le=1, allow_inf_nan=False)
    # Entire audible duration including the release and reflections.
    seconds: float = Field(ge=0.001, le=6, allow_inf_nan=False)


class Score(Record):
    version: Literal["astrally.score/1"] = "astrally.score/1"
    gain: float = Field(default=1.0, ge=0, le=1, allow_inf_nan=False)
    notes: list[Note] = Field(max_length=96)

    def check_duration(self, frames: int) -> None:
        if type(frames) is not int or not 1 <= frames <= 600:
            raise ValueError("Expected 1 to 600 frames")
        for i, note in enumerate(self.notes):
            if note.frame >= frames:
                raise ValueError(f"Score note {i} starts outside the world at frame {note.frame}")


def _stride(fps: int) -> int:
    if type(fps) is not int or fps not in (12, 24, 25, 30, 48, 50, 60):
        raise ValueError("Expected a supported world frame rate")
    return _RATE // fps


def theme(frames: int, fps: int, reveal: int) -> dict[str, Any]:
    """The Astronomer's Key. A suspended pickup opens into D major nine."""
    _stride(fps)
    score = Score(notes=[])
    score.check_duration(frames)
    if type(reveal) is not int or not 0 <= reveal < frames:
        raise ValueError("Reveal must be a frame in the world")

    # Offsets here are in 24ths of a second. The JSON contains only absolute
    # frame numbers so the artist can move or delete individual strikes.
    def cue(
        offset: int, voice: _Voice, midi: int, level: float, pan: float, seconds: float
    ) -> None:
        frame = reveal + round(offset * fps / 24)
        if 0 <= frame < frames:
            score.notes.append(
                Note(frame=frame, voice=voice, midi=midi, level=level, pan=pan, seconds=seconds)
            )

    cue(-36, "velvet", 45, 0.36, -0.08, 1.94)
    cue(-31, "velvet", 52, 0.22, 0.14, 1.58)
    cue(-32, "glass", 69, 0.32, -0.38, 1.65)
    cue(-28, "glass", 81, 0.155, 0.55, 1.54)
    cue(-21, "glass", 76, 0.20, 0.30, 1.69)
    cue(-16, "glass", 78, 0.205, 0.10, 1.55)
    cue(-12, "glass", 85, 0.085, -0.21, 1.15)
    cue(-10, "glass", 88, 0.075, 0.4, 1.11)
    # Low D and its open fifth carry the reveal. The third, seventh and
    # ninth unfold above them, followed by a high answering figure.
    cue(0, "velvet", 38, 0.51, -0.04, 2.56)
    cue(0, "velvet", 45, 0.30, 0.17, 2.20)
    cue(0, "glass", 74, 0.38, -0.14, 2.18)
    cue(1, "glass", 86, 0.14, 0.29, 2.06)
    cue(3, "velvet", 66, 0.20, -0.44, 1.91)
    cue(7, "velvet", 62, 0.16, 0.23, 1.93)
    cue(11, "glass", 69, 0.16, 0.37, 1.64)
    cue(15, "glass", 73, 0.11, 0.14, 1.58)
    cue(18, "glass", 76, 0.19, -0.24, 1.69)
    cue(30, "glass", 81, 0.154, 0.40, 1.30)
    cue(33, "glass", 90, 0.075, -0.28, 0.96)
    cue(6, "velvet", 69, 0.098, -0.51, 2.17)
    cue(24, "velvet", 76, 0.055, 0.60, 1.46)
    for i, offset in enumerate(range(-35, 38, 6)):
        odd = i % 2
        cue(offset, "tick", 68 if odd else 73, 0.29 if odd else 0.39, 0.32 if odd else -0.3, 0.09)
    score.notes.sort(key=lambda note: note.frame)
    return score.model_dump(mode="json")


def _voice(note: Note, length: int, seed: int) -> _Audio:
    """Synthesize a struck resonator, a bowed low register or a small escapement."""
    rng = np.random.default_rng([seed, note.frame, note.midi])
    t = np.arange(length) / _RATE
    hz = 440 * 2 ** ((note.midi - 69) / 12)
    phase = (math.tau * hz) * t
    # Frequency ratio, relative strength, decay rate per second. The higher
    # modes of a glass tine depart slightly from the harmonic series.
    modes: tuple[tuple[float, float, float], ...]
    if note.voice == "velvet":
        modes = ((1, 1, 0.62), (2, 0.36, 1.2), (3, 0.17, 1.9), (4, 0.05, 2.7))
        attack, gain, split = 11.0, 0.21, 0.0051
    elif note.voice == "glass":
        modes = (
            (1, 1, 2.8),
            (2.007, 0.32, 4.1),
            (2.749, 0.52, 17),
            (5.43, 0.55, 19),
            (6.78, 0.21, 25),
        )
        attack, gain, split = 1400.0, 0.235, 0.0048
    else:
        modes = ((1, 0.52, 123), (2.74, 0.38, 168), (4.39, 0.20, 291))
        attack, gain, split = 4600.0, 0.11, 0.0

    dry = np.zeros(length)
    shimmer = np.zeros(length)
    for ratio, amplitude, decay in modes:
        angle = phase * ratio
        envelope = amplitude * np.exp(-decay * t) / math.sqrt(1 + (hz * ratio / 3100) ** 4)
        dry += envelope * np.sin(angle)
        if split:
            # A sympathetic mode beats against each tine at a slightly different speed.
            detune = split * rng.uniform(0.67, 1.25)
            shimmer += envelope * np.sin(angle * (1 + detune) + rng.uniform(-0.4, 0.4))
    if note.voice != "velvet":
        # Limit the mallet noise to the first 20 ms and soften its top octave.
        size = min(length, _RATE // 50)
        noise = np.convolve(rng.standard_normal(size + 4), [1, 4, 6, 4, 1], mode="valid") / 16
        dry[:size] += (0.6 if note.voice == "tick" else 0.44) * noise * np.exp(-430 * t[:size])

    direct = dry * (-np.expm1(-attack * t)) * (gain * note.level)
    reflected = shimmer * (-np.expm1(-12 * t)) * (gain * note.level * 0.37)
    out = np.empty((length, 2))
    for channel, side in enumerate((-1, 1)):
        # Equal-power direct pan. Slightly different arrival times and a
        # softer cross reflection keep the image open when notes coincide.
        out[:, channel] = direct * math.sqrt(1 + side * note.pan)
        delay = 563 if channel else 937
        out[delay:, channel] += reflected[:-delay] * math.sqrt(1 - 0.6 * side * note.pan)
        echo = 1879 if channel else 2521
        out[echo:, channel] += 0.09 * direct[:-echo]
        if note.voice == "glass":
            # Scatter soft early reflections into the tail. Each tine uses
            # its own delay pattern so no shared echo sets the rhythm.
            for k in range(32):
                lag = round(_RATE * (0.05 + 0.021 * (k + rng.random())))
                out[lag:, channel] += (0.15 * math.exp(-k / 21)) * direct[:-lag]
    # Even a voice starting on the last frame releases smoothly at the cut.
    fade = min(length, round(_RATE * (0.58 if note.voice == "velvet" else 0.40)))
    out[-fade:] *= np.cos(np.linspace(0, math.pi / 2, fade))[:, None] ** 2
    out[-1] = 0
    return out


def render(score: Score, frames: int, fps: int, seed: int) -> _Audio:
    """Render exactly the world interval as 48 kHz float64 stereo, without I/O."""
    score.check_duration(frames)
    step = _stride(fps)
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Expected a world seed in [0, 2147483647]")
    out = np.zeros((frames * step, 2))
    if score.gain:
        for note in score.notes:
            if note.level:
                start = note.frame * step
                length = min(len(out) - start, round(note.seconds * _RATE))
                out[start : start + length] += _voice(note, length, seed)
        # Fixed soft ceiling. Neither rests nor distant accents alter local gain.
        out *= 1.5 * score.gain / 0.88
        np.tanh(out, out=out)
        out *= 0.88
    return out
