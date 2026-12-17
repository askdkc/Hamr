"""Strict art alignment must reject changes the crop metric cannot see."""

import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.direct import cut_alignment
from astrally.movie.project import sha256

ROOT = Path(__file__).resolve().parents[1]


def command(*args):
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", *map(str, args)],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        check=False,
    )


def test_alignment_has_explicit_cli_gate():
    result = command("direct", "cut-report", "--help")
    assert result.returncode == 0, result.stderr
    assert "--require-alignment-pass" in result.stdout


def mask_png(path, pixels):
    Image.fromarray(pixels.astype(np.uint8) * 255).save(path)
    return {"path": path.name, "sha256": sha256(path)}


def json_file(path, value):
    path.write_text(json.dumps(value))
    return path


def expected_art(root, name, angle, motion=0):
    """Independent rectangle ray projection in the calibrated orthographic camera."""
    y, x = np.indices((32, 32))
    u = (x + 0.5 - 16) / 8
    v = (16 - y - 0.5) / 8
    c, s = math.cos(angle), math.sin(angle)
    surface = {
        "back": (-1, 1, -1, 1, 0),
        "front": (motion, motion + 1.375, -0.5, 0.5, 0.5),
        "covered": (0.25, 0.5, -0.125, 0.125, 0.1),
    }
    coverage = {}
    for part, (x0, x1, y0, y1, z) in surface.items():
        coverage[part] = (u >= c * x0 - s * z) & (u <= c * x1 - s * z) & (v >= y0) & (v <= y1)
    front, covered, back = [coverage[p] for p in ("front", "covered", "back")]
    masks = {
        "front": mask_png(root / f"{name}-front.png", front),
        "back": mask_png(root / f"{name}-back.png", back & ~front & ~covered),
    }
    art = np.dstack([front * 255, (back & ~front) * 255, back * 0]).astype(np.uint8)
    file = root / f"{name}-art.png"
    Image.fromarray(art).save(file)
    xy = [16 + 8 * (c * (0.3125 + motion) - s * 0.5), 15.0]
    limits = dict(
        min_iou=1,
        max_boundary_p95_px=0.1,
        max_boundary_px=0.1,
        max_excess_fraction=0,
        max_missing_fraction=0,
    )
    return dict(
        role="production" if name == "production" else "holdout",
        camera=name.title(),
        artwork=dict(path=file.name, sha256=sha256(file)),
        parts={
            "front": dict(
                mask=masks["front"],
                limits=limits,
                landmarks={
                    "tip": dict(xy=xy, max_error_px=0.01),
                },
            ),
            "back": dict(visibility="partial", mask=masks["back"], limits=limits),
            "covered": dict(visibility="hidden"),
        },
        order={
            "front-over-back": dict(
                front="front",
                back="back",
                region=mask_png(root / f"{name}-order.png", front & back),
                min_front_fraction=1,
                max_back_fraction=0,
            )
        },
    )


@pytest.fixture
def scene(tmp_path):
    if os.environ.get("RUN_BLENDER") != "1":
        pytest.skip("RUN_BLENDER=1 runs the real headless Blender path")
    blender = shutil.which("blender")
    assert blender, "RUN_BLENDER=1 requires installed Blender"
    shot = tmp_path / "shot.blend"
    result = subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "-P",
            str(ROOT / "tests/fixtures/cut_alignment_scene.py"),
            "--",
            str(shot),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return shot


def checks(root, shot, *, motion=0):
    return dict(
        cut="fixture",
        fps=24,
        start=7,
        endExclusive=10,
        alignment=dict(
            source=dict(path=shot.name, sha256=sha256(shot)),
            scene="Scene",
            view_layer="ViewLayer",
            character="fixture",
            frame=7,
            blender_frame_offset=0,
            canvas=[32, 32],
            min_angle_degrees=15,
            scale_px=8,
            opaque_geometry=True,
            bindings={name: [{"object": name.title()}] for name in ("front", "back", "covered")},
            landmarks={"tip": {"object": "Point"}},
            views={
                name: expected_art(root, name, angle, motion)
                for name, angle in (
                    ("production", 0),
                    ("holdout", math.pi / 6),
                )
            },
        ),
    )


