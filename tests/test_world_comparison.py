import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image

from astrally.harness import comparison, runner
from astrally.movie.project import read_json, sha256

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")), reason="requires FFmpeg"
)


def frames(path, colors):
    path.mkdir(exist_ok=True)
    for n, color in enumerate(colors):
        Image.new("RGB", (96, 64), color).save(path / f"{n:06d}.png")


def clip(path, colors):
    frames(path, colors)
    runner._silent(path, dict(width=96, height=64, fps=12), dict(start=0, end=len(colors)))
    return path / "shot.mp4"


def test_compare_step(tmp_path, monkeypatch):
    original = clip(tmp_path / "source", ["red", "blue", "green", "yellow"])
    preview = clip(tmp_path / "step", ["red", "blue", "red", "yellow"])
    with pytest.raises(ValueError, match="frame 2"):
        comparison.compare(original, preview, tmp_path, "layout")
    report = next(tmp_path.glob("comparison-*/report.json"))
    assert not read_json(report)["passed"]
    assert {p.name for p in report.parent.glob("*.png")} == {
        "original.png",
        "difference.png",
        "screenshot.png",
    }
    shot = preview.parent / "000001.png"
    assert comparison.compare(original, shot, tmp_path, "lighting", Fraction(1, 12))["passed"]
    with pytest.raises(ValueError, match="outside"):
        comparison.compare(original, shot, tmp_path, "late", Fraction(4, 12))
    monkeypatch.setattr(comparison, "similarity", lambda a, b: 0.95)
    assert comparison.compare(original, shot, tmp_path, "boundary")["passed"]
    monkeypatch.setattr(comparison, "similarity", lambda a, b: 0.949999999)
    with pytest.raises(ValueError, match="below"):
        comparison.compare(original, shot, tmp_path, "boundary")


def test_worst_frame_after_first_batch_matches_png_capture(tmp_path: Path) -> None:
    colors = ["red", "green", "blue"] * 48
    original = clip(tmp_path / "source", colors)
    colors[121] = "white"
    preview = clip(tmp_path / "step", colors)
    with pytest.raises(comparison.MismatchError) as failure:
        comparison.compare(original, preview, tmp_path, "long")
    report = read_json(failure.value.path)
    assert report["worst_frame"] == 121
    assert report["original_frames"] == list(range(144))
    assert len(report["scores"]) == 144
    for path, name in [(original, "original.png"), (preview, "screenshot.png")]:
        comparison.extract(comparison.local_input(path), 0, path.parent, {121: "stills/121.png"})
        with (
            Image.open(path.parent / "stills/121.png") as png,
            Image.open(failure.value.path.parent / name) as saved,
        ):
            assert saved.tobytes() == png.convert("RGB").tobytes()


