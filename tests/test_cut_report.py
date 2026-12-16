"""Cut checks use absolute edit frames, independently of media in-points."""

import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from test_japanimation_hybrid import args, write

from astrally.direct import cut_report
from astrally.movie.project import read_json, sha256


def check(root, plan, *options, out="review"):
    write(root / "checks.json", plan)
    result = cut_report.command(
        args("cut-report", *options, "--checks", root / "checks.json", "--out", root / out)
    )
    assert result == read_json(root / out / "report.json")
    assert result["review"] == result["director_approval"] == "pending"
    return result


def video(root, *frames):
    cv = pytest.importorskip("cv2")
    file = root / "track.avi"
    writer = cv.VideoWriter(str(file), cv.VideoWriter_fourcc(*"FFV1"), 60, (768, 432))
    if not writer.isOpened():
        pytest.skip("FFV1 encoder unavailable")
    try:
        for frame in frames:
            writer.write(cv.cvtColor(frame, cv.COLOR_GRAY2BGR))
    finally:
        writer.release()
    return dict(file=file.name, sha256=sha256(file), expected="right")


def test_track_clock_direction_exclusions_and_unknown(tmp_path):
    base = np.random.default_rng(1).integers(0, 256, (432, 768), dtype=np.uint8)
    flat = np.zeros_like(base)
    track = video(tmp_path, flat, base, np.roll(base, 14, 1), base, base, flat, flat)
    track.update(source_start=1, mirrored=True)
    skip = [dict(start=12, endExclusive=13, reason="cutaway")]
    plan = dict(
        cut="C11",
        fps=60,
        start=10,
        endExclusive=16,
        pan=dict(near=track, far=dict(track, exclude=skip)),
    )
    pan = check(tmp_path, plan)["pan"]
    assert pan["near"]["summary"] == dict(
        pairs=5,
        excluded=0,
        left=1,
        right=1,
        zero=1,
        unknown=2,
        median_dx_px=0,
        mismatched_frames=[12, 13],
        status="fail",
        min_matches=0,
    )
    assert [r["dx_px"] for r in pan["near"]["data"]] == [14, -14, 0, None, None]
    assert [r["frame"] for r in pan["far"]["data"]] == list(range(11, 16))
    assert pan["far"]["summary"]["excluded"] == 2
    assert pan["far"]["summary"]["status"] == "unknown"
    assert pan["far"]["data"][-1]["right_fraction"] is None
    assert pan["near"]["mirrored"] is True


def test_track_validates_clip_and_clock(tmp_path):
    base = np.random.default_rng(2).integers(0, 256, (432, 768), dtype=np.uint8)
    track = video(tmp_path, base, np.roll(base, -12, 1))
    track.update(expected="left", roi=[0, 0, 384, 216])
    plan = dict(cut="run", fps=60, start=0, endExclusive=2, pan=dict(bg=track))
    for change, error in [
        (dict(fps=24), "fps"),
        (dict(endExclusive=3), "Missing frame"),
        (dict(pan=dict(bg=dict(track, sha256="0" * 64))), "Changed background"),
        (dict(pan=dict(bg=dict(track, roi=[400, 0, 400, 200]))), "ROI"),
    ]:
        with pytest.raises(ValueError, match=error):
            check(tmp_path, {**plan, **change})
        assert not (tmp_path / "review").exists()
    summary = check(tmp_path, plan)["pan"]["bg"]["summary"]
    assert summary["status"] == "pass" and summary["median_dx_px"] == -12


def test_repeating_patterns_are_not_evidence(tmp_path):
    stripes = np.tile(np.arange(768) % 4 * 70, (432, 1)).astype(np.uint8)
    track = video(tmp_path, stripes, np.roll(stripes, 1, 1))
    plan = dict(cut="run", fps=60, start=0, endExclusive=2, pan=dict(bg=track))
    summary = check(tmp_path, plan)["pan"]["bg"]["summary"]
    assert summary["status"] == "unknown" and summary["median_dx_px"] is None


