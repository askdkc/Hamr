import argparse
import json
import os

import pytest
from PIL import Image

from astrally.direct import cli, ozz, sandbox
from astrally.movie.project import read_json, sha256


def test_ozz_inputs(tmp_path):
    source = tmp_path / "demo"
    sandbox.init(source, "ozz")
    rig, mesh = source / "rig.json", source / "mesh.json"
    with pytest.raises(ValueError, match="together"):
        sandbox.init(tmp_path / "bad", "ozz", mesh)
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    shot = tmp_path / "shot"
    args = parser.parse_args(
        [
            "direct",
            "sandbox",
            "init",
            str(shot),
            "--template",
            "ozz",
            "--mesh",
            str(mesh),
            "--rig",
            str(rig),
        ]
    )
    assert args.func(args) == 0
    assert sha256(shot / "rig.json") == sha256(rig)
    assert sha256(shot / "mesh.json") == sha256(mesh)
    packet = read_json(rig)
    packet["weights"].pop()
    rig.write_text(json.dumps(packet))
    with pytest.raises(ValueError, match="bind vertex"):
        ozz.validate_pair(mesh, rig)


@pytest.mark.parametrize("fault", ["weights", "order", "rotation", "time"])
def test_bad_motion(tmp_path, fault):
    ozz.example(tmp_path)
    data = read_json(tmp_path / "rig.json")
    child = data["joints"][1]
    if fault == "weights":
        data["weights"][0][0]["weight"] = 0
    if fault == "order":
        child["parent"] = 1
    if fault == "rotation":
        child["keys"][0]["rotation"] = [0, 0, 0, 0]
    if fault == "time":
        child["keys"][1]["time"] = 0
    with pytest.raises(ValueError):
        ozz.Rig.model_validate(data)


@pytest.mark.skipif(os.getenv("RUN_OZZ_METAL") != "1", reason="requires ozz SDK and Metal")
def test_ozz_skinning(tmp_path):
    project = tmp_path / "strip"
    sandbox.init(project, "ozz")

    def run(start, count):
        job = sandbox.Job(width=192, height=192, fps=4, count=count, start=start)
        (project / "job.json").write_text(job.model_dump_json())
        out = tmp_path / str(start)
        gpu = sandbox.command(
            argparse.Namespace(
                action="run", project=project, out=out, plates=None, trust_source=True
            )
        )["gpu"]
        assert gpu["joints"] == 2 and gpu["skinning"] == "ozz+metal"
        return out

    clip = run(0, 9)

    def box(i):
        with Image.open(clip / f"frame-{i:06}.png") as im:
            return im.getchannel("A").getbbox()

    assert box(0) == box(8)
    assert box(2)[2] > 160 and box(6)[0] < 32
    assert box(2)[3] == box(0)[3] == box(6)[3]
    assert sha256(clip / "frame-000005.png") == sha256(run(5, 1) / "frame-000005.png")
