"""Long searches should learn from failed attempts and keep earlier good frames."""

import json
from fractions import Fraction
from pathlib import Path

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


def test_plateau_interleaves_edits_and_resumes_from_protected_revision(tmp_path):
    data = read_json(EXAMPLE)
    original = tmp_path / "original.mov"
    original.write_bytes(b"pinned test source")
    data["original_video"] = dict(file=original.name, sha256=sha256(original))
    spec = tmp_path / "world.json"
    spec.write_text(json.dumps(data))
    folder = tmp_path / "cache"
    folder.mkdir()
    attempts = []

    def render(candidate):
        i = len(attempts)
        attempts.append(candidate)
        if i in (11, 13):
            return {"passed": True}
        evidence = tmp_path / str(i)
        evidence.mkdir()
        scores = [0.95, 0.7] if i == 0 else [0.94, 0.92]
        report = measurement("wide", 0, scores)
        report["original_sha256"] = sha256(original)
        for name, color in [("original", "white"), ("screenshot", "gray")]:
            Image.new("RGB", (64, 64), color).save(evidence / f"{name}.png")
        path = evidence / "report.json"
        path.write_text(json.dumps(report))
        raise MismatchError(report, path)

    result = repair.run(spec, folder, render)
    assert result["repair"]["attempts"] == 11
    assert len({sha256(path) for path in attempts}) == len(attempts)
    for i in range(1, 11):
        entry = read_json(tmp_path / str(i) / "repair.json")
        assert entry["decision"] == "frame_regression"
        assert entry["lost_frames"] == [0]
        assert entry["next"]["parent"] == spec.name
        assert ("combined" in entry["next"]["edit"]) == (i in (8, 10))

    # Simulate a journal created before frame protection was added.
    path = folder / "state.json"
    state = read_json(path)
    state["best"].pop("passing_frames")
    state["best"]["rank"] = [0, 0.7, 0.825]
    state.pop("rejected")
    path.write_text(json.dumps(state))
    repair.run(spec, folder, render)
    assert read_json(path)["last"]["lost_frames"] == [0]
