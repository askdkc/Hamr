"""Production gates stay separate from technical projection and exact pixel equality."""

import argparse
import json

import numpy as np
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from test_turnaround import _design

from astrally.movie.project import read_json, sha256
from astrally.production import board, fit, quality
from astrally.scripts import compute


def _mask(folder, name, box):
    path = folder / (name + ".png")
    mask = Image.new("L", (96, 96))
    mask.paste(255, box)
    mask.save(path)
    return dict(file=path.name, sha256=sha256(path))


def _fixture(root):
    data = _design(root)
    source = root / "actor.blend"
    source.write_text("one editable revision")
    folder = root / "actor.blend.fit"
    folder.mkdir()
    plan = dict(
        version="astrally.quality-plan/1",
        cameras_sha256="1" * 64,
        lighting="studio",
        display_transform="sRGB",
        panels={},
    )
    obs = dict(
        plan,
        version="astrally.quality-observations/1",
        renderer="test",
        detail="production",
        source_sha256=sha256(source),
        panels={},
    )
    body = (35, 18, 55, 36)
    costume = (35, 40, 55, 60)
    for role, key in data["cast"]["lead"].items():
        metadata = PngInfo()
        metadata.add_text("fixture", key)
        path = folder / f"{key}.png"
        with Image.open(root / path.name) as image:
            image.save(path, pnginfo=metadata)
        if role not in board.TURNAROUND:
            continue
        marks = dict(baseline=[[20, 22], [70, 22]], points={"iris": [40, 30], "chin": [44, 34]})
        plan["panels"][key] = dict(
            body=_mask(root, key + "-body", body),
            costume=_mask(root, key + "-costume", costume),
            face=marks if role != "back" else {"hidden": "Rear view"},
            accessories=dict(baseline=[[30, 42], [55, 42]], points={"pin": [44, 44]}),
            crops={"eye": [36, 24, 44, 32], "pin": [40, 40, 48, 48]},
        )
        obs["panels"][key] = dict(
            mesh_sha256="2" * 64,
            capture_sha256=sha256(path),
            body=_mask(folder, key + "-body", body),
            costume=_mask(folder, key + "-costume", costume),
            face={"iris": [41, 30], "chin": [44, 34]} if role != "back" else {},
            accessories={"pin": [44.5, 44]},
        )
    spec = root / "board.json"
    path = root / "plan.json"
    board.write_once(path, plan)
    data["quality"] = dict(file=path.name, sha256=sha256(path))
    board.write_once(spec, data)
    lock = board.freeze(spec, diagnostic=True)
    obs["board_sha256"] = board.checked(lock).digest
    evidence = folder / "observations.json"
    board.write_once(evidence, obs)
    return lock, source, evidence


def _cli(*args):
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    opts = parser.parse_args(["board", *map(str, args)])
    return opts.func(opts)


def test_exact_pixels_cannot_clear_failed_or_unmeasured_quality(tmp_path, capsys):
    lock, source, evidence = _fixture(tmp_path)
    obs = read_json(evidence)
    row = obs["panels"]["lead-front_left"]
    row["face"] = {"iris": [41.01, 30]}
    row["accessories"]["pin"] = [44.51, 44]
    row["costume"] = _mask(evidence.parent, "small", (35, 40, 53, 60))
    row.pop("body")
    evidence.write_text(json.dumps(obs))
    assert _cli("fit", lock, source, "--device", "cpu") == 1
    result = json.loads(capsys.readouterr().out)
    assert result["exact"] and result["initial_fit"]["passed"]
    q = result["quality"]
    assert not q["passed"] and not q["art_approved"]
    assert set(q["failed"]) == {f"lead-front_left.{k}" for k in ("costume", "face", "accessories")}
    assert set(q["unmeasured"]) == {"lead-front_left.body", "lead-front_left.face"}
    assert q["panels"]["lead-front_left"]["checks"]["face"]["unmeasured"] == ["chin"]
    assert q["panels"]["lead-front"]["status"] == "pass"
    with pytest.raises(ValueError, match="character quality"):
        fit.require_fit(board.checked(lock), tmp_path, source)