def cel(width, x=10):
    img = Image.new("RGBA", (100, 64))
    img.paste((220, 50, 70, 255), (x, 20, x + width, 30))
    return img


def take(root, name, width):
    folder = root / name
    (folder / "frames").mkdir(parents=True)
    rows = []
    for i in [10, 11]:
        path = folder / "frames" / f"frame-{i:06d}.png"
        cel(width, i).save(path)
        rows.append(dict(frame=i, sha256=sha256(path), sources=dict(car="body")))
    write(folder / "report.json", dict(start=10, endExclusive=12, fps=24, frames=rows))
    return folder


def test_layout_does_not_hide_scale_or_position(tmp_path):
    cel(20).save(tmp_path / "art.png")
    previous = take(tmp_path, "previous", 32)
    current = take(tmp_path, "current", 20)
    car = dict(roi=[0, 0, 60, 48], width_range=[19, 21], layer="car/body")
    key = dict(frame=11, artwork="art.png", parts=dict(car=car))
    plan = dict(cut="C01", start=10, endExclusive=12, fps=24, artwork=[key])
    result = check(tmp_path, plan, current, "--reference", previous)
    assert result["rgb_mae"] > 0 and result["frames"] == 2
    frame = result["artwork"][0]
    assert frame["seconds"] == 11 / 24 and frame["inputs"]["current"]["sources"]["car"] == "body"
    assert (tmp_path / "review" / frame["layout"]).is_file()
    part = frame["parts"]["car"]
    assert part["bounds"]["previous"] == [11, 20, 32, 10]
    old = part["comparisons"]["previous"]
    new = part["comparisons"]["current"]
    assert old["width_ratio"] == 1.6 and old["width_status"] == "fail"
    assert new["width_status"] == "pass" and new["center_delta_px"] == [1, 0]
    assert old["silhouette_iou"] < new["silhouette_iou"] < 1
    for view in ("aligned", "fixed"):
        with Image.open(tmp_path / "review" / new[view]) as im:
            assert (im.getchannel(0).tobytes() == im.getchannel(1).tobytes()) == (view == "aligned")
    assert "_focus" in frame["parts"]
    with pytest.raises(ValueError, match="new evidence"):
        check(tmp_path, plan, current, "--reference", previous)
    with pytest.raises(ValueError, match="clock"):
        check(tmp_path, dict(plan, fps=25), current, "--reference", previous, out="bad")
    with pytest.raises(ValueError, match="override"):
        check(
            tmp_path,
            dict(plan, artwork=[dict(key, current="art.png")]),
            current,
            "--reference",
            previous,
            out="bad",
        )
    assert not (tmp_path / "bad").exists()


def test_measure_native_masks_before_resampling(tmp_path):
    cel(20).convert("RGB").save(tmp_path / "art.png")
    large = Image.new("L", (200, 128))
    large.paste(255, (20, 40, 61, 60))
    large.save(tmp_path / "mask.png")
    large.convert("RGB").save(tmp_path / "current.png")
    part = dict(roi=[0, 0, 100, 64], masks=dict(current="mask.png"), width_range=[20, 21])
    key = dict(
        frame=0, artwork="art.png", previous="art.png", current="current.png", parts=dict(car=part)
    )
    plan = dict(cut="C01", start=0, endExclusive=1, fps=24, artwork=[key])
    result = check(tmp_path, plan)["artwork"][0]["parts"]["car"]
    assert result["bounds"]["current"] == [10, 20, 20.5, 10]
    assert result["bounds"]["artwork"] is None
    assert result["comparisons"]["previous"]["width_status"] == "unknown"
    assert result["comparisons"]["current"]["width_ratio"] is None
    assert result["comparisons"]["current"]["width_status"] == "pass"


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg")
def test_sync_requires_every_frame(tmp_path):
    cel(20).save(tmp_path / "art.png")
    keys = [dict(frame=i, artwork="art.png") for i in [11, 10]]
    plan = dict(cut="C01", start=10, endExclusive=12, fps=24, artwork=keys, playback=True)
    inputs = take(tmp_path, "current", 20), "--reference", take(tmp_path, "previous", 32)
    with pytest.raises(ValueError, match="every frame"):
        check(tmp_path, dict(plan, artwork=keys[:1]), *inputs)
    result = check(tmp_path, plan, *inputs)
    movie = result["playback"]
    assert movie["fps"] == 24 and movie["frames"] == movie["unique_frames"] == 2
    assert movie["sha256"] == sha256(tmp_path / "review" / movie["file"])


