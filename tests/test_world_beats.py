"""Editorial direction, independent media keys and region cadence on the film clock."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from hamr.harness import cli, direction, runner, studio
from hamr.harness.contracts import World
from hamr.harness.orrery import create
from hamr.movie.project import fingerprint, read_json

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
