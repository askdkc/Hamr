"""Music-box authoring, cue timing and sound checks without an audio device."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from astrally.harness.score import Note, Score, render, theme


def _note(**fields: Any) -> Note:
    note = dict(frame=0, midi=69, voice="glass", seconds=0.1, level=0.6)
    return Note.model_validate({**note, **fields})


def test_orrery_theme_and_reveal() -> None:
    data = theme(96, 24, 36)
    score = Score.model_validate_json(json.dumps(data, allow_nan=False))
    assert score.model_dump(mode="json") == data == theme(96, 24, 36)
    assert [n.frame for n in score.notes] == sorted(n.frame for n in score.notes)
    attack = {(n.voice, n.midi) for n in score.notes if n.frame == 36}
    assert {("velvet", 38), ("velvet", 45), ("glass", 74)} <= attack
    assert {66, 73, 76} <= {n.midi for n in score.notes if n.frame > 36}
    assert any(n.voice == "tick" and n.frame < 36 for n in score.notes)

    music = render(score, 96, 24, 1629)
    assert music.dtype == np.float64 and music.shape == (192000, 2)
    assert np.isfinite(music).all()
    np.testing.assert_array_equal(music, render(score, 96, 24, 1629))
    assert not np.array_equal(music, render(score, 96, 24, 1630))
    assert 0.15 < np.max(np.abs(music)) < 0.75
    assert 0.3 < np.corrcoef(music.T)[0, 1] < 0.98
    frames = music.reshape(96, -1, 2)
    assert frames[36:40].std() > 1.5 * frames[32:36].std()
    assert frames[-1].std() < 0.002 and not music[[0, -1]].any()


@pytest.mark.parametrize("fps", [12, 24, 25, 30, 48, 50, 60])
def test_frame_offsets_and_silent_rests(fps: int) -> None:
    step = 48000 // fps
    score = Score(notes=[_note(frame=5, seconds=0.01), _note(frame=1, seconds=0.01)])
    audio = render(score, 8, fps, 0)
    assert audio.shape == (8 * step, 2)
    expected = np.zeros(len(audio), dtype=bool)
    for frame in (1, 5):
        onset = frame * step
        expected[onset : onset + 480] = True
        assert not audio[onset].any()
        assert np.any(audio[onset + 1])
    assert not audio[~expected].any()


@pytest.mark.parametrize("voice", ["tick", "velvet", "glass"])
def test_last_frame_tail_ends_smoothly(voice: str) -> None:
    score = Score(notes=[_note(frame=2, voice=voice, seconds=6)])
    audio = render(score, 3, 60, 2**31 - 1)
    assert not audio[:1600].any()
    assert np.max(np.abs(audio[1600:])) > 0.0001
    assert not audio[-1].any()
    assert np.max(np.abs(audio[-4:])) < 1 / 32768
    with pytest.raises(ValueError, match="outside"):
        score.check_duration(2)
    with pytest.raises(ValueError, match="outside"):
        render(score, 2, 60, 0)


def test_editable_pitch_and_pan() -> None:
    for midi, pitch, channel in [(69, 440, 0), (81, 880, 1)]:
        note = _note(midi=midi, pan=2 * channel - 1, seconds=1)
        sound = render(Score(notes=[note]), 24, 24, 123)
        assert not sound[:480, 1 - channel].any()
        assert sound[:480, channel].any()
        # A one-second FFT places each spectral bin at an integer Hz.
        peak = np.argmax(np.abs(np.fft.rfft(sound[:, channel])))
        assert abs(int(peak) - pitch) <= 4


def test_muting_and_dense_chords_have_bounded_level() -> None:
    for score in (Score(notes=[]), Score(notes=[_note(level=0)]), Score(notes=[_note()], gain=0)):
        assert not render(score, 3, 30, 0).any()
    strike = _note(level=1, pan=1, seconds=0.01, midi=96)
    dense = render(Score(notes=[strike] * 96), 2, 24, 88)
    assert np.isfinite(dense).all() and 0.8 < np.abs(dense).max() <= 0.88
    with pytest.raises(ValidationError):
        Score(notes=[strike] * 97)


def test_theme_retimes_and_omits_unavailable_pickup_or_tail() -> None:
    a = Score.model_validate(theme(96, 24, 36))
    b = Score.model_validate(theme(192, 48, 72))
    assert [n.frame for n in b.notes] == [2 * n.frame for n in a.notes]
    for reveal in (0, 1):
        short = Score.model_validate(theme(2, 24, reveal))
        short.check_duration(2)
        assert any(n.midi == 74 and n.frame == reveal for n in short.notes)


@pytest.mark.parametrize(
    "data",
    [
        {"frame": -1},
        {"frame": 600},
        {"frame": False},
        {"frame": 2.5},
        {"voice": "unknown"},
        {"midi": 23},
        {"midi": 97},
        {"midi": "60"},
        {"level": -0.1},
        {"level": 1.01},
        {"level": float("nan")},
        {"seconds": 0},
        {"seconds": 6.1},
        {"pan": -1.01},
        {"pan": float("inf")},
        {"path": "sample.wav"},
    ],
)
def test_malformed_note(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _note(**data)


def test_bad_settings_fail_before_synthesis() -> None:
    for fields in ({"version": "astrally.score/2"}, {"gain": 1.1}, {"gain": -1}, {"start": 1}):
        with pytest.raises(ValidationError):
            Score.model_validate({"notes": [], **fields})
    for frames, fps, reveal in (
        (0, 24, 0),
        (601, 24, 0),
        (2, 23, 0),
        (2, 24, 2),
        (2, 24, -1),
        (2, 24, False),
    ):
        with pytest.raises(ValueError):
            theme(frames, fps, reveal)
    for seed in (-1, 2**31, True):
        with pytest.raises(ValueError):
            render(Score(notes=[]), 3, 24, seed)
