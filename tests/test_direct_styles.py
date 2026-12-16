import argparse
import json
import os
import subprocess
import wave

import pytest

from astrally.direct import cli, sandbox, style_edit
from astrally.movie.project import sha256


def project_at(root, name):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    path = root / name
    args = parser.parse_args(["direct", "sandbox", "init", str(path), "--template", name])
    assert args.func(args) == 0
    return path


@pytest.mark.parametrize("name", ["night-shift", "cpp-3d-styles"])
def test_edit_ranges(tmp_path, name):
    path = project_at(tmp_path, name)
    edit = style_edit.load(path)
    job = sandbox.Job.model_validate_json((path / "job.json").read_bytes())
    assert edit.select(job).count == 144
    assert edit.select(job, edit.shots[1].name, 0).start == 48
    assert edit.select(job, frame=143).start == 143
    with pytest.raises(ValueError, match="outside"):
        edit.select(job, edit.shots[0].name, 48)
    with pytest.raises(ValueError, match="unknown"):
        edit.select(job, "missing")
    edit.shots[1].name = edit.shots[0].name
    with pytest.raises(ValueError, match="duplicate"):
        edit.select(job)


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="requires Metal")
def test_scored_shot_seek(tmp_path):
    path = project_at(tmp_path, "night-shift")
    (path / "job.json").write_text(
        sandbox.Job(width=128, height=72, start=44, count=44).model_dump_json()
    )

    def take(name, shot=None, frame=None):
        out = tmp_path / name
        sandbox.command(
            argparse.Namespace(
                action="run",
                project=path,
                out=out,
                trust_source=True,
                plates=None,
                shot=shot,
                frame=frame,
            )
        )
        return out

    clip = take("clip")
    detail = take("detail", "detail")
    still = take("still", "detail", 3)
    assert len({sha256(p / "frame-000051.png") for p in (clip, detail, still)}) == 1
    assert not (still / "preview.mp4").exists()
    with wave.open(str(clip / "score.wav")) as a, wave.open(str(detail / "score.wav")) as b:
        a.setpos(4 * 2000)
        assert b.getnchannels() == 2 and b.getnframes() == 36 * 2000
        assert a.readframes(36 * 2000) == b.readframes(36 * 2000)
    info = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", detail / "preview.mp4"]
        )
    )
    video, audio = info["streams"]
    assert video["nb_frames"] == "36" and audio["channels"] == 2
    assert float(audio["duration"]) == pytest.approx(1.5, abs=0.001)
