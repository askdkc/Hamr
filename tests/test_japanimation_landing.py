"""Exercise the world → locked hybrid → cut comparison handoff."""

import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from test_cut_report import check, take
from test_japanimation_hybrid import args, fixture, write
from test_japanimation_world import run, shot

from astrally.direct import hybrid, landing
from astrally.movie.project import read_json, sha256


def impact():
    spec = shot()
    spec.update(start=10, endExclusive=18, fps=24)
    spec["characters"]["lead"].update(cadence={}, accents=[])
    spec["contacts"][0].update(landing="left", start=11, endExclusive=14)
    spec["nodes"]["foot_root"] = dict(position=[0.15, 0, 0])
    spec["nodes"]["toe"]["parent"] = "foot_root"
    spec["nodes"]["floor"]["position"][0] = 0.15
    return spec


def test_off_grid_landing_is_not_delayed_or_repeated(tmp_path):
    spec = impact()
    a = run(tmp_path, spec, "slow", "--native", 60)
    spec["camera"]["position"][0] = 0.2
    b = run(tmp_path, spec, "fast", "--native", 120)
    assert (
        a["landings"]
        == b["landings"]
        == dict(
            left=dict(
                character="lead",
                joint="toe",
                target="floor",
                frame=55,
                fps=120,
                position_m=[0.15, -0.2, 0.0],
            )
        )
    )
    events = a["landings"]
    water = landing.Water(landings=["left"], mask="water", sound="sample")
    assert not landing.active(events, 27, 60, water)
    assert landing.active(events, 28, 60, water)["left"]["age_s"] == 1 / 120
    assert landing.active(events, 28, 60, water) == landing.active(events, 56, 120, water)
    assert not landing.active(events, 80, 60, water)
    sound(tmp_path)
    for fps in (60, 120):
        audio = landing.stem(
            tmp_path / "tap.wav",
            tmp_path / f"{fps}.wav",
            events,
            25 * fps // 60,
            45 * fps // 60,
            fps,
        )
        assert audio["onsets"] == dict(left=2000)
    assert sha256(tmp_path / "60.wav") == sha256(tmp_path / "120.wav")


def sound(root):
    with wave.open(str(root / "tap.wav"), "wb") as audio:
        audio.setparams((1, 2, 48000, 0, "NONE", ""))
        audio.writeframes(np.array([1200, -800, 400], dtype="<i2").tobytes())


def test_duplicate_landing_is_rejected(tmp_path):
    spec = impact()
    spec["contacts"].append(dict(spec["contacts"][0], start=15, endExclusive=16))
    with pytest.raises(ValueError, match="unique landing"):
        run(tmp_path, spec)
    assert not (tmp_path / "take").exists()


def setup_water(root):
    recipe = fixture(root)
    scene = impact()
    scene.update(endExclusive=13, events={}, size=[240, 160])
    scene["contacts"][0].update(endExclusive=13)
    scene["nodes"]["body"]["position"][0] = -0.3
    scene["nodes"]["head"]["yaw"] = 0
    scene["camera"].update(name="Camera", position=[0, 0.35, 1.5], target=[0, -0.2, 0])
    scene["characters"]["lead"]["cadence"] = {"10": 2}
    stage = run(root, scene, "stage")
    from astrally.direct import rife

    rife.command(
        args(
            "inbetween",
            root / "keys",
            root / "timed",
            "--fps",
            24,
            "--timing",
            root / "stage/lead-timing.json",
        )
    )
    data = read_json(recipe)
    data.update(
        world="stage",
        inputs="inputs.json",
        water=dict(landings=["left"], mask="water", sound="tap.wav"),
    )
    data["characters"]["lead"].update(take="timed", pixels_per_unit=160, matte="visible")
    write(recipe, data)
    sound(root)
    (root / "visible").mkdir()
    (root / "water").mkdir()
    plates = root / "plates"
    layout = read_json(plates / "layout.json")
    layout["size"] = scene["size"]
    for i, (row, ref) in enumerate(zip(layout["frames"], stage["frames"], strict=True)):
        name = f"frame-{i + 10:06d}.png"
        mask = Image.new("RGB", (240, 160), "white")
        mask.paste("black", (0, 0, 10 + i, 160))
        mask.save(root / "visible" / name)
        mask.save(root / "water" / name)
        plate = np.zeros((160, 240, 3), dtype=np.uint8)
        plate[::2, :, 1] = 160
        Image.fromarray(plate).save(plates / name)
        np.save((plates / name).with_suffix(".npy"), np.full((160, 240), 9, dtype=np.float32))
        row.update(
            beauty=sha256(plates / name),
            depth=sha256((plates / name).with_suffix(".npy")),
            proxies=dict(lead=ref["characters"]["lead"]["proxy"]),
        )
    write(plates / "layout.json", layout)
    return recipe


