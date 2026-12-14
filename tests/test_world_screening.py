"""Round-trip real H.264 and AAC with a static shot and a moving reveal."""

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from astrally.harness import runner, screening
from astrally.movie import media
from astrally.movie.project import sha256

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")), reason="requires FFmpeg"
)
Data = dict[str, Any]


def _world(root: Path, fps: int, split: int, frames: int) -> Data:
    """Use the harness's own PNG ingest, shot cache, stereo bed and decoded cut."""
    raster = dict(width=160, height=90, fps=fps)
    jobs = []
    receipts = {}
    clips = []
    for name, start, end in (("detail", 0, split), ("reveal", split, frames)):
        folder = root / name
        folder.mkdir()
        job = dict(id=name, start=start, end=end, key=name)
        jobs.append(job)
        device = folder / "device.json"
        runner.write(device, {"shot": name, "device": "Synthetic test pattern"})
        receipts[name] = str(device)
        for i in range(end - start):
            frame = Image.new("RGB", (160, 90), "#173140" if start else "#462522")
            x = 20 + 2 * i if start else 80
            ImageDraw.Draw(frame).ellipse((x - 11, 34, x + 11, 56), fill="#f7bc63")
            frame.save(folder / f"{i:06d}.png")
        proof = runner._silent(folder, raster, job)
        runner._seal(folder, name, runner._shot_files(job), proof)
        clips.append(folder / "shot.mp4")
    wav, cut = root / "master.wav", root / "film.mov"
    runner._sound(wav, dict(end=frames, seed=7, fps=fps, wind=None))
    decoded = media.assemble(clips, wav, cut, counts=[split, frames - split], **raster)
    return dict(
        shots=jobs, shot_receipts=receipts, cut=str(cut), cut_sha256=sha256(cut), decoded=decoded
    )


def test_two_shot_screening_and_original_stills(tmp_path: Path) -> None:
    result = _world(tmp_path, 24, 36, 96)
    out = tmp_path / "100% screening"
    out.mkdir()
    report = screening.publish(result, out)
    assert json.loads(json.dumps(report, allow_nan=False)) == screening.verify(result, out)
    assert {p.name for p in out.iterdir()} == {"preview.mp4", "poster.png", "frames.png"}
    assert report["files"] == {p.name: sha256(p) for p in out.iterdir()}
    assert report["source_sha256"] == result["cut_sha256"]
    video = report["preview"]
    assert video["frames"] == 96 and video["fps"] == 24
    assert 1 < video["unique_frames"] <= 96
    assert video["samples"] == 192000
    assert (video["channels"], video["sample_rate"]) == (2, 48000)
    assert (video["video_codec"], video["audio_codec"]) == ("h264", "aac")
    assert video["video_start_pts"] == video["audio_start_pts"] == 0
    for kind in ("video", "audio"):
        assert Fraction(video[kind + "_time_base"]) * video[kind + "_duration_ts"] == 4
    raw = (out / "preview.mp4").read_bytes()
    assert video["faststart"] and raw.index(b"moov") < raw.index(b"mdat")
    assert report["rows"] == [
        {"shot": "detail", "frames": [0, 18, 35]},
        {"shot": "reveal", "frames": [36, 66, 95]},
    ]
    assert report["poster_frame"] == 71
    assert (out / "poster.png").read_bytes() == (tmp_path / "reveal/000035.png").read_bytes()
    with Image.open(out / "frames.png") as sheet:
        assert sheet.getpixel((30, 30)) == (70, 37, 34)
        assert sheet.getpixel((30, sheet.height // 2 + 30)) == (23, 49, 64)
    with pytest.raises(FileExistsError):
        screening.publish(result, out)
    assert report["files"] == {p.name: sha256(p) for p in out.iterdir()}
    Image.new("RGB", (160, 90)).save(out / "poster.png")
    with pytest.raises(ValueError, match="Poster"):
        screening.verify(result, out)
    shutil.copyfile(tmp_path / "reveal/000035.png", out / "poster.png")
    with Image.open(out / "frames.png") as sheet:
        edited = sheet.copy()
    edited.putpixel((30, 30), (0, 0, 0))
    edited.save(out / "frames.png")
    with pytest.raises(ValueError, match="Contact sheet"):
        screening.verify(result, out)


@pytest.mark.parametrize("fps", [12, 25, 30, 48, 50, 60])
def test_partial_aac_block_and_two_frame_hold(tmp_path: Path, fps: int) -> None:
    result = _world(tmp_path, fps, 2, 5)
    out = tmp_path / "out"
    out.mkdir()
    report = screening.publish(result, out)
    assert report == screening.verify(result, out)
    video = report["preview"]
    assert video["samples"] == 5 * 48000 // fps
    assert video["samples"] % 1024 != 0
    assert Fraction(video["audio_time_base"]) * video["audio_duration_ts"] == Fraction(5, fps)


def test_reject_shifted_aac_track(tmp_path: Path) -> None:
    result = _world(tmp_path, 24, 2, 5)
    out = tmp_path / "out"
    out.mkdir()
    screening.publish(result, out)
    path = out / "preview.mp4"
    source = path.rename(tmp_path / "aligned.mp4")
    command: list[str | Path] = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-i", source]
    command += ["-itsoffset", "0.05", "-i", source, "-map", "0:v:0", "-map", "1:a:0"]
    subprocess.run(
        [*command, "-c", "copy", "-movflags", "+faststart", path], check=True, timeout=30
    )
    with pytest.raises(ValueError, match="AAC to start at zero"):
        screening.verify(result, out)


def test_invalid_sources_and_broken_links_never_publish(tmp_path: Path) -> None:
    result = _world(tmp_path, 24, 2, 5)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="cut changed"):
        screening.publish(result | {"cut_sha256": "0" * 64}, out)
    (tmp_path / "detail/000000.png").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="Shot PNG changed"):
        screening.publish(result, out)
    assert not list(out.iterdir())
    (out / "poster.png").symlink_to("absent")
    with pytest.raises(FileExistsError):
        screening.publish(result, out)
    assert (out / "poster.png").is_symlink()
    assert not (out / "preview.mp4").exists()
