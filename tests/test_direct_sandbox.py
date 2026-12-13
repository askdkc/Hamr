import argparse
import json
import os
import subprocess

import pytest
from PIL import Image

from hamr.direct import sandbox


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
