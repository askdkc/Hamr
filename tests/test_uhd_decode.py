"""Cross-check native timing and plane hashes against the regular FFmpeg path."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.movie import media


def test_uhd_bad_digest_fails_closed(monkeypatch, tmp_path):
    path = tmp_path / "shot.mov"
    path.touch()
    monkeypatch.setattr(
        media, "_uhd_frames", lambda _: (_ for _ in ()).throw(ValueError("damaged"))
    )
    with pytest.raises(ValueError, match="damaged"):
        media.inspect_clip(path, frames=72, width=3840, height=2160, fps=24)


@pytest.mark.skipif(
    sys.platform != "darwin"
    or not shutil.which("ffmpeg")
    or not Path("/opt/homebrew/include/libavformat/avformat.h").exists(),
    reason="requires Homebrew FFmpeg libraries on macOS",
)
def test_uhd_timestamps_and_visible_plane_hashes(tmp_path):
    path = tmp_path / "sample.mov"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=3840x2160:r=24",
            "-frames:v",
            "4",
            *media.LOSSLESS_VIDEO,
            str(path),
        ],
        check=True,
    )
    ordinary = media._probe(path, audio=False)
    native = media._probe(path, audio=False, uhd=True)
    assert "sha256" in native["frames"][0]
    assert media._video(path, ordinary, 4, 24, 3840, 2160) == media._video(
        path, native, 4, 24, 3840, 2160
    )
    native["frames"][1]["pts"] += 1
    with pytest.raises(ValueError, match="Discontinuous"):
        media._video(path, native, 4, 24, 3840, 2160)
