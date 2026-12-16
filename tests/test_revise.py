"""Closed-loop World v2 diagnosis. Most tests substitute only the expensive renderer."""

import argparse
import json
import os
from pathlib import Path

import pytest
from PIL import Image, ImageStat

from astrally.movie.project import read_json, sha256
from astrally.procedural import revise
from astrally.procedural.observe import pose


def _args(tmp_path, *extra, obstacle=False):
    recipe = tmp_path / "test.json"
    source = dict(
        version="astrally.world/2",
        seed=1,
        duration=1,
        generators={
            "subject": dict(type="physics.body", hidden=False, size_m=[3, 1, 2]),
        },
        environment=dict(power=0, sky=[0, 0, 0], fog=0),
        cameras=dict(main=dict(position=[0, -6, 0], target=[0, 0, 0], lens_mm=35)),
    )
    if obstacle:
        source["generators"]["box"] = dict(
            type="physics.body",
            hidden=False,
            size_m=[1, 1, 1],
            origin=[0, -3, 0],
        )
    recipe.write_text(json.dumps(source))
    parser = argparse.ArgumentParser()
    revise.register(parser.add_subparsers(dest="op"), None)
    return parser.parse_args(
        [
            "revise",
            str(recipe),
            "-o",
            str(tmp_path / "run"),
            "--backend",
            "cycles-cpu",
            "--width",
            "96",
            "--height",
            "64",
            "--samples",
            "2",
            "--times",
            "0",
            "1",
            *extra,
        ]
    )


@pytest.mark.blender
@pytest.mark.skipif(not os.getenv("ASTRALLY_TEST_REVISE_CPU"), reason="opt-in Cycles smoke")
def test_cycles_relights_dark_scene(tmp_path):
    args = _args(tmp_path)
    report = revise.command(args)
    assert report["status"] == "checks_passed"
    assert report["attempts"] == 2
    journal = read_json(args.out / "journal.json")
    assert "fit-main-0/dark" in journal["attempts"][0]["failures"]
    assert read_json(Path(report["assessment"]))["compilation"]["reused"] == ["subject"]
    assert revise.command(args) == report