def test_cross_cut_asset_revision_and_state(tmp_path):
    def pin(name):
        path = tmp_path / name
        path.write_text(name)
        return dict(file=name, sha256=sha256(path))

    body, damaged, axle, old = map(pin, ("body", "damaged", "axle", "old"))
    parts = dict(
        body=dict(body, variants=dict(broken=dict(damaged, parent=body["sha256"]))), axle=axle
    )
    cache = dict(pin("cache"), inputs=dict(axle=old["sha256"]))
    last = dict(parts=dict(body=dict(damaged, state="broken"), axle=old), caches=[cache])
    cuts = dict(C01=dict(parts=dict(body=body, axle=axle)), C15=last)
    registry = dict(assets=dict(car=dict(parts=parts, cuts=cuts)))
    write(tmp_path / "assets.json", registry)
    plan = dict(cut="C01", start=0, endExclusive=1, fps=24, assets="assets.json")
    audit = check(tmp_path, plan)["assets"]
    assert audit["status"] == "fail"
    assert [f["error"] for f in audit["findings"]] == ["wrong_revision", "stale_cache"]
    assert all(f["cut"] == "C15" for f in audit["findings"])
    assert audit["findings"][0]["part"] == "axle"
    assert audit["dependencies"]["car"]["axle"]["uses"][1]["caches"] == ["cache"]
    last["parts"]["axle"] = axle
    cache["inputs"]["axle"] = axle["sha256"]
    write(tmp_path / "assets.json", registry)
    assert check(tmp_path, plan, out="fixed")["assets"]["status"] == "pass"
    parts["body"]["variants"]["broken"]["parent"] = old["sha256"]
    write(tmp_path / "assets.json", registry)
    assert check(tmp_path, plan, out="stale")["assets"]["findings"][0]["error"] == "invalid_state"


@pytest.mark.skipif("LAST_CAR_FILM" not in os.environ, reason="local production tracks")
def test_last_car_pan(tmp_path):
    root = Path(os.environ["LAST_CAR_FILM"])
    reference = json.loads((root / "Japanimation-Notes/pan_check.json").read_text())
    pan = {
        s["file"]: dict(
            file=str(root / s["file"]),
            sha256=s["sha256"],
            expected="right",
            source_start=s["source_start"],
        )
        for s in reference["sources"]
    }
    result = check(tmp_path, dict(cut="C11", start=1935, endExclusive=2040, fps=60, pan=pan))
    for src, status in zip(reference["sources"], ["fail", "pass"], strict=True):
        track = result["pan"][src["file"]]
        assert track["summary"]["status"] == status
        assert track["summary"].items() >= src["summary"].items()
        for actual, expected in zip(track["data"], src["data"], strict=True):
            assert actual.items() >= expected.items()


def test_clipped_width_is_not_a_pass(tmp_path):
    cel(32).save(tmp_path / "art.png")
    # A 20px crop of the 32px silhouette cannot prove a 20px body width.
    car = dict(roi=[0, 0, 30, 50], width_range=[19, 21])
    key = dict(
        frame=0, artwork="art.png", previous="art.png", current="art.png", parts=dict(car=car)
    )
    plan = dict(cut="C01", start=0, endExclusive=1, fps=24, artwork=[key])
    frame = check(tmp_path, plan)["artwork"][0]
    assert frame["parts"]["car"]["comparisons"]["current"]["width_status"] == "unknown"
    assert "_focus" not in frame["parts"]