def test_water_and_foley_on_held_cel(tmp_path):
    recipe = setup_water(tmp_path)
    pin = hybrid.command(args("hybrid", recipe, "--lock-inputs"))
    assert pin["frames"] == 3
    out = tmp_path / "comp"
    result = hybrid.command(args("hybrid", recipe, out))
    report = read_json(Path(result["report"]))
    assert report["inputs_sha256"] == pin["sha256"]
    before, hit, after = report["frames"]
    assert not before["water"]
    assert hit["sources"]["lead"]["kind"] == "hold"
    assert hit["water"]["left"]["age_s"] == 0
    assert after["water"]["left"]["radius_m"] == pytest.approx(0.72 / 24)
    with wave.open(str(out / "steps.wav")) as audio:
        pcm = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
    assert len(pcm) == 6000 and np.flatnonzero(pcm).tolist() == [2000, 2001, 2002]
    a, b, c = (np.array(Image.open(out / f"frames/frame-{i:06d}.png")) for i in range(10, 13))
    assert not a[:, 120:, 0].any()
    assert b[:, 120:, 0].max() >= 40
    assert (c == [207, 235, 248]).all(axis=2).any()
    # On the striped plate, a displaced reflection changes green by more than the crest.
    assert ((c[:, 120:, 1].astype(int) - a[:, 120:, 1] > 100) & (c[:, 120:, 0] < 100)).any()
    assert hybrid.command(args("hybrid", recipe, tmp_path / "next", "--reuse", out))["reused"] == 3


@pytest.mark.parametrize(
    "fault", ["visible", "water", "cel", "depth", "plate", "sound", "world", "layout"]
)
def test_reject_stale_inputs_before_render_or_cache(tmp_path, monkeypatch, fault):
    recipe = setup_water(tmp_path)
    hybrid.command(args("hybrid", recipe, "--lock-inputs"))
    with pytest.raises(FileExistsError):
        hybrid.command(args("hybrid", recipe, "--lock-inputs"))
    if fault in ("visible", "water"):
        folder = tmp_path / fault
        (folder / "frame-000012.png").write_bytes((folder / "frame-000011.png").read_bytes())
    elif fault in ("world", "layout"):
        path = tmp_path / ("stage/report.json" if fault == "world" else "plates/layout.json")
        data = read_json(path)
        if fault == "world":
            data["landings"]["left"]["frame"] += 1
        else:
            data["scene_sha256"] = "0" * 64
        write(path, data)
    elif fault == "sound":
        (tmp_path / "tap.wav").write_bytes(b"changed")
    else:
        folder = "timed/frames" if fault == "cel" else "plates"
        ext = "npy" if fault == "depth" else "png"
        (tmp_path / folder / f"frame-000012.{ext}").write_bytes(b"bad")
    for name in ("_render", "_reuse"):
        monkeypatch.setattr(hybrid, name, lambda *a: pytest.fail("started composite"))
    with pytest.raises(ValueError, match="Stale|Changed"):
        hybrid.command(args("hybrid", recipe, tmp_path / "bad"))
    assert not (tmp_path / "bad").exists()


