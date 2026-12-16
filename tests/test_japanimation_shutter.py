"""Exercise the actual sequence processor and the decoded review movie."""

import hashlib
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.direct.shutter import expose
from astrally.movie.project import sha256

cv = pytest.importorskip("cv2")
SIZE = (320, 180)


def plates(root, steps=(0, 19, 38, 57), start=40):
    root.mkdir()
    frames = []
    y, x = np.mgrid[: SIZE[1], : SIZE[0]]
    for i, offset in enumerate(steps, start):
        rgb = np.full((*x.shape, 3), [20, 31, 54], np.uint8)
        rgb[20, 18:300] = 196
        radius = np.hypot(y - 90, x - 48 - offset)
        rgb[radius < 32] = [250, 167, 46]
        rgb[radius < 28] = [46, 120, 153]
        rgb[(abs(x - 48 - offset) < 2) & (abs(y - 90) < 22)] = [245, 238, 200]
        path = root / f"frame-{i:06d}.png"
        Image.fromarray(rgb).save(path)
        frames.append(path)
    return frames


def read(path):
    with Image.open(path) as im:
        return np.array(im)


def test_exposure_tracks_direction_and_preserves_still_lines(tmp_path):
    frames = plates(tmp_path / "clean")
    hashes = [sha256(path) for path in frames]
    errors = []
    for shutter in (0, 90, 180):
        dest = tmp_path / str(shutter)
        expose(frames, dest, SIZE, shutter, start=40)
        total = 0
        for path in frames:
            a, b = read(path), read(dest / path.name)
            assert np.array_equal(a[:40], b[:40])
            total += np.count_nonzero(a != b)
            if shutter:
                # No ghost at the previous or next pose. Horizontal travel softens
                # the sides but leaves the horizontal tangent in place.
                assert np.max(np.abs(a[90].astype(int) - b[90])) > 10
                assert np.array_equal(a[:53], b[:53])
                assert np.array_equal(a[127:], b[127:])
        errors.append(total)
    assert errors[0] == 0 < errors[1] < errors[2]
    assert [sha256(path) for path in frames] == hashes


def test_cut_is_exactly_two_independent_takes(tmp_path):
    frames = plates(tmp_path / "clean", (0, 12, 42, 54))
    combined = tmp_path / "whole"
    report = expose(frames, combined, SIZE, 180, start=40, cuts=(42,))
    assert report["frames"][1]["next_pair"] == "cut"
    for i in (0, 2):
        part = tmp_path / str(i)
        expose(frames[i : i + 2], part, SIZE, 180, start=40 + i)
        for path in frames[i : i + 2]:
            assert np.array_equal(read(combined / path.name), read(part / path.name))


def test_protection_holds_and_flashes(tmp_path):
    frames = plates(tmp_path / "clean", (0, 0, 0))
    Image.new("RGB", SIZE, "white").save(frames[-1])
    report = expose(frames, tmp_path / "hold", SIZE, 90, start=40)
    assert [r["next_pair"] for r in report["frames"]] == ["hold", "discontinuity", "end"]
    assert not any(row["changed"] for row in report["frames"])
    frames = plates(tmp_path / "moving")
    masks = tmp_path / "masks"
    masks.mkdir()
    mask = np.zeros(SIZE[::-1], np.uint8)
    mask[:90] = 255
    for frame in frames:
        Image.fromarray(mask).save(masks / frame.name)
    dest = tmp_path / "protected"
    expose(frames, dest, SIZE, 180, start=40, protect=masks)
    for frame in frames:
        a, b = read(frame), read(dest / frame.name)
        assert np.array_equal(a[:90], b[:90])
        assert not np.array_equal(a[90:], b[90:])


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", "direct", "smooth", *args],
        timeout=30,
        capture_output=True,
        text=True,
    )


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg"
)
def test_pinned_edit_with_audio(tmp_path: Path):
    frames = plates(tmp_path / "clean")
    pin = {"file": "source", "sha256": sha256(frames[0])}
    shutil.copyfile(frames[0], tmp_path / "source")
    view = [dict(frame=i, shot=int(i >= 42)) for i in range(44)]
    (tmp_path / "camera.json").write_text(json.dumps(dict(original_video=pin, frames=view)))
    edit = tmp_path / "cut.json"
    edit.write_text(
        json.dumps(
            dict(camera="camera.json", original_video=pin, start=40, endExclusive=44, fps=24)
        )
    )
    pcm = np.arange(8000, dtype="<i2").tobytes()
    audio = tmp_path / "sound.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        stream.writeframes(pcm)
    out = tmp_path / "review %1"
    args = ["--edit", edit, "--project", tmp_path, "--audio", audio]
    result = cli(frames[0].parent, out, *args)
    assert result.returncode == 0, result.stderr
    data = json.loads((out / "report.json").read_text())
    assert data["cuts"] == [42] and data["frames"][1]["next_pair"] == "cut"
    assert data["movie_sha256"] == sha256(out / "master.mov")
    assert data["playback"]["pcm_sha256"] == hashlib.sha256(pcm).hexdigest()
    assert data["playback"]["frames"] == 4 and data["playback"]["fps"] == 24
    assert cli(frames[0].parent, out, *args).returncode != 0
    (tmp_path / "source").write_bytes(b"changed")
    result = cli(frames[0].parent, tmp_path / "other", *args)
    assert result.returncode != 0 and "pin changed" in result.stderr
    assert not (tmp_path / "other").exists()