def assess(tmp_path, checks_value, out, *, takes=()):
    plan = json_file(tmp_path / "checks.json", checks_value)
    result = command(
        "direct",
        "cut-report",
        *takes,
        "--checks",
        plan,
        "--out",
        tmp_path / out,
        "--require-alignment-pass",
    )
    path = tmp_path / out / "report.json"
    return result, json.loads(path.read_text()) if path.exists() else None


def test_fixed_camera_capture_and_holdout_not_compensated(tmp_path, scene):
    spec = checks(tmp_path, scene)
    result, report = assess(tmp_path, spec, "pass")
    assert result.returncode == 0, result.stderr
    alignment = report["alignment"]
    assert alignment["status"] == "pass" and report["director_approval"] == "pending"
    assert alignment["capture"]["backend"] == "blender_evaluated_opaque_mesh_bvh_pixel_center"
    hands = alignment["views"]
    assert hands["production"]["parts"]["front"]["art_pixels"] == 88
    assert hands["production"]["parts"]["covered"]["isolated_pixels"] == 4
    assert hands["holdout"]["parts"]["front"]["landmarks"]["tip"]["error_px"] < 0.001
    assert hands["holdout"]["depth_order"]["front-over-back"]["other_pixels"] == 0
    assert (tmp_path / "pass/alignment/holdout/front/overlay-crop.png").is_file()

    holdout = spec["alignment"]["views"]["holdout"]
    tip = holdout["parts"]["front"]["landmarks"]["tip"]
    tip["xy"][0] -= 0.25
    result, report = assess(tmp_path, spec, "fail")
    assert result.returncode == 1 and report, result.stderr
    views = report["alignment"]["views"]
    assert views["production"]["status"] == "pass"
    assert views["holdout"]["status"] == "fail"
    assert views["holdout"]["parts"]["front"]["landmarks"]["tip"]["delta_px"][0] == (
        pytest.approx(0.25, abs=0.001)
    )

    tip["exaggeration"] = dict(
        artwork_sha256=holdout["artwork"]["sha256"],
        approved_by="fixture-director",
        reason="authored subpixel accent",
        delta_px=[0.25, 0],
        tolerance_px=0.01,
    )
    result, report = assess(tmp_path, spec, "exception")
    assert result.returncode == 0, result.stderr
    assert (
        report["alignment"]["views"]["holdout"]["parts"]["front"]["landmarks"]["tip"][
            "standard_status"
        ]
        == "fail"
    )
    tip["exaggeration"]["artwork_sha256"] = "0" * 64
    result, report = assess(tmp_path, spec, "wrong-approval")
    assert result.returncode == 1 and report is None and "different artwork" in result.stderr


def test_occluder_and_rotating_same_eye_are_not_valid_evidence(tmp_path, scene):
    spec = checks(tmp_path, scene)
    alignment = spec["alignment"]
    alignment["landmarks"]["back-tip"] = {"object": "BackPoint"}
    production = alignment["views"]["production"]
    production["parts"]["back"]["landmarks"] = {
        "back-tip": dict(xy=[18.5, 15], max_error_px=0.01),
    }
    result, report = assess(tmp_path, spec, "blocked")
    assert result.returncode == 1 and report, result.stderr
    view = report["alignment"]["views"]["production"]
    point = view["parts"]["back"]["landmarks"]["back-tip"]
    assert point["error_px"] == pytest.approx(0)
    assert point["reason"] == "Different part occludes projected landmark"
    assert point["projection"]["first_hit"]["part_id"] == report["alignment"]["part_ids"]["front"]

    alignment["views"]["holdout"]["camera"] = "SameEye"
    result, report = assess(tmp_path, spec, "same-eye")
    assert result.returncode == 1 and report, result.stderr
    outcome = report["alignment"]
    assert outcome["view_angle_degrees"]["holdout"] == pytest.approx(30)
    assert outcome["camera_baseline_bu"]["holdout"] == pytest.approx(0)
    assert outcome["views"]["holdout"]["camera_reason"] == (
        "Required perspective view has no independent camera center"
    )
    alignment["views"]["holdout"]["camera"] = "Holdout"
    del production["parts"]["back"]["landmarks"]
    order = production["order"]["front-over-back"]
    order["front"], order["back"] = order["back"], order["front"]
    result, report = assess(tmp_path, spec, "reversed-order")
    assert result.returncode == 1 and report, result.stderr
    report_order = report["alignment"]["views"]["production"]["depth_order"]["front-over-back"]
    assert report_order["overlap_support_pixels"] == report_order["back_pixels"] == 64
    assert report_order["status"] == "fail"


