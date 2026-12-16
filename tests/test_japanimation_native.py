"""Native clock, editable artwork, solver parity and visibility changes."""

import argparse
import json
import shutil
from zipfile import ZipFile

import numpy as np
import pytest
from PIL import Image

from astrally.direct import cli, motion, parts, temporal_quality, world
from astrally.direct.contact import native_step
from astrally.direct.pose import Key, sample
from astrally.direct.timeline import Timeline
from astrally.movie.project import read_json, sha256
from astrally.surface import groom_ir, hair_cloth


def args(*argv):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    return parser.parse_args(["direct", *map(str, argv)])


def test_c2_and_grid():
    keys = [Key(frame=f, value=f, curve="c2") for f in [0, 10, 20]]
    h = 1e-4
    assert sample(keys, 2.5, 24) == pytest.approx(0.654296875)
    for sign in (-1, 1):
        t = 10 + sign * h
        assert (sample(keys, t, 24) - 10) / (t - 10) == pytest.approx(1, abs=1e-6)
    for fps in (24, 30, 60, 120):
        clock = Timeline(24, fps, 240, 264)
        assert clock.frames == range(fps * 10, fps * 11)
    with pytest.raises(ValueError, match="boundaries"):
        Timeline(24, 60, 1, 25)


def test_parts_preserve_alpha_and_require_review(tmp_path):
    source = tmp_path / "key.png"
    im = Image.new("RGBA", (10, 10))
    im.paste((10, 90, 120, 255), (2, 1, 8, 8))
    im.putpixel((6, 5), (10, 50, 60, 178))
    im.save(source)
    key = dict(
        frame=1, path=source.name, sha256=sha256(source), approved_by="fixture", protect="edge"
    )
    (tmp_path / "character.json").write_text(json.dumps(dict(character="test", ideals=[key])))
    recipe = tmp_path / "sheet.json"
    data = dict(
        guide="character.json",
        frame=1,
        parts=[
            dict(name="face", joint="base", pivot=[5, 5]),
            dict(name="eye", joint="gaze", pivot=[6, 4], polygon=[[5, 3], [8, 3], [8, 7], [5, 7]]),
        ],
    )
    recipe.write_text(json.dumps(data))
    out = tmp_path / "parts"
    result = parts.command(args("parts", recipe, out))
    assert result["parts"] == 2 and result["review"] == "pending"
    with ZipFile(out / "layers.ora") as archive:
        assert archive.testzip() is None and "eye.png" in archive.namelist()
    np.testing.assert_array_equal(np.asarray(im), np.asarray(Image.open(out / "mergedimage.png")))
    source.write_bytes((out / "eye.png").read_bytes())
    with pytest.raises(ValueError):
        parts.command(args("parts", recipe, tmp_path / "bad"))
    assert not (tmp_path / "bad").exists()


def test_projected_parts_and_history(tmp_path):
    source = tmp_path / "key.png"
    im = Image.new("RGBA", (8, 8))
    im.paste((255, 0, 0, 255), (1, 1, 7, 7))
    im.save(source)
    cel = dict(
        frame=0, path=source.name, sha256=sha256(source), approved_by="test", pivot=[4, 4], z=1
    )
    rig = dict(
        character="lead",
        size=[64, 48],
        fps=24,
        start=0,
        endExclusive=4,
        x=0,
        y=0,
        bones=[dict(name="patch", world_joint="head", length=1, cels=[cel])],
        breakdown_px=1,
    )
    path = tmp_path / "rig.json"
    path.write_text(json.dumps(rig))
    scene = dict(
        intent="test",
        size=rig["size"],
        fps=24,
        start=0,
        endExclusive=4,
        nodes=dict(
            head=dict(
                position=[[dict(frame=0, value=0), dict(frame=3, value=0.25)], 0, 0],
                rotation=[dict(frame=0, xyzw=[0, 0, 0, 1]), dict(frame=3, xyzw=[0, 0, 0, -1])],
            )
        ),
        camera=dict(name="Camera", position=[0, 0, 1], target=[0, 0, 0], lens_mm=36),
        characters=dict(lead=dict(anchor="head", joints=["head"])),
    )
    src = tmp_path / "world.json"
    src.write_text(json.dumps(scene))
    for fps in [60, 120]:
        stage = tmp_path / f"world{fps}"
        take = tmp_path / f"take{fps}"
        world.command(args("world", src, stage, "--native", fps, "--guides"))
        result = motion.command(
            args("motion", path, take, "--native", fps, "--world", stage, "--temporal")
        )
        assert result["native_frames"] == fps // 6
        assert result["interpolated_frames"] == 0
        assert len(list((stage / "guides").glob("*.png"))) == fps // 6
        quality = temporal_quality.measure(take)
        assert quality["parts"]["patch"]["updates"] > 1
        with np.load(take / "temporal/frame-000000.npz") as data:
            assert data["occlusion"].all() and data["depth_m"][24, 32] == 1
        with np.load(take / "temporal/frame-000004.npz") as data:
            assert data["backward_px"][:, :, 0].min() < 0
    a, b = [read_json(tmp_path / f"take{fps}/report.json") for fps in (60, 120)]
    assert [r["sha256"] for r in a["frames"]] == [r["sha256"] for r in b["frames"][::2]]
    (take / "temporal/frame-000001.npz").write_bytes(b"bad")
    with pytest.raises(ValueError, match="changed"):
        temporal_quality.measure(take)


@pytest.mark.skipif(not shutil.which("c++"), reason="C++17 required")
def test_native_contacts_match_reference():
    packet = groom_ir.generate(groom_ir.normalize_profile(dict(guide_points=6)), 2, 4, 12)
    panel = hair_cloth.cloth_data(hair_cloth.demo_panel(packet))

    def run(step):
        return list(
            hair_cloth.simulate(
                packet,
                panel,
                frames=10,
                substeps=2,
                iterations=3,
                hair_accel=(0.0, 0.0, -3.5),
                guides_only=True,
                step_factory=step,
            )
        )

    reference, candidate = run(None), run(native_step)
    assert sum(row[2]["contacts"] for row in candidate) > 0
    for actual, expected in zip(candidate, reference, strict=True):
        for i in (0, 1):
            np.testing.assert_allclose(actual[i], expected[i], rtol=0, atol=1e-9)
        assert actual[2]["contacts"] == expected[2]["contacts"]