def _render(monkeypatch, lighting):
    calls = []

    def render(root, out, jobs, override, width, height, **kwargs):
        world = revise.load(root)
        calls.append(world["revision"])
        out.mkdir()
        (out / "world.blend").write_bytes(b"test")
        if override:
            world["cameras"]["__view"] = override
        frames = []
        for job in jobs:
            left, right = lighting(len(calls), job["name"])
            image = Image.new("L", (width, height), left)
            image.paste(right, (width // 2, 0, width, height))
            path = out / (job["name"] + ".png")
            image.save(path)
            view = pose(world, job["camera"], job["time"])
            frames.append(dict(**job, **view, sha256=sha256(path)))
        return dict(frames=frames, revision=world["revision"])

    monkeypatch.setattr(revise, "render", render)
    return calls


def test_holdout_can_veto_and_third_miss_stops(tmp_path, monkeypatch):
    args = _args(tmp_path)

    def lighting(i, name):
        if name.startswith("holdout"):
            return (40, 200) if i == 1 else (255, 255)
        return (0, 0) if i == 1 else (40, 200)

    calls = _render(monkeypatch, lighting)
    result = revise.command(args)
    assert result["status"] == "reconstruction_required"
    assert result["misses"]["lighting"] == 3
    assert (args.out / "reconstruction.json").exists()
    assert result["revision"] == calls[0] == revise.load(args.out / "build")["revision"]
    assert revise.command(args) == result
    assert len(set(calls)) == len(calls) == 4
    assert read_json(args.out / "journal.json")["attempts"][-1]["decision"] == "regression"


def test_holdout_is_not_feedback(tmp_path, monkeypatch):
    args = _args(tmp_path)
    calls = _render(monkeypatch, lambda i, name: (255, 255) if "holdout" in name else (50, 160))
    result = revise.command(args)
    assert result["status"] == "needs_review"
    assert len(calls) == 1
    assert "holdout-main-0/clipped" in result["failures"]


def test_interruption_does_not_count_or_repeat_baseline(tmp_path, monkeypatch):
    args = _args(tmp_path)

    def lighting(i, name):
        if i == 2:
            raise InterruptedError
        return (0, 0) if i == 1 else (42, 180)

    calls = _render(monkeypatch, lighting)
    pin = sha256(args.world)
    with pytest.raises(InterruptedError):
        revise.command(args)
    report = revise.command(args)
    assert len(calls) == 3 and calls[1] == calls[2]
    assert report["attempts"] == 2 and not any(report["misses"].values())
    assert report["status"] == "checks_passed"
    assert not report["release"] and report["visual_review"] == "pending"
    assert sha256(args.world) == pin
    assert len(report["frames"]) == 4
    args.width *= 2
    with pytest.raises(ValueError, match="changed revision journal"):
        revise.command(args)
    args.width //= 2
    png = Path(report["assessment"]).parent / "take/fit-main-0.png"
    png.write_bytes(b"bad")
    with pytest.raises(ValueError, match="changed revision evidence"):
        revise.command(args)


@pytest.mark.parametrize("allowed", [True, False])
def test_occlusion_requires_explicit_leaf(tmp_path, monkeypatch, allowed):
    flags = ["--move-occluder", "box"] if allowed else []
    args = _args(tmp_path, *flags, obstacle=True)
    _render(monkeypatch, lambda i, name: (50, 160))
    report = revise.command(args)
    if allowed:
        assert report["status"] == "checks_passed"
        assert read_json(Path(report["assessment"]))["compilation"]["rebuilt"] == ["box"]
        source = read_json(args.world)
        candidate = read_json(Path(report["recipe"]))
        assert candidate["generators"]["box"]["origin"][0] > 0
        candidate["generators"]["box"]["origin"] = [0, -3, 0]
        assert candidate == source
    else:
        assert report["status"] == "needs_review" and report["attempts"] == 1
        assert report["frames"][0]["blocker"]["instance"] == "box/body/0"
        assert report["frames"][0]["blocker"]["depth_m"] == pytest.approx(2.5)


def test_partial_progress_still_counts_and_pins_best(tmp_path, monkeypatch):
    args = _args(tmp_path)
    _render(monkeypatch, lambda i, name: (4 + i, 4 + i))
    report = revise.command(args)
    assert report["status"] == "reconstruction_required"
    assert report["attempts"] == 4
    assert report["frames"][0]["stats"]["mean"] == 8


def test_two_authored_views_and_midpoints(tmp_path, monkeypatch):
    args = _args(tmp_path)
    source = read_json(args.world)
    source["cameras"]["side"] = dict(position=[6, 0, 0], target=[0, 0, 0])
    args.world.write_text(json.dumps(source))
    _render(monkeypatch, lambda i, name: (55, 165))
    result = revise.command(args)
    assert {(r["camera"], r["time"]) for r in result["frames"]} == {
        (c, t) for c in ("main", "side") for t in (0, 0.5, 1)
    }


def test_geometry_moves_on_clock_and_respects_hidden_state(tmp_path, monkeypatch):
    args = _args(tmp_path, obstacle=True)
    source = read_json(args.world)
    source["generators"]["box"].update(velocity_m_s=[2, 0, 0], origin=[-1, -3, 0])
    source["generators"]["proxy"] = dict(
        type="physics.body",
        hidden=True,
        size_m=[1, 1, 1],
        origin=[0, -5, 0],
    )
    args.world.write_text(json.dumps(source))
    _render(monkeypatch, lambda i, name: (50, 160))
    result = revise.command(args)
    main = [f for f in result["frames"] if f["camera"] == "main" and f["blocker"]]
    assert len(main) == 1 and main[0]["time"] == 0.5
    assert main[0]["blocker"]["instance"] == "box/body/0"
    assert result["status"] == "needs_review"


@pytest.mark.parametrize(
    ("levels", "key"), [((70, 75), "fog"), ((255, 255), "exposure"), ((0, 160), "sky")]
)
def test_feedback_targets_one_environment_field(tmp_path, monkeypatch, levels, key):
    args = _args(tmp_path)
    source = read_json(args.world)
    source["environment"]["fog"] = 0.2
    args.world.write_text(json.dumps(source))
    _render(monkeypatch, lambda i, name: levels if i == 1 else (55, 180))
    result = revise.command(args)
    assert result["status"] == "checks_passed"
    candidate = read_json(Path(result["recipe"]))
    assert candidate["environment"].pop(key) != source["environment"].pop(key, None)
    assert candidate == source
    assert read_json(Path(result["assessment"]))["compilation"]["rebuilt"] == []


@pytest.mark.blender
@pytest.mark.skipif(not os.getenv("ASTRALLY_TEST_REVISE_CPU"), reason="opt-in Cycles smoke")
def test_cycles_relocates_only_named_blocker(tmp_path):
    args = _args(tmp_path, "--move-occluder", "box", obstacle=True)
    source = read_json(args.world)
    source["environment"]["sky"] = [0.3, 0.3, 0.3]
    source["generators"]["box"]["color"] = [0.01, 0.7, 0.97]
    args.world.write_text(json.dumps(source))
    report = revise.command(args)
    assert report["status"] == "checks_passed"
    journal = read_json(args.out / "journal.json")
    assert "fit-main-0/blocked" in journal["attempts"][0]["failures"]
    assert read_json(Path(report["assessment"]))["compilation"]["rebuilt"] == ["box"]
    assert report["attempts"] == 2

    # Verify actual subject reveal independently of the triangle intersection.
    for attempt in journal["attempts"]:
        with Image.open(args.out / attempt["folder"] / "take/fit-main-0.png") as image:
            red, _, blue = ImageStat.Stat(image.crop((44, 28, 52, 36)).convert("RGB")).mean
        if attempt["edit"] is None:
            assert blue > red
        else:
            assert red > blue