def test_reject_invalid_input_before_publication(tmp_path):
    frames = plates(tmp_path / "clean")
    out = tmp_path / "review"
    for option in (
        ["--shutter", "nan"],
        ["--shutter", "500"],
        ["--cut", "44"],
        ["--protect", tmp_path / "absent"],
    ):
        assert cli(frames[0].parent, out, "--fps", "24", *option).returncode != 0
        assert not out.exists()
    Image.new("RGBA", SIZE, (35, 40, 55, 0)).save(frames[2])
    assert "transparent" in cli(frames[0].parent, out, "--fps", "24").stderr
    frames[2].unlink()
    assert "Missing frames" in cli(frames[0].parent, out, "--fps", "24").stderr
    assert not out.exists()


def test_explicit_metal_never_falls_back(tmp_path, monkeypatch):
    from astrally.direct import shutter_metal

    def unavailable(*args):
        raise RuntimeError("GPU unavailable for test")

    monkeypatch.setattr(shutter_metal, "MetalExposure", unavailable)
    monkeypatch.setattr(sys, "platform", "darwin")
    paths = plates(tmp_path / "clean", steps=(0, 19))
    with pytest.raises(RuntimeError, match="GPU unavailable"):
        expose(paths, tmp_path / "strict", SIZE, 90, backend="metal")
    assert not (tmp_path / "strict").exists()
    report = expose(paths, tmp_path / "auto", SIZE, 90)
    assert report["execution"]["backend"] == "cpu"
    assert report["execution"]["tracking"] == "opencv-dis"
    assert report["execution"]["flow_pairs"] == 1
    assert report["execution"]["fallback"] == "GPU unavailable for test"
    off = expose(paths, tmp_path / "off", SIZE, 0, backend="metal")
    assert off["execution"]["backend"] == "off"
    assert off["execution"]["tracking"] == "off" and off["execution"]["flow_pairs"] == 0


@pytest.mark.parametrize("cpu_flow", [True, False])
def test_runtime_failure_does_not_switch_backends(tmp_path, monkeypatch, cpu_flow):
    from astrally.direct import shutter_metal

    closed = []

    class Broken:
        device = "test"

        def __init__(self, *args):
            pass

        def estimate(self, *args):
            raise RuntimeError("Flow command failed")

        def apply(self, *args):
            raise RuntimeError("Command failed")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(shutter_metal, "MetalExposure", Broken)
    monkeypatch.setattr(sys, "platform", "darwin")
    paths = plates(tmp_path / "clean")
    with pytest.raises(RuntimeError, match="Command failed" if cpu_flow else "Flow command failed"):
        expose(paths, tmp_path / "out", SIZE, 90, cpu_flow=cpu_flow)
    assert closed == [True]
