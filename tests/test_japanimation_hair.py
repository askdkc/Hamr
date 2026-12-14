"""Screen-space hair registration, independent of production artwork."""

import argparse
import json
import math
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from astrally.direct import cli, hair_quality, motion
from astrally.direct.hair import Dynamics
from astrally.direct.pose import Rig
from astrally.docs.japanimation import plan, search
from astrally.docs.production import production_root
from astrally.movie.project import read_json, sha256


@pytest.fixture
def rig(tmp_path):
    def paint(name, w, color):
        art = Image.new("RGBA", (w, 16))
        draw = ImageDraw.Draw(art)
        draw.rectangle((1, 2, w - 2, 13), color, outline="black")
        draw.rectangle((w - 7, 6, w - 4, 9), "white")
        path = tmp_path / f"{name}.png"
        art.save(path)
        return dict(path=path.name, approved_by="test", sha256=sha256(path))

    cel = dict(**paint("head", 18, "#ff9955"), pivot=[9, 8], z=0, frame=0)
    guide = dict(
        **paint("lock", 80, "#643f97"),
        id="right",
        bone="head",
        offset=[0, 0],
        z=1,
        guide=[[x, 8] for x in (0, 20, 40, 60, 80)],
        half_widths=[8] * 5,
        min_motion_px=1,
        avoid=[dict(bone="head", center=[-18, 0], radius=6)],
    )
    return dict(
        character="test",
        start=0,
        endExclusive=120,
        fps=60,
        size=[180, 150],
        breakdown_px=0.5,
        x=42,
        y=[dict(frame=0, value=50), dict(frame=25, value=82)],
        bones=[dict(name="head", length=10, cels=[cel])],
        hair=[guide],
    )


def run(tmp_path, rig, *options):
    path = tmp_path / "motion.json"
    path.write_text(json.dumps(rig))
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    args = parser.parse_args(["direct", "motion", str(path), str(tmp_path / "take"), *options])
    result = motion.command(args)
    return read_json(Path(result["report"]))


def test_saved_hair_and_preflight(tmp_path, rig):
    pytest.importorskip("cv2")
    preflight = run(tmp_path, rig, "--guides-only")
    assert preflight["guides_only"] and not (tmp_path / "take/frames").exists()
    (tmp_path / "take").rename(tmp_path / "quick")
    report = run(tmp_path, rig)
    assert report["review"] == "pending"
    qc = report["quality"]["hair"]
    assert qc == preflight["quality"]["hair"]
    assert qc["hz"] == 240 and qc["iterations"] == 8
    stats = qc["clumps"]["right"]
    assert stats["arc_error_p95"] < 0.01 and stats["arc_error_max"] < 0.03
    assert stats["root_error_max_px"] == 0 and stats["tip_excursion_px"] > 1
    assert len(report["frames"]) == 120
    for i, row in enumerate(report["frames"]):
        assert row["hair"] == preflight["frames"][i]["hair"]
        points = row["hair"]["right"]["points"]
        assert points[0] == row["joints"]["head"]["base"]
        if i == 10:
            assert points[-1][1] < points[0][1]
        if i == 119:
            assert points[-1][1] == pytest.approx(points[0][1], abs=0.01)
        path = tmp_path / f"take/frames/frame-{i:06d}.png"
        assert sha256(path) == row["sha256"]
        with Image.open(path) as image:
            rgba = np.asarray(image)
            y, x = np.where((rgba[:, :, :3] > 220).all(axis=2) & (rgba[:, :, 3] > 220))
            # The white ink is five pixels back from the tip. Measure it in the saved PNG.
            expected = 0.75 * np.array(points[-1]) + 0.25 * np.array(points[-2])
            assert len(x) > 5 and math.dist([x.mean() + 0.5, y.mean() + 0.5], expected) < 1
            if not i:
                assert image.getpixel((42, 50))[:3] == (255, 153, 85)
                assert image.getpixel((43, 50))[:3] == (0, 0, 0)


