"""Round-trip finger rig evidence through the public CLI, not a saved-pose visual claim."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest


def binary_doc(path, doc, *, length_delta=0):
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    blob = struct.pack("<4sII", b"glTF", 2, 20 + len(raw) + length_delta)
    path.write_bytes(blob + struct.pack("<I4s", len(raw), b"JSON") + raw)


def cli(source, target):
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", "--json", "humanoit", str(source), str(target)],
        capture_output=True, text=True, timeout=120,
    )


@pytest.mark.parametrize("kind,expected", [
    ("bad-size", "length"),
    ("external-image", "embedded"),
    ("static", "skinned"),
])
def test_reject_before_creating_outputs(tmp_path, kind, expected):
    glb = tmp_path / "asset.glb"
    doc = {"asset": {"version": "2.0"}}
    if kind == "external-image":
        doc["images"] = [{"uri": "other.png"}]
    binary_doc(glb, doc, length_delta=4 if kind == "bad-size" else 0)
    out = tmp_path / "import"
    result = cli(glb, out)
    assert result.returncode != 0
    assert expected in result.stderr.lower(), result.stderr
    assert not out.exists()


def test_real_skinned_glb_survives_import(tmp_path):
    if os.environ.get("RUN_BLENDER") != "1":
        pytest.skip("RUN_BLENDER=1 exercises the installed Blender with an actual GLB")
    fixture = Path(__file__).parent / "fixtures" / "humanoit_rig.py"
    path = tmp_path / "hand-rig.glb"
    blender = shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"
    result = subprocess.run([
        blender, "--background", "--factory-startup", "--python-exit-code", "1",
        "--python", str(fixture), "--", str(path)
    ], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    source_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    output = tmp_path / "candidate"
    report = cli(path, output)
    assert report.returncode == 0, report.stderr
    saved = json.loads((output / "receipt.json").read_text())
    assert saved["artwork_review"] == "pending"
    assert saved["grip_review"] == "pending"
    assert "Fixture bend" in saved["actions"]
    assert saved["source"]["sha256"] == source_digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert saved["blend_sha256"] == hashlib.sha256((output / "character.blend").read_bytes()).hexdigest()
    assert set(saved["hands"]) == {"left", "right"}
    for hand in saved["hands"].values():
        assert len(hand["fingers"]) == 5
        assert all(r["moved_mm"] > 0.05 for r in hand["fingers"].values())
    again = cli(path, output)
    assert again.returncode != 0 and "already exists" in again.stderr
    for flag, error in (("no-weight", "pinky_03_r"), ("cross-weight", "opposite hand")):
        broken, bad_out = tmp_path / f"{flag}.glb", tmp_path / flag
        cap = subprocess.run([
            blender, "--background", "--factory-startup", "--python-exit-code", "1",
            "--python", str(fixture), "--", str(broken), flag,
        ], capture_output=True, text=True, timeout=60)
        assert cap.returncode == 0, cap.stderr
        fault = cli(broken, bad_out)
        assert fault.returncode != 0 and error in fault.stderr and not bad_out.exists()