@pytest.mark.skipif("LAST_CAR_FILM" not in os.environ, reason="local production layers")
def test_last_car_layout(tmp_path):
    import subprocess

    root = Path(os.environ["LAST_CAR_FILM"]) / "Monsoon"
    for source, filters, name in [
        ("LastCar-Monsoon-EN-JP-60.mp4", "", "current.png"),
        ("tracks/01-Car.mov", ",alphaextract,format=gray", "mask.png"),
    ]:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(root / source),
                "-vf",
                r"select=eq(n\,167)" + filters,
                "-frames:v",
                "1",
                str(tmp_path / name),
            ],
            check=True,
            timeout=60,
        )
    car = dict(roi=[390, 157, 192, 80], threshold=110, masks=dict(current="mask.png"))
    key = dict(
        frame=167,
        artwork=str(root / "art/Key.png"),
        previous=str(root / "art/Review.png"),
        current="current.png",
        parts=dict(car=car),
    )
    plan = dict(cut="C01", start=0, endExclusive=180, fps=60, artwork=[key])
    result = check(tmp_path, plan)["artwork"][0]["parts"]["car"]
    assert round(result["bounds"]["current"][2], 2) == 55.17
    assert result["bounds"]["artwork"] is result["bounds"]["previous"] is None


def test_blocking_art_coverage_proportions_and_relative_motion(tmp_path):
    from test_japanimation_world import run, shot

    scene = shot()
    scene["nodes"]["far"] = dict(position=[0, 0, -1])
    run(tmp_path, scene)
    path = tmp_path / "take/report.json"
    view = dict(yaw=0, pitch=0, radius=15)
    plan = dict(
        cut="turn",
        fps=60,
        start=10,
        endExclusive=17,
        blocking=dict(
            report="take/report.json",
            sha256=sha256(path),
            tracks=dict(
                head=dict(views=dict(front=view), direction="right", min_scale=1),
                far=dict(direction="still"),
                body=dict(views=dict(front=view)),
            ),
            near_to_far=["head", "far"],
            most_to_least_travel=["head", "far"],
            pairs=dict(face=dict(root="head", tip="nose", reference_m=0.05, min_motion_m=0.001)),
        ),
    )
    result = check(tmp_path, plan)["blocking"]
    head = result["tracks"]["head"]
    assert head["missing_views"][-1] == 16 and 10 not in head["missing_views"]
    assert result["tracks"]["body"]["missing_views"] == []
    assert head["samples"][-1]["yaw"] < -90
    assert head["direction_matches"] and head["scale_matches"]
    assert head["dx_px"] == pytest.approx(6.4)
    assert not result["depth_order_errors"] and result["travel_order_matches"]
    nose = result["pairs"]["face"]
    assert nose["outside_reference"] == [] and nose["below_motion_target"]
    assert nose["samples"][-1]["projected_px"] > nose["samples"][0]["projected_px"]
    path.write_text("{}")
    with pytest.raises(ValueError, match="Changed blocking"):
        check(tmp_path, plan, out="bad")


def test_protected_mask_crossing_between_midpoints(tmp_path):
    for layer in ("eyes", "glare"):
        folder = tmp_path / layer
        folder.mkdir()
        for i in range(40):
            mask = Image.new("L", (64, 32))
            if layer == "eyes" and i != 9:
                mask.paste(255, (10, 10, 20, 20))
            elif layer == "glare" and i == 35:
                mask.paste(80, (15, 0, 28, 32))
            mask.save(folder / f"frame-{i:06d}.png")
    check_spec = dict(protected="eyes", foreground="glare", kind="lens")
    plan = dict(cut="turn", fps=60, start=0, endExclusive=40, occlusion=dict(lead=check_spec))
    result = check(tmp_path, plan)["occlusion"]["regions"]["lead"]
    assert result["hits"] == [dict(frame=35, pixels=50, fraction=0.5, bounds=[15, 10, 20, 20])]
    assert result["absent"] == [9]
    Image.new("L", (32, 16)).save(tmp_path / "eyes/frame-000000.png")
    with pytest.raises(ValueError, match="Unregistered"):
        check(tmp_path, plan, out="bad")
