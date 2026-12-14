"""Exercise the CLI contract without requiring Metal in CI."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from astrally.movie.project import sha256


def key(root: Path, frame: int, color: tuple[int, ...], **kwargs) -> Path:
    folder = root / "keys"
    folder.mkdir(exist_ok=True)
    path = folder / f"frame-{frame:06d}.png"
    Image.new("RGBA" if len(color) == 4 else "RGB", (32, 18), color).save(path, **kwargs)
    return path


def cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", "direct", "inbetween", "keys", "take", *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Reproduce 0.1.8's different single/multiple output conventions.
    exe = tmp_path / "rife-metal"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tmp_path}/stub.py" "$@"\n')
    exe.chmod(0o755)
    (tmp_path / "stub.py").write_text("""
import json, sys, os
from pathlib import Path
from PIL import Image

args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
out = Path(args["-o"])
args["bounds"] = [Image.open(args[key]).getbbox() for key in ("-0", "-1")]
with open("calls", "a") as f:
    print(json.dumps(args), file=f)
steps = args["--timesteps"].split(",")
fault = os.environ.get("RIFE_TEST")
if fault == "error":
    sys.exit("metalUnavailable")
if fault == "change":
    Path("keys/frame-000040.png").write_bytes(b"changed")
if fault == "timing":
    Path("timing.json").write_text("{}")
if fault == "missing":
    sys.exit(0)
for t in reversed(steps):
    suffix = f"{float(t):.4f}".rstrip("0")
    path = out if len(steps)==1 else out.with_stem(out.stem + "_t" + suffix)
    image = Image.open(args["-0"]).convert("RGB")
    if fault == "size":
        image = image.resize((16,16))
    if "alpha" not in args["-0"] and Path(args["-0"]).name != "a.png":
        image.putpixel((0,0), (round(float(t)*240),0,0))
    image.save(path)