def take(root, name):
    path = root / name
    (path / "frames").mkdir(parents=True)
    rows = []
    for frame in range(7, 10):
        image = path / "frames" / f"frame-{frame:06d}.png"
        Image.new("RGBA", (32, 32), (50 + frame, 40, 30, 255)).save(image)
        rows.append(dict(frame=frame, sha256=sha256(image)))
    json_file(
        path / "report.json",
        dict(
            character="fixture",
            fps=24,
            start=7,
            endExclusive=10,
            frames=rows,
        ),
    )
    return path


def test_phase_mapping_pins_candidate_and_reference(tmp_path, scene):
    spec = checks(tmp_path, scene, motion=0.125)
    spec["alignment"]["time"] = "phase"
    # No duplicate artwork comparison plan is needed. The same phase function picks 8.
    spec["phases"] = [dict(name="entry", artwork=7, previous=7, current=8)]
    previous, current = [take(tmp_path, name) for name in ("previous", "current")]
    result, report = assess(tmp_path, spec, "matched", takes=(current, "--reference", previous))
    assert result.returncode == 0, result.stderr
    assert report["alignment"]["phase"]["frames"] == {"artwork": 7, "current": 8, "previous": 7}
    assert report["alignment"]["capture"]["frame"] == 8
    assert report["phase_artwork"] == []
    spec["phases"][0]["current"] = 7
    result, report = assess(tmp_path, spec, "wrong-frame", takes=(current, "--reference", previous))
    assert result.returncode == 1, result.stderr
    assert report["alignment"]["capture"]["frame"] == 7
    assert report["alignment"]["status"] == "fail"
    spec["alignment"]["source"]["sha256"] = "f" * 64
    result, report = assess(tmp_path, spec, "wrong-pin", takes=(current, "--reference", previous))
    assert result.returncode == 1 and report is None and "pin mismatch" in result.stderr


def test_full_frame_gate_exposes_roi_outside_and_top_cut(tmp_path):
    art = np.zeros((32, 32), dtype=bool)
    art[10:20, 10:20] = True
    candidate = art.copy()
    candidate[0:4, 15:20] = True
    spec = cut_alignment.Part.model_validate(
        dict(
            mask={"path": "reference.png", "sha256": "0" * 64},
            roi=[9, 9, 12, 12],
            limits=dict(
                min_iou=0.5,
                max_boundary_p95_px=30,
                max_boundary_px=30,
                max_excess_fraction=1,
                max_missing_fraction=1,
            ),
        )
    )
    assert np.array_equal(art[9:21, 9:21], candidate[9:21, 9:21])
    row = cut_alignment._geometry(art, candidate, spec, 20)
    assert row["status"] == "fail"
    assert row["iou"] == pytest.approx(100 / 120)
    assert row["outside_roi"]["candidate"] == 20
    assert row["clipped"]["candidate"] == ["top"]
    assert not row["gates"]["frame_edges"] and not row["gates"]["roi"]
    preview = cut_alignment._preview(tmp_path / "part", art, candidate)
    assert preview["crop"][1] == 0
    with Image.open(tmp_path / "part.png") as image:
        assert image.getpixel((15, 0)) == (60, 220, 240)
