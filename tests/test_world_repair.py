"""Long searches should learn from failed attempts and keep earlier good frames."""

import json
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image

from astrally.harness import repair
from astrally.harness.comparison import MismatchError
from astrally.harness.contracts import World
from astrally.movie.project import read_json, sha256

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/world/terrace.json"


def measurement(step, start, scores):
    worst = scores.index(min(scores))
    return dict(
        step=step,
        scores=scores,
        minimum=min(scores),
        worst_frame=worst,
        time_s=str(Fraction(start + worst, 12)),
    )


def test_progress_tracks_completed_checks_across_stills_shots_and_master():
    world = World.model_validate(read_json(EXAMPLE))

    def quality(step, start, scores):
        return repair._quality(world, measurement(step, start, scores))

    first = quality("day/wide/0", 0, [0.92])
    later = quality("day/wide/6", 6, [0.7])
    assert repair._decision(first, later) == ("improved", [])
    assert repair._decision(later, first) == ("earlier_step", [])
    close = quality("close", 12, [0.95, 0.8] + [1.0] * 10)
    master = quality("master", 0, [0.7] + [1.0] * 23)
    assert repair._decision(close, master) == ("improved", [])
    # Moving the largest error into a later shot cannot excuse a newly broken frame.
    moved = quality("master", 0, [1.0] * 22 + [0.85, 1.0])
    assert repair._decision(master, moved) == ("frame_regression", [22])
    assert repair._decision(close, quality("close", 12, [0.94, 0.92] + [1.0] * 10)) == (
        "frame_regression",
        [12],
    )


@pytest.fixture
def comparison_run(tmp_path):
    data = read_json(EXAMPLE)
    original = tmp_path / "original.mov"
    original.write_bytes(b"pinned test source")
    data["original_video"] = dict(file=original.name, sha256=sha256(original))
    spec = tmp_path / "world.json"
    spec.write_text(json.dumps(data))
    folder = tmp_path / "cache"
    folder.mkdir()

    def fail(i, step, start, scores):
        evidence = tmp_path / str(i)
        evidence.mkdir()
        report = measurement(step, start, scores)
        report["original_sha256"] = sha256(original)
        for name, color in [("original", "white"), ("screenshot", "gray")]:
            Image.new("RGB", (64, 64), color).save(evidence / f"{name}.png")
        path = evidence / "report.json"
        path.write_text(json.dumps(report))
        raise MismatchError(report, path)

    return spec, folder, fail


@pytest.mark.parametrize("improving", [False, True])
def test_third_miss_blocks_even_after_resume(tmp_path, comparison_run, improving):
    spec, folder, fail = comparison_run
    attempts = []

    def render(candidate):
        i = len(attempts)
        attempts.append(candidate)
        assert i <= 3
        scores = [0.95, 0.70 + 0.05 * i] if improving or i == 0 else [0.94, 0.92]
        fail(i, "wide", 0, scores)

    for _ in range(2):
        with pytest.raises(ValueError, match="reconstruction_required"):
            repair.run(spec, folder, render)
    assert len(attempts) == len({sha256(p) for p in attempts}) == 4
    state = read_json(folder / "state.json")
    assert state["attempts"] == state["misses"] == 3
    assert state["blocked"] is True
    assert state["best"]["file"] == (attempts[-1] if improving else spec).name
    for i in range(4):
        entry = read_json(tmp_path / str(i) / "repair.json")
        assert entry["misses"] == i
        assert (entry["next"] is None) == (i == 3)
        if i and not improving:
            assert entry["decision"] == "frame_regression"
            assert entry["lost_frames"] == [0]
    facts = read_json(folder / "reconstruction.json")["facts"]
    assert facts["required_ssim_per_frame"] == 0.95
    assert facts["protected_edit_frames"] == [0]
    assert facts["lost_edit_frames"] == ([] if improving else [0])
    assert not {"edit", "parent", "file", "seen"} & facts.keys()


def test_resume_after_two_misses_counts_only_the_completed_trial(comparison_run):
    spec, folder, fail = comparison_run
    calls = []

    def render(candidate):
        calls.append(candidate)
        if len(calls) == 4:
            raise InterruptedError
        assert len(calls) <= 5
        fail(len(calls), "wide", 0, [0.71])

    with pytest.raises(InterruptedError):
        repair.run(spec, folder, render)
    assert read_json(folder / "state.json")["misses"] == 2
    with pytest.raises(ValueError, match="reconstruction_required"):
        repair.run(spec, folder, render)
    assert calls[3] == calls[4]
    assert read_json(folder / "state.json")["misses"] == 3


def test_new_step_resets_misses_and_old_journal_preserves_frames(tmp_path, comparison_run):
    spec, folder, fail = comparison_run
    attempts = []

    def render(candidate):
        i = len(attempts)
        attempts.append(candidate)
        if i == 0:
            fail(i, "wide", 0, [0.95, 0.7])
        if i == 1:
            raise InterruptedError
        if i <= 3:
            fail(i, "wide", 0, [0.94, 0.92])
        if i <= 6:
            fail(i, "close", 12, [0.8])
        return {"passed": True}

    with pytest.raises(InterruptedError):
        repair.run(spec, folder, render)
    # Simulate a journal created before frame protection was added.
    path = folder / "state.json"
    state = read_json(path)
    state["best"].pop("passing_frames")
    state["best"]["rank"] = [0, 0.7, 0.825]
    state.pop("rejected")
    state.pop("misses")
    path.write_text(json.dumps(state))
    assert repair.run(spec, folder, render)["passed"]
    assert attempts[1] == attempts[2]
    assert read_json(tmp_path / "2/repair.json")["lost_frames"] == [0]
    assert [read_json(tmp_path / str(i) / "repair.json")["misses"] for i in range(2, 7)] == [
        1,
        2,
        0,
        1,
        2,
    ]
    assert read_json(path)["misses"] == 0
