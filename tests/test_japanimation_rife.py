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
with open("calls", "a") as f:
    print(json.dumps(args), file=f)
steps = args["--timesteps"].split(",")
fault = os.environ.get("RIFE_TEST")
if fault == "error":
    sys.exit("metalUnavailable")
if fault == "change":
    Path("keys/frame-000040.png").write_bytes(b"changed")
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