def test_gate_replays_bound_evidence(tmp_path, capsys):
    lock, source, evidence = _fixture(tmp_path)
    assert _cli("quality", lock, source, tmp_path / "diagnostic", "--device", "cpu") == 0
    q = json.loads(capsys.readouterr().out)
    assert q == read_json(tmp_path / "diagnostic/quality.json")
    assert q.pop("pixel_checks") == dict(cpu=48, metal=0)
    assert q["passed"] and q["panels"]["lead-back"]["checks"]["face"]["status"] == "hidden"
    assert _cli("fit", lock, source) == 0
    assert json.loads(capsys.readouterr().out)["quality"] == q
    assert fit.require_fit(board.checked(lock), tmp_path, source)["character_fit_sha256"]
    obs = read_json(evidence)
    obs["panels"]["lead-right"]["face"]["iris"] = [40, 30]
    evidence.write_text(json.dumps(obs))
    with pytest.raises(ValueError, match="stale"):
        fit.require_fit(board.checked(lock), tmp_path, source)
    (tmp_path / "lead-right-body.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        board.checked(lock)


def test_local_ssim_veto_and_proxy(tmp_path):
    lock, source, evidence = _fixture(tmp_path)
    obs = read_json(evidence)
    path = evidence.parent / "lead-left.png"
    with Image.open(path) as im:
        im.putpixel((40, 30), (0, 0, 0, 255))
        im.save(path)
    obs["panels"]["lead-left"]["capture_sha256"] = sha256(path)
    obs["detail"] = "proxy"
    evidence.write_text(json.dumps(obs))
    report = quality.review(lock, source, tmp_path / "result")
    assert report["blockers"] == ["proxy_only"]
    checks = report["panels"]["lead-left"]["checks"]
    assert checks["appearance"]["status"] == "pass"
    assert checks["regions"]["failed"] == ["eye"]
    assert not report["passed"]


@pytest.mark.parametrize(
    "field", ["mesh_sha256", "capture_sha256", "source_sha256", "cameras_sha256", "board_sha256"]
)
def test_mixed_or_stale_inputs(tmp_path, field):
    lock, source, evidence = _fixture(tmp_path)
    obs = read_json(evidence)
    (obs if field in obs else obs["panels"]["lead-left"])[field] = "3" * 64
    evidence.write_text(json.dumps(obs))
    with pytest.raises(ValueError):
        quality.review(lock, source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_reject_missing_plan_coverage(tmp_path):
    _fixture(tmp_path)
    spec = read_json(tmp_path / "board.json")
    path = tmp_path / "plan.json"
    plan = read_json(path)
    for ref in plan["panels"].values():
        ref["face"] = {"hidden": "not seen"}
    path.write_text(json.dumps(plan))
    spec["quality"]["sha256"] = sha256(path)
    board.write_once(tmp_path / "new.json", spec)
    with pytest.raises(ValueError, match="no observed face"):
        board.freeze(tmp_path / "new.json")


def test_fallback_and_thresholds(monkeypatch):
    monkeypatch.setattr(compute, "_host", lambda: None)
    with pytest.raises(ValueError, match="Metal unavailable"):
        quality.PixelChecks("metal")
    pixels = quality.PixelChecks("auto")
    ref = np.zeros((257, 259), dtype=np.uint8)
    ref[0, :20] = 128
    got = ref.copy()
    got[0, 0] = 127
    assert pixels.overlap(ref, got)["status"] == "pass"
    got[0, 1] = 127
    assert pixels.overlap(ref, got)["status"] == "fail"
    assert pixels.counts == {"cpu": 2, "metal": 0}


def test_live_metal_quality(tmp_path):
    if not compute.available():
        pytest.skip("requires a live Apple silicon Metal device")
    cpu = quality.PixelChecks("cpu")
    gpu = quality.PixelChecks("metal")
    rng = np.random.default_rng(9)
    for h, w in [(1, 2), (1, 3), (3, 5), (31, 32), (9, 257), (281, 1051), (1080, 1920)]:
        a, b = rng.integers(0, 256, (2, h, w), dtype=np.uint8)
        a.flat[:2] = [127, 128]
        assert cpu.overlap(a, b) == gpu.overlap(a, b)
        a, b = map(Image.fromarray, rng.integers(0, 256, (2, h, w, 4), dtype=np.uint8))
        box = [w // 7, h // 5, w, h]
        assert cpu.appearance(a, b, box) == gpu.appearance(a, b, box)
    assert gpu.counts == {"cpu": 0, "metal": 14}
    lock, source, _ = _fixture(tmp_path)
    report = fit.measure(lock, source, device="metal")
    assert report["quality"]["passed"]
    assert report == fit._report(board.checked(lock), tmp_path, source, device="cpu")


def test_preflight_enforces_pinned_binary_target(tmp_path):
    from astrally.production.preflight import preflight

    lock, source, _ = _fixture(tmp_path)
    views = {f"lead-{key}": dict(azimuth=value) for key, value in board.TURNAROUND.items()}
    setup = tmp_path / "cameras.json"
    board.write_once(
        setup, dict(version="astrally.reconstruct/1", subjects=dict(lead=dict(views=views)))
    )
    report = preflight(lock, setup, tmp_path / "preflight")
    assert len(report["pairs"]) == 8 and not report["unmeasured"]
    assert {(r["metric"], r["target"]) for r in report["pairs"]} == {
        ("coverage", 0.9),
        ("binary", 0.95),
    }
    with pytest.raises(ValueError, match="replace"):
        quality.review(lock, source, tmp_path / "bad", diagnostic=tmp_path / "plan.json")


def test_unpinned_quality_stays_diagnostic(tmp_path):
    data = _design(tmp_path)
    spec = tmp_path / "board.json"
    board.write_once(spec, data)
    lock = board.freeze(spec, diagnostic=True)
    assert "quality" not in read_json(lock)["board"]
    source = tmp_path / "actor.json"
    source.write_text("{}")
    result = quality.review(lock, source, tmp_path / "diagnostic")
    assert not result["passed"] and len(result["unmeasured"]) == 8
    assert result["blockers"] == ["unlocked_quality_plan", "missing_observations"]


def test_earlier_panel_change_aborts_review(tmp_path, monkeypatch):
    lock, source, evidence = _fixture(tmp_path)
    original = quality._measure_view

    def change(*args):
        result = original(*args)
        (evidence.parent / "lead-front.png").write_bytes(b"changed")
        return result

    monkeypatch.setattr(quality, "_measure_view", change)
    with pytest.raises(ValueError, match="stale"):
        quality.review(lock, source, tmp_path / "review")
    assert not (tmp_path / "review").exists()