def test_rotating_head_hierarchy_and_wind(rig):
    rig["bones"][0]["angle"] = [dict(frame=0, value=0), dict(frame=40, value=35)]
    lock = rig["hair"][0]
    lock.update(offset=[0, -12], wind_y=[dict(frame=0, value=0), dict(frame=50, value=2500)])
    child = dict(lock, id="fringe", parent="right", offset=[0, 9], wind_y=0)
    rig["hair"].append(child)

    def simulate():
        return [row for *_, row in Dynamics(Rig.model_validate(rig)).frames()]

    a = simulate()
    assert a == simulate()
    assert all(list(row) == ["right", "fringe"] for row in a)
    assert a[40]["right"]["points"][0] == pytest.approx(
        [42 + 12 * math.sin(math.radians(35)), 82 - 12 * math.cos(math.radians(35))]
    )
    del child["parent"]
    assert a[-1]["fringe"] != simulate()[-1]["fringe"]


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (dict(parent="right"), "earlier parent"),
        (dict(bone="missing"), "anchor bone"),
        (dict(half_widths=[4]), "width profile"),
        (dict(guide=[[0, 8], [0, 8], [40, 8], [60, 8], [80, 8]]), "lengths"),
        (dict(guide=[[0, 8], [20, 8], [0, 8], [60, 8], [80, 8]]), "Collapsed"),
        (dict(guide=[[0, 8], [20, 8], [20, 10], [60, 8], [80, 8]]), "Folded"),
        (dict(avoid=[dict(bone="head", center=[10, 0], radius=1)]), "Penetration"),
        (dict(wind_x=1e6, stretch_compliance=1), "Arc length"),
        (dict(wind_y=[dict(frame=120, value=0)]), "Keys"),
        (dict(min_motion_px=200), "insufficient tip"),
        (dict(sha256="0" * 64), "Artwork changed"),
    ],
)
def test_reject_bad_guides(tmp_path, rig, change, error):
    rig["hair"][0].update(change)
    with pytest.raises(ValueError, match=error):
        run(tmp_path, rig, "--guides-only")
    assert not (tmp_path / "take").exists()


def test_duplicate_or_clipped_clump(tmp_path, rig):
    rig["hair"] *= 2
    with pytest.raises(ValueError, match="unique clump"):
        run(tmp_path, rig, "--guides-only")
    pytest.importorskip("cv2")
    rig["hair"].pop()
    rig["hair"][0]["half_widths"] = [2] * 5
    with pytest.raises(ValueError, match="full artwork"):
        run(tmp_path, rig)
    assert not (tmp_path / "take").exists()


def test_decoded_quality_blocks_freeze_and_wrong_clock(tmp_path):
    cv2 = pytest.importorskip("cv2")
    for name in ("still", "moving"):
        writer = cv2.VideoWriter(
            str(tmp_path / f"{name}.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 60, (96, 96)
        )
        assert writer.isOpened()
        for i in range(8):
            image = np.zeros((96, 96, 3), np.uint8)
            cv2.circle(image, (40 + (i if name == "moving" else 0), 40), 18, (255, 170, 90), -1)
            writer.write(image)
        writer.release()
    args = argparse.Namespace(
        clip=tmp_path / "still.avi",
        baseline=tmp_path / "moving.avi",
        roi=[0, 0, 96, 96],
        frames=8,
        fps=60,
    )
    report = hair_quality.command(args)
    assert report["clip"]["repeated_frames"] == list(range(1, 8))
    assert report["comparison"] == "inspect" and report["review"] == "pending"
    assert report["baseline"]["mean_motion_px"] > 0.01
    assert any("follow-through" in r for r in report["repairs"])
    for key, value in [("fps", 24), ("roi", [20, 20, 96, 96]), ("frames", 7), ("frames", 9)]:
        with pytest.raises(ValueError):
            hair_quality.command(argparse.Namespace(**{**vars(args), key: value}))


def test_hair_workflow():
    folder = production_root() / ".agents/skills/japanimation-workflow/references"
    assert "hair" in search(folder, "毛束の形状が崩れる")["scenes"]
    assert "hair-dynamics" in plan(folder, ["hair"])["techniques"]


def test_isolated_curved_strip_keeps_its_rest_drawing(tmp_path, rig):
    pytest.importorskip("cv2")
    rig["bones"][0]["cels"] = []
    rig.update(y=50, endExclusive=2)
    lock = rig["hair"][0]
    lock.update(
        guide=[[-3, 8], [20, 10], [40, 11], [60, 10], [83, 8]],
        half_widths=[12] * 5,
        min_motion_px=0,
    )
    report = run(tmp_path, rig)
    assert report["quality"]["repeated_frames"] == [1]
    with (
        Image.open(tmp_path / "take/frames/frame-000000.png") as output,
        Image.open(tmp_path / "lock.png") as art,
    ):
        assert output.crop((45, 42, 125, 58)).tobytes() == art.tobytes()


@pytest.mark.skipif(
    not os.environ.get("ASTRALLY_NAGI60"), reason="Local regression clip not supplied"
)
def test_nagi60_regression():
    pytest.importorskip("cv2")
    path = Path(os.environ["ASTRALLY_NAGI60"])
    assert sha256(path) == "73158bc80f8c622a82b0dc0a20cc24ce0d7b325c7212d6d274fed4d017b5b45c"
    result = hair_quality.measure(path, [800, 144, 428, 360], 60, 120)
    assert result["size"] == [1280, 720] and len(result["pairs"]) == 119
    assert result["min_coverage"] > 0.9 and not result["repeated_frames"]
    assert 1 < result["warp_mae"] < 2.5
    assert result["mean_motion_px"] > 0.3