def test_repair_then_resume(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "examples" / "world"
    shutil.copytree(source, tmp_path, dirs_exist_ok=True)
    spec = tmp_path / "terrace.json"
    original = clip(tmp_path / "original", ["red", "blue", "green", "yellow"])
    data = read_json(spec)
    data.update(
        width=96, height=64, original_video=dict(file="original/shot.mp4", sha256=sha256(original))
    )
    data.pop("wind")
    data["shots"]["wide"]["end"] = 2
    data["shots"]["close"].update(start=2, end=4)
    spec.write_text(json.dumps(data))
    calls = []

    def worker(renderer, temp, w, master, build, jobs, assets, log):
        if build:
            master.write_bytes(b"scene")
            runner.write(master.parent / "world-audit.json", dict(reopened=True, one_scene=True))
        for job, folder in jobs:
            calls.append(job["id"])
            colors = (
                ["red", "yellow"]
                if len(calls) == 1
                else ["red", "blue", "green", "yellow"][job["start"] : job["end"]]
            )
            frames(Path(folder), colors)
            runner.write(
                Path(folder) / "device.json",
                dict(
                    engine="CYCLES_METAL",
                    device=["mock"],
                    shot=job["id"],
                    samples=[dict(frame=i) for i in range(job["start"], job["end"])],
                ),
            )

    monkeypatch.setattr(runner, "_worker", worker)
    plan = runner.plan
    tools = dict(numpy="test", ffmpeg="test", ffprobe="test")
    monkeypatch.setattr(
        runner, "plan", lambda *args, **kw: plan(*args, resolve_runtime=lambda: ("stub", tools))
    )
    args = (spec, tmp_path / "cache", True, None)
    for _ in range(2):
        with pytest.raises(ValueError, match="wide frame 1"):
            runner._execute_once(*args)
        assert calls == ["wide"]
        assert not list(args[1].glob("cut-*"))
    before = spec.read_bytes()
    result = runner.execute(*args)
    assert spec.read_bytes() == before
    assert result["repair"]["attempts"] == 1
    assert read_json(Path(result["repair"]["revision"]))["original_video"] == data["original_video"]
    assert calls == ["wide", "wide", "close"]
    assert [r["step"] for r in result["comparisons"]] == ["wide", "close", "master"]
    assert runner.execute(*args, verify=True)["reused_shots"] == ["wide", "close"]
    original.write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        runner.execute(*args, verify=True)


def test_local_translation_targets_projected_model(tmp_path):
    from astrally.harness import repair
    from astrally.harness.contracts import World

    source = Path(__file__).resolve().parents[1] / "examples/world/terrace.json"
    data = read_json(source)
    shot = data["shots"]["wide"]
    shot["models"] = ["orb"]
    data["models"]["orb"]["position"] = [0, 0, 0]
    data["cameras"][shot["camera"]] = dict(position=[0, -4, 0], target=[0, 0, 0], lens_mm=36)
    for name, x in [("original", 46), ("screenshot", 40)]:
        im = Image.new("RGB", (96, 64))
        im.paste("white", (x, 24, x + 16, 40))
        im.save(tmp_path / f"{name}.png")
    residual = repair.diagnose(tmp_path)
    assert residual["shift_px"] == [6, 0]
    world = World.model_validate(data)
    path, value = next(repair.edits(world, 0, residual, 1))
    assert path == ("models", "orb", "position")
    assert value == pytest.approx([0.25, 0, 0])


def test_interruption_and_regression_use_best_revision(tmp_path):
    from astrally.harness import repair

    data = read_json(Path(__file__).resolve().parents[1] / "examples/world/terrace.json")
    original = clip(tmp_path / "original", ["#888888", "#888888"])
    data["original_video"] = dict(file="original/shot.mp4", sha256=sha256(original))
    spec = tmp_path / "world.json"
    runner.write(spec, data)
    observed = []

    def render(path):
        observed.append(path)
        if len(observed) == 2:
            raise InterruptedError
        value = {1: "#333333", 3: "#111111", 4: "#888888"}[len(observed)]
        im = tmp_path / "candidate.png"
        Image.new("RGB", (96, 64), value).save(im)
        return comparison.compare(original, im, tmp_path, "wide")

    journal = tmp_path / "attempts"
    journal.mkdir()
    with pytest.raises(InterruptedError):
        repair.run(spec, journal, render)
    result = repair.run(spec, journal, render)
    assert observed[1] == observed[2]
    assert result["passed"] and result["repair"]["attempts"] == 2
    state = read_json(journal / "state.json")
    assert state["trial"]["parent"] == spec.name
    assert state["best"]["file"] == spec.name
    assert len(list(tmp_path.glob("comparison-*/repair.json"))) == 2


def test_studio_rechecks_repaired_proof(tmp_path, monkeypatch):
    from astrally.harness import studio

    source = Path(__file__).resolve().parents[1] / "examples/world"
    shutil.copytree(source, tmp_path, dirs_exist_ok=True)
    spec = tmp_path / "terrace.json"
    data = read_json(spec)
    original = clip(tmp_path / "source", ["#888888"] * 24)
    data.update(
        original_video=dict(file="source/shot.mp4", sha256=sha256(original)), width=96, height=64
    )
    spec.write_text(json.dumps(data))
    cfg = tmp_path / "looks.json"
    runner.write(
        cfg,
        dict(
            version="astrally.directions/1",
            title="Test",
            subtitle="Proof",
            cover="wide",
            samples=2,
            looks=dict(
                day=dict(name="Day", intention="Light"),
                dusk=dict(name="Dusk", intention="Warm", exposure=-0.1),
            ),
        ),
    )
    tools = dict(numpy="test", ffmpeg="test", ffprobe="test")
    monkeypatch.setattr(runner, "runtime", lambda: ("stub", tools))
    calls = []

    def worker(renderer, temp, w, master, build, jobs, assets, log):
        calls.append(w["finish"]["exposure"])
        assert len(calls) <= 4
        runner.write(temp / "world-audit.json", dict(reopened=True))
        for job, folder in jobs:
            path = Path(folder)
            runner.write(
                path / "device.json",
                dict(
                    engine="CYCLES_METAL",
                    device=["mock"],
                    shot=job["id"],
                    samples=[dict(frame=i) for i in job["frames"]],
                ),
            )
            for n in job["frames"]:
                color = "#888888" if calls[-1] > 0.5 else "#333333"
                Image.new("RGB", (w["width"], w["height"]), color).save(
                    path / f"{n - job['start']:06d}.png"
                )

    monkeypatch.setattr(runner, "_worker", worker)
    out = tmp_path / "table"
    studio.proof(spec, cfg, out)
    assert len(calls) == 4
    for name in ("day", "dusk"):
        _, _, selected = studio._read_table(out, name, None)
        assert selected.finish.exposure > 0.5
        assert selected.samples == data["samples"]