def test_part_comparisons_keep_fixed_time_and_resolve_landing(tmp_path):
    current, prev = (take(tmp_path, n, 20) for n in ("current", "previous"))
    for folder, tick in [(prev, 55), (current, 50)]:
        path = folder / "report.json"
        write(
            path,
            dict(
                read_json(path),
                landings=dict(left=dict(frame=tick, fps=120, character="lead", joint="toe")),
            ),
        )
    (tmp_path / "art.png").write_bytes((current / "frames/frame-000010.png").read_bytes())
    parts = {
        k: dict(roi=roi)
        for k, roi in (
            ("face", [0, 0, 18, 40]),
            ("sleeve", [18, 0, 6, 40]),
            ("hand", [24, 0, 20, 40]),
        )
    }
    plan = dict(
        cut="step",
        fps=24,
        start=10,
        endExclusive=12,
        artwork=[dict(artwork="art.png", frame=11, parts=parts)],
        phases=[dict(name="left", artwork=11)],
    )
    result = check(tmp_path, plan, current, "--reference", prev)
    fixed, phase = result["artwork"][0], result["phase_artwork"][0]
    assert fixed["inputs"]["current"]["frame"] == 11
    assert phase["phase"]["frames"] == dict(artwork=11, previous=11, current=10)
    for k in parts:
        assert phase["parts"][k]["comparisons"]["current"]["rgb_mae"] == 0
        assert phase["parts"][k]["crop"] != fixed["parts"][k]["crop"]
    assert fixed["parts"]["hand"]["comparisons"]["current"]["rgb_mae"] > 0
    plan["phases"][0]["name"] = "missing"
    with pytest.raises(ValueError, match="Missing current landing"):
        check(tmp_path, plan, current, "--reference", prev, out="bad")


def test_continuing_contact_does_not_fire_again(tmp_path):
    spec = impact()
    continuation = dict(spec["contacts"][0], start=14, endExclusive=16, landing="again")
    spec["contacts"].append(continuation)
    with pytest.raises(ValueError, match="Continuous"):
        run(tmp_path, spec)
    del continuation["landing"]
    assert list(run(tmp_path, spec)["landings"]) == ["left"]


def test_wet_selection_and_exact_clock(tmp_path):
    water = landing.Water(landings=["a"], mask="mask", sound="sound")
    assert landing.select(water, {"a": {}, "b": {}}) == {"a": {}}
    for ids in (["a", "a"], ["missing"]):
        with pytest.raises(ValueError, match="distinct"):
            landing.select(water.model_copy(update={"landings": ids}), {"a": {}})
    sound(tmp_path)
    with pytest.raises(ValueError, match="exact sample"):
        landing.validate_sound(tmp_path / "tap.wav", 3, 29)


def test_water_calibration_is_checked_before_lock(tmp_path):
    recipe = setup_water(tmp_path)
    path = tmp_path / "plates/layout.json"
    layout = read_json(path)
    stage = read_json(tmp_path / "stage/report.json")
    for plate, row in zip(layout["frames"], stage["frames"], strict=True):
        matrix = np.asarray(row["projection"])[:, [0, 2, 1, 3]]
        matrix[:, 1] *= -1
        plate["calibration"] = dict(
            projection=matrix.tolist(), perspective=True, clip_start=0.01, clip_end=100
        )
    projection = layout["frames"][-1]["calibration"]["projection"]
    projection[0][0] *= -1
    write(path, layout)
    with pytest.raises(ValueError, match="camera calibration"):
        hybrid.command(args("hybrid", recipe, "--lock-inputs"))
    projection[0][0] *= -1
    write(path, layout)
    hybrid.command(args("hybrid", recipe, "--lock-inputs"))