""")
    monkeypatch.setenv("PATH", str(tmp_path))
    return tmp_path


def test_gaps_clock_and_end_hold(engine: Path):
    for n in (40, 43, 44, 47, 49):
        key(engine, n, (n, 20, 30))
    model = engine / "weights.rmw"
    model.write_bytes(b"model")
    result = cli(
        engine,
        "--fps",
        "24",
        "--factor",
        "2",
        "--cut",
        "47",
        "--hold",
        "47",
        "--tier",
        "fast",
        "--model",
        model.name,
    )
    assert result.returncode == 0, result.stderr
    out = engine / "take"
    report = json.loads((out / "report.json").read_text())
    assert (report["start"], report["endExclusive"], report["fps"]) == (80, 100, 48)
    assert report["cuts"] == [94] and report["review"] == "pending"
    assert (report["keys"], report["generated"], report["held"]) == (5, 6, 9)
    assert report["execution"]["model_sha256"] == sha256(model)
    calls = [json.loads(line) for line in (engine / "calls").read_text().splitlines()]
    assert [c["--timesteps"] for c in calls] == [",".join(str(i / 6) for i in range(1, 6)), "0.5"]
    assert all(c["--tier"] == "fast" and c["--model"] == str(model) for c in calls)
    for i, row in enumerate(report["frames"], 80):
        path = out / "frames" / f"frame-{i:06d}.png"
        assert row["frame"] == i and row["sha256"] == sha256(path)
        if row["kind"] == "rife":
            assert Image.open(path).getpixel((0, 0))[0] == round(row["timestep"] * 240)
        else:
            source = engine / "keys" / f"frame-{row['source']:06d}.png"
            assert path.read_bytes() == source.read_bytes()
    assert cli(engine, "--fps", "24").returncode != 0


def test_translucent_cel_and_visible_hold(engine: Path):
    key(engine, 1, (240, 120, 60, 128))
    key(engine, 4, (50, 100, 200, 0))
    key(engine, 7, (10, 20, 30, 0), compress_level=1)
    result = cli(engine, "--fps", "24")
    assert result.returncode == 0, result.stderr
    assert len((engine / "calls").read_text().splitlines()) == 2
    assert json.loads(result.stdout)["held"] == 2
    with Image.open(engine / "take/frames/frame-000002.png") as im:
        assert im.mode == "RGBA"
        pixel = im.getpixel((0, 0))
        assert all(abs(a - b) <= 1 for a, b in zip(pixel, (240, 120, 60, 128), strict=True))


def test_edit_pins_and_shot_boundaries(engine: Path):
    for n in (40, 43, 45):
        key(engine, n, (n, 0, 0))
    video = engine / "source"
    video.write_bytes(b"original")
    pin = dict(file=video.name, sha256=sha256(video))
    frames = [dict(frame=i, shot=int(i >= 43)) for i in range(46)]
    (engine / "camera.json").write_text(json.dumps(dict(original_video=pin, frames=frames)))
    edit = dict(start=40, endExclusive=46, fps=24, camera="camera.json", original_video=pin)
    (engine / "cut.json").write_text(json.dumps(edit))
    video.write_bytes(b"changed")
    assert "pin changed" in cli(engine, "--edit", "cut.json").stderr
    assert not (engine / "take").exists()
    video.write_bytes(b"original")
    result = cli(engine, "--edit", "cut.json")
    assert result.returncode == 0, result.stderr
    report = json.loads((engine / "take/report.json").read_text())
    assert report["edit"]["original_video"] == pin and report["cuts"] == [43]
    assert [r["kind"] for r in report["frames"]] == ["key", "hold", "hold", "key", "rife", "key"]


@pytest.mark.parametrize("fault", ["missing", "size", "error", "change"])
def test_bad_run_publishes_nothing(engine: Path, fault: str, monkeypatch: pytest.MonkeyPatch):
    key(engine, 40, (10, 20, 30))
    key(engine, 43, (40, 20, 30))
    monkeypatch.setenv("RIFE_TEST", fault)
    result = cli(engine, "--fps", "24")
    assert result.returncode == 1 and "Traceback" not in result.stderr
    assert not (engine / "take").exists()
    assert (engine / "calls").exists()


def test_reject_bad_clock_missing_cut_and_missing_executable(engine: Path):
    key(engine, 40, (10, 20, 30))
    key(engine, 43, (20, 20, 30))
    for option in (
        ("--cut", "42"),
        ("--factor", "6"),
        ("--hold", "43"),
        ("--rife-metal", "absent"),
    ):
        assert cli(engine, "--fps", "24", *option).returncode == 1
        assert not (engine / "take").exists()
    assert not (engine / "calls").exists()


def character_cel(path: Path, x: int) -> Path:
    im = Image.new("RGBA", (32, 18))
    im.paste((x, 40, 90, 255), (x, 3, x + 5, 15))
    im.save(path)
    return path


def character_keys(root: Path):
    folder = root / "keys"
    folder.mkdir()
    character_cel(folder / "frame-000040.png", 2)
    character_cel(folder / "frame-000046.png", 14)
    ideal = character_cel(folder / "turn.png", 8)
    return dict(
        character="lead",
        ideals=[
            dict(
                frame=43,
                path=ideal.name,
                sha256=sha256(ideal),
                approved_by="director",
                protect="奥の目の形と前髪の重なり",
            )
        ],
    )


def test_ideal_is_an_input_on_both_sides_and_never_redrawn(engine: Path):
    guide = character_keys(engine)
    manifest = engine / "keys/character.json"
    manifest.write_text(json.dumps(guide))
    result = cli(engine, "--fps", "24", "--character", "lead", "--factor", "2")
    assert result.returncode == 0, result.stderr
    report = json.loads((engine / "take/report.json").read_text())
    assert (report["character"], report["guide_sha256"]) == ("lead", sha256(manifest))
    assert (report["keys"], report["ideals"], report["generated"]) == (3, 1, 10)
    assert report["execution"]["pairs"] == 2 and report["review"] == "pending"
    rows = report["frames"]
    assert rows[5]["right"] == rows[7]["left"] == 43
    assert rows[6]["ideal"] == guide["ideals"][0] and rows[6]["kind"] == "key"
    original = engine / "keys/turn.png"
    assert (engine / "take/frames/frame-000086.png").read_bytes() == original.read_bytes()
    calls = [json.loads(line) for line in (engine / "calls").read_text().splitlines()]
    # The real CLI receives premultiplied color and alpha separately.
    assert [c["bounds"] for c in calls] == [
        [[2, 3, 7, 15], [8, 3, 13, 15]],
        [[2, 3, 7, 15], [8, 3, 13, 15]],
        [[8, 3, 13, 15], [14, 3, 19, 15]],
        [[8, 3, 13, 15], [14, 3, 19, 15]],
    ]


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "empty",
        "wrong_id",
        "changed",
        "duplicate",
        "outside",
        "conflict",
        "hold",
        "cut",
        "opaque",
        "invisible",
        "uncovered",
        "blank_note",
    ],
)
def test_invalid_character_handoff_stops_before_inference(engine: Path, fault: str):
    guide = character_keys(engine)
    ideal = guide["ideals"][0]
    options = ["--fps", "24", "--character", "lead"]
    if fault == "empty":
        guide["ideals"] = []
    elif fault == "wrong_id":
        guide["character"] = "partner"
    elif fault == "changed":
        character_cel(engine / "keys/turn.png", 9)
    elif fault == "duplicate":
        guide["ideals"].append(ideal)
    elif fault == "outside":
        ideal["frame"] = 47
    elif fault == "conflict":
        ideal["frame"] = 40
    elif fault == "hold":
        options.extend(["--hold", "40"])
    elif fault == "cut":
        options.extend(["--cut", "46"])
    elif fault == "opaque":
        key(engine, 46, (1, 2, 3, 255))
    elif fault == "invisible":
        path = engine / "keys/turn.png"
        Image.new("RGBA", (32, 18)).save(path)
        ideal["sha256"] = sha256(path)
    elif fault == "uncovered":
        character_cel(engine / "keys/frame-000050.png", 17)
    elif fault == "blank_note":
        ideal["protect"] = "   "
    if fault != "missing":
        (engine / "keys/character.json").write_text(json.dumps(guide))
    result = cli(engine, *options)
    assert result.returncode == 1 and "Traceback" not in result.stderr
    assert not (engine / "take").exists()
    assert not (engine / "calls").exists()


def test_cast_edit_requires_matching_guide_even_without_flag(engine: Path):
    guide = character_keys(engine)
    video = engine / "video"
    video.write_bytes(b"original")
    pin = dict(file=video.name, sha256=sha256(video))
    frames = [dict(frame=i, shot=5) for i in range(47)]
    (engine / "camera.json").write_text(json.dumps(dict(original_video=pin, frames=frames)))
    edit = dict(
        start=40,
        endExclusive=47,
        fps=24,
        camera="camera.json",
        original_video=pin,
        castByShot={"5": ["lead"]},
    )
    (engine / "cut.json").write_text(json.dumps(edit))
    assert "character.json" in cli(engine, "--edit", "cut.json").stderr
    path = engine / "keys/character.json"
    path.write_text(json.dumps(dict(guide, character="partner")))
    assert "shot 5" in cli(engine, "--edit", "cut.json").stderr
    assert not (engine / "calls").exists()
    key_path = engine / "keys/frame-000040.png"
    guide["ideals"][0].update(frame=40, path=key_path.name, sha256=sha256(key_path))
    path.write_text(json.dumps(guide))
    result = cli(engine, "--edit", "cut.json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["generated"] == 5


def test_mixed_ideal_and_holds(engine: Path):
    guide = character_keys(engine)
    (engine / "keys/character.json").write_text(json.dumps(guide))
    sheet = engine / "timing.json"
    sheet.write_text('{"40": [2, 1], "43": [3]}')
    result = cli(engine, "--fps", "24", "--character", "lead", "--timing", sheet.name)
    assert result.returncode == 0, result.stderr
    report = json.loads((engine / "take/report.json").read_text())
    assert report["timing_sha256"] == sha256(sheet)
    assert report["timing"] == json.loads(sheet.read_text())
    rows = report["frames"]
    assert [r["kind"] for r in rows] == ["key", "hold", "rife", "key", "hold", "hold", "key"]
    assert rows[2]["timestep"] == 2 / 3
    assert rows[3]["sha256"] == guide["ideals"][0]["sha256"]
    assert [r["exposure"] for r in rows if r["kind"] == "hold"] == [40, 43, 43]
    assert report["review"] == "pending"


def test_mixed_timing_cache_and_fps(engine: Path):
    for frame in (10, 13, 16, 19):
        key(engine, frame, (frame, 20, 30))
    model = engine / "weights.rmw"
    model.write_bytes(b"model")
    sheet = engine / "timing.json"
    sheet.write_text('{"10":[2,1,3],"13":[3,2,1]}')
    options = (
        "--fps",
        "24",
        "--factor",
        "2",
        "--on",
        "3",
        "--timing",
        sheet.name,
        "--model",
        model.name,
    )
    result = cli(engine, *options)
    assert result.returncode == 0, result.stderr
    take = engine / "take"
    report = json.loads((take / "report.json").read_text())
    assert [r["frame"] for r in report["frames"] if r["kind"] == "rife"] == [22, 23, 29, 31, 35]
    assert report["frames"][-1]["exposure"] == 38
    take.rename(engine / "old")
    sheet.write_text('{"10":[1,2,3],"13":[3,2,1]}')
    result = cli(engine, *options, "--reuse", "old")
    assert result.returncode == 0, result.stderr
    report = json.loads((take / "report.json").read_text())
    assert report["reused"] == 3 and report["execution"]["pairs"] == 1
    assert [r["frame"] for r in report["frames"] if r.get("reused")] == [29, 31, 35]


@pytest.mark.parametrize(
    ("sheet", "extra"),
    [
        ("{}", []),
        ('{"40":[2,1],"40":[3]}', []),
        ('{"40":[true,2]}', []),
        ('{"40":[1.0,2]}', []),
        ('{"40":[0,3]}', []),
        ('{"40":[2,1,3]}', []),
        ('{"43":[1]}', []),
        ('{"41":[3]}', []),
        ('{"46":[1]}', []),
        ('{"40":[3]}', ["--hold", "40"]),
        ('{"40":[3]}', ["--cut", "43"]),
    ],
)
def test_invalid_timing_never_starts_inference(engine: Path, sheet, extra):
    for frame in (40, 43, 46):
        key(engine, frame, (frame, 20, 30))
    (engine / "timing.json").write_text(sheet)
    result = cli(engine, "--fps", "24", "--timing", "timing.json", *extra)
    assert result.returncode == 1 and "Traceback" not in result.stderr
    assert not (engine / "take").exists()
    assert not (engine / "calls").exists()


def test_timing_changed_during_run(engine: Path, monkeypatch: pytest.MonkeyPatch):
    key(engine, 40, (10, 20, 30))
    key(engine, 46, (40, 20, 30))
    (engine / "timing.json").write_text('{"40":[2,1,3]}')
    monkeypatch.setenv("RIFE_TEST", "timing")
    result = cli(engine, "--fps", "24", "--timing", "timing.json")
    assert result.returncode == 1 and "Timing sheet changed" in result.stderr
    assert not (engine / "take").exists()


def test_timing_cannot_bridge_inserted_ideal(engine: Path):
    guide = character_keys(engine)
    (engine / "keys/character.json").write_text(json.dumps(guide))
    (engine / "timing.json").write_text('{"40":[2,1,3]}')
    result = cli(engine, "--fps", "24", "--timing", "timing.json")
    assert result.returncode == 1 and "totaling 3" in result.stderr
    assert not (engine / "calls").exists()


def test_exact_24_to_60_sampling_with_fractional_keys(engine: Path):
    for i in range(24):
        key(engine, i, (i, 0, 0))
    result = cli(engine, "--fps", "24", "--output-fps", "60")
    assert result.returncode == 0, result.stderr
    report = json.loads((engine / "take/report.json").read_text())
    assert (report["start"], report["endExclusive"], report["fps"]) == (0, 60, 60)
    assert (report["keys"], report["shown_keys"], report["generated"], report["held"]) == (
        24,
        13,
        46,
        1,
    )
    for n, row in enumerate(report["frames"]):
        left, phase = divmod(n * 24, 60)
        if phase and left < 23:
            assert row["kind"] == "rife" and row["left"] == left
            assert row["timestep"] == phase / 60
        else:
            assert row["source"] == left


def test_fractional_ideal_and_end_are_preserved(engine: Path):
    guide = character_keys(engine)
    (engine / "keys/character.json").write_text(json.dumps(guide))
    result = cli(engine, "--fps", "24", "--output-fps", "60")
    assert result.returncode == 0, result.stderr
    report = json.loads((engine / "take/report.json").read_text())
    assert (report["start"], report["endExclusive"]) == (100, 118)
    rows = report["frames"]
    assert rows[8]["ideal"] == guide["ideals"][0]
    assert rows[8]["sha256"] == guide["ideals"][0]["sha256"]
    assert rows[9]["timestep"] == 0.2


def test_fractional_cuts_holds_and_invalid_rates(engine: Path):
    for i in (1, 3, 5, 7):
        key(engine, i, (i, 0, 0))
    for rate in ("0", "23", "121"):
        assert cli(engine, "--fps", "24", "--output-fps", rate).returncode == 1
    result = cli(engine, "--fps", "24", "--output-fps", "60", "--cut", "3", "--hold", "3")
    assert result.returncode == 0, result.stderr
    report = json.loads((engine / "take/report.json").read_text())
    assert (report["start"], report["endExclusive"], report["cuts"]) == (3, 20, [8])
    assert [row["source"] for row in report["frames"][:10]] == [1] * 5 + [3] * 5
