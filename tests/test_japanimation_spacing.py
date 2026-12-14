"""Run the skill's measurement script against hand-checkable drawing tracks."""

import csv
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.docs.production import production_root

SCRIPT = production_root() / ".agents/skills/japanimation-workflow/scripts/check_spacing.py"


def measure(folder: Path, data: str, *args: str, reference: str | None = None):
    track = folder / "track.csv"
    track.write_text(data, encoding="utf-8")
    command = [sys.executable, str(SCRIPT), str(track), "--fps", "24", *args]
    if reference is not None:
        plan = folder / "plan.csv"
        plan.write_text(reference, encoding="utf-8")
        command.extend(["--reference", str(plan)])
    run = subprocess.run(command, capture_output=True, text=True, timeout=10)
    if run.returncode == 2:
        assert run.stderr and not run.stdout
    return run.returncode, list(csv.DictReader(run.stdout.splitlines()))


def test_reversal_before_step_violation_and_repair(tmp_path):
    plan = "frame,x,y\n40,0,8\n41,4,8\n42,8,8\n43,12,8\n"
    track = plan.replace("42,8,8", "42,0,8")
    limits = ("--max-step", "5", "--max-error", "1")
    status, rows = measure(tmp_path, track, *limits, reference=plan)
    assert status == 1
    assert [row["review"] for row in rows] == ["", "", "error", "step"]
    assert rows[2]["frame"] == "42" and float(rows[2]["error"]) == 8
    assert float(rows[2]["dx"]) == -4
    assert float(rows[2]["accel"]) == 8 * 24**2
    assert float(rows[3]["jerk"]) == 24 * 24**3
    status, rows = measure(tmp_path, plan, *limits, reference=plan)
    assert status == 0
    assert float(rows[3]["jerk"]) == 0


def test_turn_with_equal_step_lengths(tmp_path):
    status, rows = measure(
        tmp_path,
        "frame,x,y\n0,0,0\n1,3,4\n2,6,0\n3,9,-4",
        "--max-step",
        "5",
        "--max-accel",
        "100",
        "--max-jerk",
        "100",
    )
    assert status == 1
    assert [row["review"] for row in rows] == ["", "", "accel", "jerk"]
    assert float(rows[1]["speed"]) == 120 and float(rows[1]["dy"]) == 4
    assert rows[0]["step"] == rows[1]["accel"] == rows[2]["jerk"] == ""


def test_angles_crossing_wrap_and_linear_scalar(tmp_path):
    observed = "frame,angle\n7,179\n8,-179\n9,-177"
    planned = "frame,angle\n7,179\n8,181\n9,183"
    status, rows = measure(tmp_path, observed, "--max-error", "0", reference=planned)
    assert status == 0
    assert float(rows[1]["dx"]) == 2 and float(rows[2]["accel"]) == 0
    status, rows = measure(tmp_path, observed.replace("angle", "value"))
    assert status == 0 and float(rows[1]["dx"]) == -358 and rows[1]["dy"] == ""


@pytest.mark.parametrize(
    "data,args,reference",
    [
        ("0,2\n2,3", [], None),
        ("0,2\n0,3", [], None),
        ("0,nan\n1,3", [], None),
        ("0,2\n1,3", ["--max-jerk", "1"], None),
        ("0,2\n1,3", ["--max-step", "-1"], None),
        ("0,2\n1,3", ["--max-error", "1"], None),
        ("0,2\n1,3", [], "frame,value\n1,2\n2,3"),
        ("0,2\n1,3", [], "frame,angle\n0,2\n1,3"),
    ],
)
def test_incomplete_or_incompatible_input(tmp_path, data, args, reference):
    assert measure(tmp_path, "frame,value\n" + data, *args, reference=reference) == (2, [])
