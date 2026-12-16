"""Frame-addressable 3D state, contact, projection and exposure checks."""

import argparse
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.direct import cli, world
from astrally.docs.japanimation import plan, search
from astrally.docs.production import production_root
from astrally.movie.project import read_json, sha256
from astrally.surface import groom_ir, hair_cloth


def shot():
    def track(a, b):
        return [dict(frame=10, value=a), dict(frame=16, value=b)]

    return dict(
        intent="振り向く",
        fps=60,
        start=10,
        endExclusive=17,
        size=[160, 100],
        nodes=dict(
            head=dict(parent="body", position=[0, 0.1, 0], yaw=track(0, 90)),
            body=dict(position=[track(0, 0.04), 0, 0]),
            nose=dict(parent="head", position=[0, 0, 0.05]),
            toe=dict(position=[0, -0.2, 0]),
            floor=dict(position=[0, -0.2, 0]),
        ),
        camera=dict(name="cam", position=[0, 0, 1], target=[0, 0, 0], lens_mm=36),
        characters=dict(
            lead=dict(
                anchor="body",
                joints=["body", "head", "nose", "toe"],
                cadence={"10": 3, "13": 2, "15": 1},
                accents=[
                    dict(joint="nose", start=13, endExclusive=15, offset_px=[3, 2], reason="極")
                ],
            )
        ),
        contacts=[dict(joint="toe", target="floor", start=10, endExclusive=16, tolerance_m=0.001)],
        events={"13": "turn"},
    )


def run(root: Path, data, name="take", *extra):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    src = root / "world.json"
    src.write_text(json.dumps(data))
    args = parser.parse_args(["direct", "world", str(src), str(root / name), *map(str, extra)])
    return read_json(Path(world.command(args)["report"]))


def test_physical_clock_is_independent_of_cadence_and_accents(tmp_path):
    data = shot()
    report = run(tmp_path, data, "take", "--guides")
    rows = report["frames"]
    assert report["review"] == "pending" and rows[3]["event"] == "turn"
    lead = [r["characters"]["lead"] for r in rows]
    assert [v["exposure"] for v in lead] == [10, 10, 10, 13, 13, 15, 16]
    assert read_json(tmp_path / "take/lead-timing.json") == {"10": [3], "13": [2], "15": [1]}
    assert lead[0]["joints"]["head"] == pytest.approx([80, 34, 1])
    assert lead[-1]["joints"]["nose"] == pytest.approx([94.4, 34, 1])
    assert lead[3]["drawing_px"]["nose"] == pytest.approx(
        np.array(lead[3]["joints"]["nose"][:2]) + [3, 2]
    )
    assert lead[5]["drawing_px"]["nose"] == lead[5]["joints"]["nose"][:2]
    for i, ref in enumerate(lead):
        exposed = lead[ref["exposure"] - 10]
        assert ref["proxy"]["x"] + ref["registration_px"][0] == pytest.approx(exposed["proxy"]["x"])
        path = tmp_path / f"take/guides/frame-{i + 10:06d}.png"
        assert sha256(path) == rows[i]["guide_sha256"]
        with Image.open(path) as guide:
            assert guide.mode == "RGBA" and guide.getpixel((round(ref["proxy"]["x"]), 34))[3]
    assert len(set(r["proxy"]["x"] for r in lead)) == 7
    data["characters"]["lead"].update(cadence={}, accents=[])
    clean = run(tmp_path, data, "clean")
    assert [r["nodes"] for r in rows] == [r["nodes"] for r in clean["frames"]]
    with pytest.raises(FileExistsError):
        run(tmp_path, data)


