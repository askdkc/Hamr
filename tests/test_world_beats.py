"""Editorial direction, independent media keys and region cadence on the film clock."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from astrally.harness import cli, direction, runner, studio
from astrally.harness.contracts import World
from astrally.harness.orrery import create
from astrally.movie.project import fingerprint, read_json

TERRACE = Path(__file__).resolve().parents[1] / "examples/world/terrace.json"


@pytest.fixture
def directed() -> dict[str, Any]:
    data = read_json(TERRACE)
    beat = dict(frame=9, focus="Gold edge", motion="Lift", sound="Gust", bridge="Match gold")
    data["shots"]["wide"]["beat"] = beat
    data["shots"]["close"]["beat"] = dict(frame=12, focus="Orb", motion="Hold", sound="Tail")
    return data


def test_cues_without_renderer_or_assets(
    tmp_path: Path, directed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "edit.json"
    directed["shots"] = dict(reversed(directed["shots"].items()))
    runner.write(path, directed)
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    args = parser.parse_args(["world", "cues", str(path)])
    assert args.func(args) == 0
    wide, close = json.loads(capsys.readouterr().out)["shots"]
    assert wide["sample"] == 36_000
    assert wide["cut"] == dict(to="close", outgoing=11, incoming=12, sample=48_000)
    assert close["sample"] == 48_000 and "cut" not in close
    assert close["score_onsets"] == []


@pytest.mark.parametrize(
    ("shot", "edit", "message"),
    [
        ("wide", {"frame": 12}, "inside"),
        ("close", {"frame": 11}, "inside"),
        ("wide", {"bridge": None}, "bridge"),
        ("close", {"bridge": "Nowhere"}, "bridge"),
        ("wide", {"region": [0.2, 0.1, 0.2, 0.8]}, "region"),
        ("wide", {"region": [0.2, 0.1, 1.1, 0.8]}, "region"),
        ("wide", {"sound": " "}, "sound"),
    ],
)
def test_invalid_direction(
    directed: dict[str, Any], shot: str, edit: dict[str, Any], message: str
) -> None:
    directed["shots"][shot]["beat"].update(edit)
    with pytest.raises(ValueError, match=message):
        World.model_validate(directed)


def test_require_complete_edit_only_if_directed(directed: dict[str, Any]) -> None:
    del directed["shots"]["close"]["beat"]
    with pytest.raises(ValueError, match="close"):
        World.model_validate(directed)
    del directed["shots"]["wide"]["beat"]
    rows = direction.cues(World.model_validate(directed))["shots"]
    assert all(row["beat"] is None for row in rows)
    assert [row["inspect_frame"] for row in rows] == [6, 18]


def test_beats_change_review_and_proof_but_reuse_media(tmp_path: Path) -> None:
    source = create(tmp_path / "study")

    def plan() -> dict[str, Any]:
        tools = dict(numpy="stub", ffmpeg="stub", ffprobe="stub")
        result: dict[str, Any] = runner.plan(source, True, None, lambda: ("stub", tools))[3]
        return result

    before = plan()
    macro, wide = before["cues"]["shots"]
    assert macro["sample"] == 52_000 and wide["sample"] == 72_000
    assert {n["voice"] for n in wide["score_onsets"]} == {"glass", "velvet"}
    data = read_json(source)
    data["shots"]["escapement"]["beat"]["frame"] = 25
    source.write_text(json.dumps(data))
    changed = plan()
    assert direction.review_target(before, "cut") != direction.review_target(changed, "cut")
    summary = studio._summary(World.model_validate(data), studio.solstice())
    assert summary["shots"][0]["frames"] == [0, 18, 25, 35]
    assert summary["shots"][1]["frames"] == [36, 66, 95]
    for shot in data["shots"].values():
        del shot["beat"]
    source.write_text(json.dumps(data))
    plain = plan()
    for key in ("world_key", "shots", "audio_key", "export_key"):
        assert before[key] == changed[key] == plain[key]
    assert direction.review_target(plain, "cut") == fingerprint(
        [plain["art"], plain["brief"], plain["intent"], plain["world_key"], "cut"]
    )


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_local_24_in_60_holds_under_continuous_background(tmp_path: Path) -> None:
    # Top half changes at 24 fps. The bottom changes every frame. Split a hold at a cut.
    movie = tmp_path / "clock.mov"
    pixels = b"".join(
        bytes([40 + (i * 24 // 60) * 10]) * 2048 + bytes([100 + 5 * i]) * 2048 for i in range(10)
    )
    cmd = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "64x64"]
    cmd += ["-r", "60", "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p"]
    subprocess.run([*cmd, str(movie)], input=pixels, check=True, timeout=15)
    region = [0, 0, 1, 0.375]
    rows = [
        dict(shot="a", start=0, end=7, beat=dict(region=region)),
        dict(shot="b", start=7, end=10, beat=dict(region=region)),
        dict(shot="full", start=0, end=10, beat=dict(region=[0, 0, 1, 1])),
    ]
    report = direction.region_holds(movie, dict(shots=rows), 64, 64)
    assert report["a"]["holds"] == [[0, 3], [3, 5], [5, 7]]
    assert report["b"]["holds"] == [[8, 10]]
    assert report["full"]["holds"] == []
    rows[-1]["end"] = 11
    with pytest.raises(ValueError, match="incomplete"):
        direction.region_holds(movie, dict(shots=rows), 64, 64)


def make_preview(path: Path, size: str = "160x90", rate: int = 12, frames: int = 24) -> None:
    if not all(shutil.which(app) for app in ("ffmpeg", "ffprobe")):
        pytest.skip("requires FFmpeg")
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=blue:s={size}:r={rate}",
            "-f",
            "lavfi",
            "-i",
            "sine=sample_rate=48000:duration=2",
            "-frames:v",
            str(frames),
            "-c:v",
            "libx264",
            str(path),
        ],
        check=True,
        timeout=20,
    )


def test_timed_feedback_on_one_cut(
    tmp_path: Path, directed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "world.json"
    clip = tmp_path / "draft.mp4"
    notes = tmp_path / "notes.json"
    runner.write(source, directed)
    make_preview(clip)
    original = source.read_bytes(), clip.read_bytes()
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())

    def run(*args: str, error: str | None = None) -> dict[str, Any]:
        command = parser.parse_args(["world", "cues", str(source), *args])
        status = command.func(command)
        log = capsys.readouterr()
        if error:
            assert status == 2 and error in log.err
            return {}
        assert status == 0, log.err
        return json.loads(log.out)

    run("--new-notes", str(notes), error="require --preview")
    assert not notes.exists()
    new = ["--preview", str(clip), "--new-notes", str(notes)]
    check = ["--preview", str(clip), "--notes", str(notes)]
    draft = run(*new)
    assert draft["preview"]["has_audio"]
    document = read_json(notes)
    assert document["notes"] == {}
    document["notes"] = {
        "edge": dict(
            start=11, end=14, region=[0.1, 0.3, 0.7, 0.8], change="輪郭を戻す", preserve="鐘の位置"
        ),
        "tail": dict(start=12, end=24, change="Lower wind", preserve="Cut"),
    }
    notes.write_text(json.dumps(document))
    run(*new, error="File exists")
    wide, close = run(*check)["shots"]
    assert list(wide["notes"]) == ["edge"]
    assert close["notes"]["tail"]["local_frames"] == [0, 12]
    for row, edit, local, samples in (
        (wide, [11, 12], [11, 12], [44000, 48000]),
        (close, [12, 14], [0, 2], [48000, 56000]),
    ):
        assert row["notes"]["edge"] == dict(
            **document["notes"]["edge"], edit_frames=edit, local_frames=local, samples=samples
        )
    assert (source.read_bytes(), clip.read_bytes()) == original
    assert read_json(notes) == document
    source.write_bytes(original[0] + b" ")
    run(*check, error="different world or preview")
    source.write_bytes(original[0])
    clip.write_bytes(original[1] + b" ")
    run(*check, error="different world or preview")
    clip.write_bytes(original[1])
    document["notes"]["tail"]["end"] = 25
    notes.write_text(json.dumps(document))
    run(*check, error="beyond the cut")


@pytest.mark.parametrize(
    "size,rate,frames,message",
    [
        ("160x90", 24, 24, "edit clock"),
        ("160x90", 12, 23, "edit clock"),
        ("160x100", 12, 24, "aspect"),
    ],
)
def test_reject_misaligned_preview(
    tmp_path: Path, directed: dict[str, Any], size: str, rate: int, frames: int, message: str
) -> None:
    source = tmp_path / "world.json"
    clip = tmp_path / "draft.mp4"
    notes = tmp_path / "notes.json"
    runner.write(source, directed)
    make_preview(clip, size, rate, frames)
    with pytest.raises(ValueError, match=message):
        direction.preview_cues(source, clip, new_notes=notes)
    assert not notes.exists()


@pytest.mark.parametrize(
    "bad",
    [
        {"region": [0, 0, 1, 1.5]},
        {"region": [0.5, 0, 0.4, 1]},
        {"end": 1},
        {"preserve": " "},
        {"approve": True},
    ],
)
def test_reject_invalid_feedback(bad: dict[str, Any]) -> None:
    note = dict(start=1, end=3, change="Repair", preserve="Tempo")
    with pytest.raises(ValueError):
        direction.CutNote.model_validate({**note, **bad})
