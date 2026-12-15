"""Recovery contracts for the same Blender worker used by world inspect and render."""

import argparse
import json

import numpy as np
import pytest

from astrally.movie.project import read_json, sha256
from astrally.procedural import cli
from astrally.procedural.checkpoints import Checkpoints, digest
from astrally.procedural.compiler import build
from astrally.procedural.render import _prepare
from astrally.procedural.verification import verify


def start(folder, hybrid=False):
    spec = dict(
        jobs=[dict(name=f"frame-{i:06d}", camera="main", time=i / 24) for i in range(4)],
        hybrid=hybrid,
        manifest_sha256="aa",
        worker={"worker": "hash"},
    )
    path = folder / "request.json"
    _prepare(folder, path, spec, False)
    log = Checkpoints(path, spec)
    (folder / "world.blend").write_bytes(b"snapshot")
    log.bind("5.3", ["cpu"])
    return path, spec, log


def capture(log, i):
    row = log.jobs[i]
    image = log.root / (row["name"] + ".png")
    image.write_bytes(b"pixels")
    plate = None
    if log.hybrid:
        plate = dict(frame=i, beauty=digest(image))
        for ext, key in [(".npy", "depth"), (".exr", "exr")]:
            p = image.with_suffix(ext)
            p.write_bytes(key.encode())
            plate[key] = digest(p)
    log.commit(i, row, plate)


def test_recover_completed_prefix_only(tmp_path):
    path, spec, log = start(tmp_path)
    capture(log, 0)
    incomplete = tmp_path / "frame-000001.png"
    incomplete.write_bytes(b"partial")
    for bad in [
        dict(spec, manifest_sha256="bb"),
        dict(spec, worker={}),
        dict(spec, jobs=spec["jobs"][1:]),
    ]:
        with pytest.raises(ValueError, match="same|original"):
            _prepare(tmp_path, path, bad, True)
    assert incomplete.is_file()
    _prepare(tmp_path, path, spec, True)
    assert not incomplete.exists()
    assert next(tmp_path.glob("unfinished-*/frame-000001.png")).read_bytes() == b"partial"
    assert log.prefix() == (spec["jobs"][:1], [])
    with pytest.raises(ValueError, match="device"):
        log.bind("5.4", ["cpu"])
    (tmp_path / "report.json").write_text("{}")
    with pytest.raises(ValueError, match="already complete"):
        _prepare(tmp_path, path, spec, True)


@pytest.mark.parametrize(
    "name", ["world.blend", "frame-000000.png", "frame-000000.npy", "frame-000000.exr"]
)
def test_resume_rejects_changed_artifacts(tmp_path, name):
    path, spec, log = start(tmp_path, True)
    capture(log, 0)
    (tmp_path / name).write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="changed"):
        _prepare(tmp_path, path, spec, True)


def test_receipt_gap_and_mutation(tmp_path):
    path, spec, log = start(tmp_path)
    capture(log, 1)
    with pytest.raises(ValueError, match="missing"):
        _prepare(tmp_path, path, spec, True)
    capture(log, 0)
    pin = log.folder / "000001.json"
    row = read_json(pin)
    row["frame"]["time"] = 44
    pin.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="damaged"):
        _prepare(tmp_path, path, spec, True)


@pytest.mark.blender
@pytest.mark.parametrize("hybrid", [True, False])
def test_restart_blender_reuses_real_pixels(tmp_path, monkeypatch, hybrid):
    """Interrupt at encoder startup, then replay Blender without rendering frames twice."""
    from astrally.procedural import audio

    root = tmp_path / "world"
    src = tmp_path / "in.json"
    src.write_text(
        json.dumps(
            dict(
                version="astrally.world/2",
                seed=5,
                duration=0.5,
                generators={
                    "ground": dict(type="terrain.heightfield", size_m=20, relief_m=0),
                    "guide": dict(type="physics.body", size_m=[1, 1, 1], origin=[0, 0, 0.5]),
                    "marker": dict(
                        type="physics.body",
                        size_m=[1, 1, 1],
                        hidden=False,
                        origin=[2, 0, 1],
                        velocity_m_s=[0, 2, 0],
                    ),
                },
            )
        )
    )
    build(src, root)
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers(dest="op"), None)
    out = tmp_path / "take"
    params = [
        "render",
        str(root),
        "--out",
        str(out),
        "--backend",
        "cycles-cpu",
        "--frames",
        "3",
        "--samples",
        "2",
        "--width",
        "96",
        "--height",
        "64",
    ]
    if hybrid:
        params.append("--hybrid")

    def stop(*args):
        raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(audio, "assemble", stop)
        with pytest.raises(InterruptedError):
            cli.command(parser.parse_args(params))
    image = out / "frame-000000.png"
    pin = sha256(image), image.stat().st_mtime_ns
    with pytest.raises(ValueError, match="original"):
        cli.command(parser.parse_args([*params, "--resume", "--samples", "4"]))
    with pytest.raises(ValueError, match="original"):
        cli.command(parser.parse_args([*params, "--resume", "--denoise", "off"]))
    result = cli.command(parser.parse_args([*params, "--resume"]))
    assert result["denoiser"] == "off"
    assert result["reused_frames"] == 3
    assert (sha256(image), image.stat().st_mtime_ns) == pin
    assert verify(root, out)["plates"] == (3 if hybrid else 0)
    assert result["decoded"]["samples"] == 6000
    if hybrid:
        assert np.load(out / "frame-000000.npy", allow_pickle=False).shape == (64, 96)
