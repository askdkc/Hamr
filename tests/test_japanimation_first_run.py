"""Check the first-run paths without relying on an existing take or GPU."""

import shutil
import wave
from pathlib import Path

import pytest
from PIL import Image

from astrally.direct.encode import picture_sequence
from astrally.direct.shutter import expose
from astrally.movie import media
from astrally.movie.project import sha256


def test_clean_stage_preserves_opaque_pixels_and_edit_order(tmp_path: Path):
    pytest.importorskip("cv2")
    frames = []
    for n in range(12):
        path = tmp_path / f"frame-{n:06d}.png"
        Image.new("RGBA", (64, 32), (n * 7, 99, 10, 255)).save(path)
        frames.append(path)
    first = tmp_path / "take"
    report = expose(frames, first, (64, 32), 0, cuts=(4, 8))
    assert [row["frame"] for row in report["frames"]] == list(range(12))
    for i, path in enumerate(frames):
        row = report["frames"][i]
        assert row["next_pair"] == ("cut" if i in (3, 7) else "end" if i == 11 else "disabled")
        out = first / path.name
        assert not path.samefile(out)
        assert sha256(path) == row["source_sha256"] == row["output_sha256"] == sha256(out)
        with Image.open(out) as image:
            assert image.convert("RGB").getpixel((0, 0)) == (i * 7, 99, 10)
    frames[0].write_bytes(b"revised")
    assert sha256(first / frames[0].name) == report["frames"][0]["output_sha256"]


def test_zero_degrees_still_validates_alpha_and_protection(tmp_path: Path):
    pytest.importorskip("cv2")
    path = tmp_path / "frame-000000.png"
    Image.new("RGBA", (64, 32), (1, 2, 3, 254)).save(path)
    with pytest.raises(ValueError, match="transparent"):
        expose([path], tmp_path / "a", (64, 32), 0)
    Image.new("RGB", (64, 32)).save(path)
    with pytest.raises(ValueError, match="grayscale"):
        expose([path], tmp_path / "b", (64, 32), 0, protect=tmp_path)
    # Non-PNG frames must be transcoded even when the shutter is off.
    ppm = tmp_path / "in.ppm"
    Image.new("RGB", (64, 32), "gold").save(ppm)
    expose([ppm], tmp_path / "c", (64, 32), 0)
    with Image.open(tmp_path / "c" / path.name) as image:
        assert image.format == "PNG" and image.getpixel((0, 0)) == (255, 215, 0)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg")
def test_single_shot_mux_copies_h264_packets_and_checks_pcm(tmp_path: Path):
    for n in range(4):
        Image.new("RGB", (64, 32), (n, 15, 190)).save(tmp_path / f"frame-{n:06d}.png")
    clip = tmp_path / "picture.mov"
    picture_sequence(tmp_path, clip, ".png", 24, 0)
    wav = tmp_path / "mix.wav"
    with wave.open(str(wav), "wb") as f:
        f.setparams((2, 2, 48000, 0, "NONE", ""))
        f.writeframes(b"\x01\x02\x03\x04" * 8000)
    master = tmp_path / "master.mov"
    params = dict(counts=[4], fps=24, width=64, height=32)
    report = media.assemble([clip], wav, master, **params)
    assert report == media.verify([clip], wav, master, **params)
    assert report["samples"] == 8000

    def packets(path):
        return media._run(
            [
                *media._FFMPEG,
                *media._input(path),
                "-map",
                "0:v",
                "-c:v",
                "copy",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            ]
        )

    assert packets(clip) == packets(master)
