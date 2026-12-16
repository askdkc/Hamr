"""Regression checks for the Studio head library and JAPANIMATION handoff."""

import json
import shutil
from argparse import Namespace
from pathlib import Path

import pytest

from astrally.docs.japanimation import plan
from astrally.docs.production import production_root
from astrally.face.templates import cli
from astrally.movie.project import sha256


def test_candidate_library_and_pins():
    rows = cli.execute(Namespace(face_command="verify"))
    assert rows["verified_hashes"]
    assert len(rows["templates"]) == len({r["sha256"] for r in rows["templates"]}) == 10
    for key in cli.IDS:
        asset, _ = cli.read_asset(key)
        assert asset["family"] == "StudioHead/1"
        assert asset["hair"]["license"] == "CC0-1.0"
        assert len({item["source"] for item in asset["hair"]["looks"].values()}) == 2
    public = cli.execute(Namespace(face_command="list", approved=True))
    assert all(r["status"] == "approved" for r in public["templates"])
    folder = production_root() / ".agents/skills/japanimation-workflow/references"
    assert "faces derive" in plan(folder, ["face-library"])["scenes"]["face-library"]["撮影"]


def test_incompatible_head_or_changed_scene(tmp_path, monkeypatch):
    asset, _ = cli.read_asset("J01")
    monkeypatch.setattr(cli, "DATA", tmp_path)
    scene = tmp_path / "J01.blend"
    scene.write_bytes(b"changed")
    spec = scene.with_suffix(".json")
    spec.write_text(json.dumps(asset))
    with pytest.raises(ValueError, match="changed"):
        cli.read_asset("J01")
    asset["family"] = "other"
    spec.write_text(json.dumps(asset))
    with pytest.raises(ValueError, match="incompatible"):
        cli.read_asset("J01")


@pytest.mark.parametrize("bad", ["Jaw=nan", "A=1", "Jaw=2", "Blink.L=1", "Chin=-inf"])
def test_reject_mixed_channels(bad):
    with pytest.raises(ValueError):
        cli.sliders([bad])


def test_identity_boundaries():
    assert cli.sliders(["Jaw=-1", "Tilt=1"]) == {"ID.Jaw": -1, "ID.Tilt": 1}
    with pytest.raises(ValueError):
        cli.sliders(["Nose=0", "Nose=.1"])


def test_candidate_requires_explicit_selection(tmp_path):
    args = Namespace(template="J01", out=tmp_path / "test.blend", candidate=False)
    with pytest.raises(ValueError, match="pending"):
        cli.derive(args)
    assert not args.out.exists()


@pytest.mark.blender
@pytest.mark.skipif(not shutil.which("blender"), reason="needs Blender")
def test_edit_and_reopen(tmp_path):
    src = cli.DATA / "J05.blend"
    pin = sha256(src)
    args = Namespace(
        template="J05",
        out=tmp_path / "head.blend",
        candidate=True,
        hair="B",
        identity=["Cheek=.2", "Spacing=-.25", "Jaw=-.12"],
    )
    result = cli.derive(args)
    assert sha256(src) == pin == result["source"]
    assert result["sha256"] == sha256(args.out) != pin
    with pytest.raises(ValueError, match="fresh"):
        cli.derive(args)


def test_local_evidence():
    evidence = Path(__file__).resolve().parents[1] / "examples/japanimation-faces"
    if not evidence.exists():
        pytest.skip("Checkout-only evidence")
    report = json.loads((evidence / "validation.json").read_text())
    contacts = json.loads((evidence / "contacts.json").read_text())
    assert len(contacts) == 10
    for hit in contacts:
        key = Path(hit["asset"]).stem
        asset, _ = cli.read_asset(key)
        timing = json.loads((evidence / key / "timing.json").read_text())
        assert (
            hit["sha256"] == asset["sha256"] == timing["source"] == report["models"][key]["sha256"]
        )
        assert not hit["intersections"] and hit["frames"] == list(range(1, 241))
        for fps in ("60", "120"):
            assert timing["fps"][fps]["frames"] == 2 * int(fps)
            assert sha256(evidence / key / f"{fps}.mp4") == timing["fps"][fps]["sha256"]


@pytest.mark.blender
@pytest.mark.skipif(not shutil.which("blender"), reason="needs Blender")
def test_short_style_and_shoulder_evidence(tmp_path):
    args = Namespace(
        template="J02",
        out=tmp_path / "short.blend",
        candidate=True,
        hair="A",
        above_shoulders=True,
        identity=[],
    )
    cli.derive(args)
    folder = Path(__file__).resolve().parents[1] / "examples/japanimation-faces"
    if folder.exists():
        raw = json.loads((folder / "shoulders.json").read_text())
        short = json.loads((folder / "short.json").read_text())
        assert raw["intersections"]["J02"]
        assert len(short["intersections"]) == 10 and not any(short["intersections"].values())


@pytest.mark.blender
@pytest.mark.skipif(not shutil.which("blender"), reason="needs Blender")
def test_dialogue_copy(tmp_path):
    args = Namespace(
        template="J08",
        out=tmp_path / "dialogue.blend",
        candidate=True,
        hair="A",
        dialogue=True,
        identity=[],
    )
    result = cli.derive(args)
    assert result["sha256"] == sha256(args.out)
