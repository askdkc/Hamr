import argparse
import json
import os
import subprocess

import pytest
from PIL import Image

from astrally.direct import sandbox


def test_isolated_project(tmp_path):
    project = tmp_path / "fx"
    sandbox.init(project)
    assert {p.name for p in project.iterdir()} == {*sandbox.SOURCES, "job.json"}
    (project / "scene.cpp").write_text("local edit")
    with pytest.raises(FileExistsError):
        sandbox.init(project)
    assert (project / "scene.cpp").read_text() == "local edit"
    with pytest.raises(ValueError, match="review"):
        sandbox.command(argparse.Namespace(action="run", trust_source=False))


@pytest.mark.parametrize("params", [{"start": 999999, "count": 2}, {"width": -1}, {"fps": 0}])
def test_job_limits(params):
    with pytest.raises(ValueError):
        sandbox.Job(**params)


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="requires a local Metal GPU")
def test_effect_sequence(tmp_path):
    project = tmp_path / "effect"
    sandbox.init(project)
    job = sandbox.Job(width=71, height=65, start=42, count=5)
    (project / "job.json").write_text(job.model_dump_json())
    plates = tmp_path / "plates"
    plates.mkdir()
    for i in range(5):
        Image.new("RGB", (71, 65), (30 * i, 0, 0)).save(plates / f"frame-{42 + i:06}.png")
    out = tmp_path / "take"
    args = argparse.Namespace(
        action="run", project=project, out=out, plates=plates, trust_source=True
    )
    gpu = sandbox.command(args)["gpu"]
    assert gpu["in_flight"] == 3 and gpu["gpu_ms"] > 0
    for i in range(5):
        with Image.open(out / f"frame-{42 + i:06}.png") as frame:
            assert frame.getpixel((0, 0)) == (30 * i, 0, 0, 255)
            assert frame.getchannel("G").getextrema()[1] > 180
    report = json.loads((out / "report.json").read_text())
    assert len(report["inputs"]) == 5 and len(report["outputs"]) == 6
    assert (
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=nb_frames",
                "-of",
                "csv=p=0",
                out / "preview.mp4",
            ]
        ).strip()
        == b"5"
    )
    with pytest.raises(FileExistsError):
        sandbox.command(args)


def test_ocean_template(tmp_path):
    from astrally.direct import cli

    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    project = tmp_path / "sea"
    args = parser.parse_args(["direct", "sandbox", "init", str(project), "--template", "ocean"])
    assert args.func(args) == 0
    job = sandbox.Job.model_validate_json((project / "job.json").read_bytes())
    assert job.count == 2 * job.fps
    for suffix in ("cpp", "metal"):
        assert (project / f"scene.{suffix}").read_bytes() == (
            sandbox.BASE / f"ocean.{suffix}"
        ).read_bytes()


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="requires a local Metal GPU")
def test_ocean_seek(tmp_path):
    project = tmp_path / "ocean"
    sandbox.init(project, "ocean")

    def render(start, count):
        job = sandbox.Job(width=192, height=108, start=start, count=count)
        (project / "job.json").write_text(job.model_dump_json())
        out = tmp_path / str(start)
        args = argparse.Namespace(
            action="run", project=project, out=out, plates=None, trust_source=True
        )
        assert sandbox.command(args)["gpu"]["frames"] == count
        return json.loads((out / "report.json").read_text())["outputs"]

    clip = render(17, 4)
    assert clip["frame-000017.png"] != clip["frame-000020.png"]
    assert clip["frame-000020.png"] == render(20, 1)["frame-000020.png"]


def test_shutter_preview_uses_edit_boundaries(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    project = tmp_path / "scene"
    sandbox.init(project, template="night-shift")
    job = sandbox.Job(start=46, count=4, width=80, height=48)
    (project / "job.json").write_text(job.model_dump_json())
    out = tmp_path / "out"

    def invoke(work, args):
        if args[0] == "./render":
            for i in range(46, 50):
                frame = Image.new("RGBA", (80, 48), (20 + i, 25, 31, 255))
                (work / f"{i}.rgba").write_bytes(frame.tobytes())
            return json.dumps(dict(frames=4, command_status="completed", device="test", mps=True))
        if args[0] == "ffmpeg":
            assert "exposed/frame-%06d.png" in args
            assert "score.wav" in args
            (work / "preview.mp4").write_bytes(b"test")
        return ""

    monkeypatch.setattr(sandbox, "invoke", invoke)
    args = argparse.Namespace(
        action="run", project=project, out=out, plates=None, trust_source=True, shutter=90
    )
    sandbox.command(args)
    report = json.loads((out / "report.json").read_text())
    assert report["exposure"]["frames"][1]["next_pair"] == "cut"
    assert len(list((out / "exposed").glob("*.png"))) == 4
    assert len(list(out.glob("*.png"))) == 4