def test_moving_attachments_and_camera_only_reuse(tmp_path, monkeypatch):
    data = shot()
    actor = data["characters"]["lead"]
    actor["surface"] = dict(
        head="head", body="body", groom="hair", cloth="panel", substeps=2, iterations=2
    )
    packet = groom_ir.generate(groom_ir.normalize_profile({"guide_points": 4}), 1, 2, 3)
    groom_ir.write_packet(tmp_path / "hair", packet)
    packet = groom_ir.read_packet(tmp_path / "hair")
    panel = dict(
        version="astrally.contact-cloth/1",
        pins=[1, 0],
        triangles=[[0, 1, 2]],
        vertices_m=[[-0.05, 0, -0.1], [0.05, 0, -0.1], [0, -0.1, -0.1]],
    )
    (tmp_path / "panel").write_text(json.dumps(panel))
    first = run(tmp_path, data, "a", "--guides")
    info = first["characters"]["lead"]["surface"]
    assert info["guide_ids"] == packet.sim_ids.tolist() and info["device"] == "CPU"
    state = np.load(tmp_path / "a/lead-state.npy")
    for points, row in zip(state, first["frames"], strict=True):
        head = np.array(row["nodes"]["head"])
        pins = packet.sim_guides[:, :2, :3].reshape(-1, 3)
        np.testing.assert_allclose(
            points[:8].reshape(2, 4, 3)[:, :2].reshape(-1, 3), pins @ head[:, :3].T + head[:, 3]
        )
        np.testing.assert_allclose(
            points[8:10], np.array(panel["vertices_m"][:2]) + np.array(row["nodes"]["body"])[:, 3]
        )
    assert np.linalg.norm(state[0, 3] - state[-1, 3]) > 0.001
    data["camera"]["position"][0] = 0.3
    with monkeypatch.context() as m:
        m.setattr(hair_cloth, "simulate", lambda *a, **kw: pytest.fail("unexpected solve"))
        cached = run(tmp_path, data, "b", "--reuse", tmp_path / "a")
    full = run(tmp_path, data, "c")
    assert cached["reused"] == ["lead"] and full["reused"] == []
    assert cached["frames"] == full["frames"]
    for kind in ("state", "screen"):
        assert sha256(tmp_path / f"b/lead-{kind}.npy") == sha256(tmp_path / f"c/lead-{kind}.npy")
    assert info["state_sha256"] == sha256(tmp_path / "b/lead-state.npy")
    assert info["screen_sha256"] != sha256(tmp_path / "b/lead-screen.npy")
    (tmp_path / "a/lead-state.npy").write_bytes(b"bad cache")
    assert not run(tmp_path, data, "d", "--reuse", tmp_path / "a")["reused"]
    data["nodes"]["head"]["yaw"] = 0
    assert not run(tmp_path, data, "e", "--reuse", tmp_path / "b")["reused"]
    data["wind"] = [1, 0, 0]
    assert not run(tmp_path, data, "f", "--reuse", tmp_path / "e")["reused"]


@pytest.mark.parametrize(
    "fault", ["foot", "cycle", "order", "camera", "cadence", "contact", "cast"]
)
def test_invalid_stage_never_publishes(tmp_path, fault):
    data = shot()
    nodes = data["nodes"]
    if fault == "foot":
        nodes["toe"]["position"][0] = 0.01
    elif fault == "cycle":
        nodes["body"]["parent"] = "head"
    elif fault == "order":
        nodes["head"]["yaw"].reverse()
    elif fault == "camera":
        data["camera"]["position"] = [0, 0, 0]
    elif fault == "cadence":
        data["characters"]["lead"]["cadence"] = {"11": 1}
    elif fault == "cast":
        data["characters"]["lead"]["joints"].append("unknown")
    else:
        data["contacts"].append(
            dict(joint="body", target="other", start=10, endExclusive=15, tolerance_m=0.01)
        )
        nodes["other"] = nodes["body"]
    with pytest.raises(
        ValueError, match="IK/contact toe -> floor at 10" if fault == "foot" else "."
    ):
        run(tmp_path, data)
    assert not (tmp_path / "take").exists()


def test_catalog():
    folder = production_root() / ".agents/skills/japanimation-workflow/references"
    assert "world-first" in search(folder, "物理世界から作画")["scenes"]
    assert {"guide", "mixed-exposure", "hair-dynamics"} <= plan(folder, ["world-first"])[
        "techniques"
    ].keys()
