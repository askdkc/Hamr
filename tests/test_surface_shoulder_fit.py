"""Exercise the installed entrypoint on a deliberately pinned body master."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CLI = (
    [os.environ["ASTRALLY_CLI"]]
    if os.getenv("ASTRALLY_CLI")
    else [sys.executable, "-m", "astrally.cli"]
)


def test_shoulder_cli_refuses_a_different_body_file(tmp_path):
    bad = tmp_path / "not-the-approved-body.blend"
    bad.write_bytes(b"changed body")
    desc = tmp_path / "asset.json"
    desc.write_text(json.dumps({"version": "astrally.master/1", "source_sha256": "0" * 64}))
    dst = tmp_path / "out"
    got = subprocess.run(
        [
            *CLI,
            "surface",
            "shoulder-fit",
            str(bad),
            str(desc),
            "--body",
            "body",
            "--arms",
            "L",
            "R",
            "-o",
            str(dst),
        ],
        capture_output=True,
        text=True,
    )
    assert got.returncode == 2 and "pinned" in got.stderr
    assert not dst.exists()


@pytest.mark.skipif(not os.getenv("ASTRALLY_SHOULDER_MASTER"), reason="needs local rigged master")
def test_fitting_uses_real_master_and_preserves_meshes(tmp_path):
    master = Path(os.environ["ASTRALLY_SHOULDER_MASTER"])
    dst = tmp_path / "result"
    got = subprocess.run(
        [
            *CLI,
            "surface",
            "shoulder-fit",
            str(master / "master.blend"),
            str(master / "asset.json"),
            "--body",
            "Anatomy",
            "--arms",
            "Arm.L",
            "Arm.R",
            "-o",
            str(dst),
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert got.returncode == 0, got.stderr
    actual = json.loads((dst / "evidence.json").read_text())
    assert actual["body"] == "Anatomy" and actual["rig"] == "StudyRig" and actual["reopened"]
    assert actual["sampled_pose_intersections_clear"]
    assert len(set(actual["preserved_body_pose_mesh_sha256"].values())) >= 2
    assert not actual["reference_art_fidelity_verified"]