def test_phase_mapping_respects_intervals_and_actor_identity():
    from astrally.direct.cut_art import Phase, match_phases

    report = dict(
        start=10,
        endExclusive=26,
        fps=24,
        landings={"left": dict(character="lead", joint="toe", frame=50, fps=120)},
    )
    both = Path("."), report
    start = Phase(name="left", artwork=10)
    end = Phase(name="turn", artwork=20, current=15, previous=22)
    row = match_phases([start, end], [15], both, both)[15]
    assert row["fraction"] == 0.5 and row["frames"] == dict(artwork=15, current=13, previous=16)
    for invalid in ([end, start], [start, start], [start]):
        with pytest.raises(ValueError):
            match_phases(invalid, [15], both, both)
    for field in ("character", "joint"):
        other = dict(report, landings={"left": {**report["landings"]["left"], field: "other"}})
        with pytest.raises(ValueError, match="Different character or joint"):
            match_phases([start], [10], both, (Path("."), other))


def test_shifted_part_needs_its_own_mask(tmp_path):
    current, prev = (take(tmp_path, n, 20) for n in ("current", "previous"))
    for n in (10, 11):
        with Image.open(current / f"frames/frame-{n:06d}.png") as im:
            im.getchannel("A").save(tmp_path / f"mask{n}.png")
    hand = dict(roi=[0, 0, 60, 48], masks=dict(current="mask11.png"))
    plan = dict(
        cut="gesture",
        fps=24,
        start=10,
        endExclusive=12,
        artwork=[dict(artwork="current/frames/frame-000011.png", frame=11, parts=dict(hand=hand))],
        phases=[dict(name="reach", artwork=11, current=10, previous=11)],
    )
    with pytest.raises(ValueError, match="phase mask"):
        check(tmp_path, plan, current, "--reference", prev)
    hand["phase_masks"] = dict(current="mask10.png")
    result = check(tmp_path, plan, current, "--reference", prev)
    parts = result["phase_artwork"][0]["parts"]
    assert parts["hand"]["comparisons"]["current"]["center_delta_px"] == [-1, 0]


def test_catalog_includes_handoffs():
    from astrally.docs.japanimation import REFERENCES, lookup
    from astrally.docs.production import production_root

    cards, sheets = lookup(production_root() / REFERENCES, ids=["world-first", "puddle", "cel-cg"])
    assert "water.landings" in cards["scenes"]["puddle"]["撮影"]
    assert "--lock-inputs" in cards["scenes"]["cel-cg"]["撮影"]
    assert "phases" in cards["scenes"]["cel-cg"]["再検査"]
    assert "顔・袖・手" in sheets["template"]


@pytest.mark.parametrize("kind", ["light", "shadow", "normals", "high_res"])
def test_locked_auxiliary_pass_rejects_frame_swap_before_reuse(tmp_path, monkeypatch, kind):
    recipe = fixture(tmp_path)
    data = read_json(recipe)
    data["inputs"] = "reviewed.json"
    layer = data["characters"]["lead"]
    layer[kind] = "pass"
    if kind == "high_res":
        layer["max_scale"] = 0.75
    write(recipe, data)
    folder = tmp_path / "pass"
    folder.mkdir()
    for n in range(10, 13):
        image = Image.new("RGB", (12, 8), (n, 100, 180))
        if kind == "high_res":
            image = Image.new("RGBA", (12, 12), (n, 100, 180, 128))
        image.save(folder / f"frame-{n:06d}.png")
    hybrid.command(args("hybrid", recipe, "--lock-inputs"))
    (folder / "frame-000012.png").write_bytes((folder / "frame-000011.png").read_bytes())
    monkeypatch.setattr(hybrid, "_reuse", lambda *a: pytest.fail("started cache lookup"))
    with pytest.raises(ValueError, match="frame 12.*pass/frame-000012"):
        hybrid.command(args("hybrid", recipe, tmp_path / "bad", "--reuse", tmp_path / "absent"))
