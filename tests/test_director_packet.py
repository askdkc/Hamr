import json
import subprocess
import sys

import pytest

from astrally.production.director_packet import compile_packet


def sample():
    return dict(version="astrally.director-brief/1",shot="MUSE-DIALOGUE",
                reference_revision="clip-a@known",story_intent="Listen, then answer",
                transfer_stage="observe",interval=["10","12"],protect=["face"],change=["hair"],
                beats=[dict(interval=["10","11"],intent="hold",observable="eye remains level"),
                       dict(interval=["11","12"],intent="answer",observable="rear lock settles")])


def test_entry_point_routes_to_creation_but_never_final_approval(tmp_path):
    p=tmp_path/"brief.json"
    p.write_text(json.dumps(sample()))
    run=subprocess.run([sys.executable,"-m","astrally.cli","docs","japanimation",
                        "--director-brief",str(p)],capture_output=True,check=True)
    v=json.loads(run.stdout)
    assert v["director"]=="calling_model" and v["director_model"] is None
    assert v["delivery"]["producer"]=="Astrally"
    assert v["human_final_approval"]=="pending"
    assert {x["role"] for x in v["handoffs"]}=={"layout","acting","secondary","finishing"}
    assert {x["scope"] for x in v["handoffs"]}=={"read_only"}
    assert set(v["reviewer"]["exclude"])=={"implementation_notes","previous_verdicts"}


def test_wrong_time_or_locked_features_stop_handoff():
    x=sample()
    x["beats"][1]["interval"]=["10.9","13"]
    with pytest.raises(ValueError,match="overlap"): compile_packet(x)
    y=sample();y["change"].append("face")
    with pytest.raises(ValueError,match="protected"): compile_packet(y)
    z=sample();z["transfer_stage"]="production"
    assert {p["scope"] for p in compile_packet(z)["handoffs"]}=={"isolated_candidate"}

def test_director_model_does_not_change_handoffs_or_grant_approval():
    auto=compile_packet(sample())
    chosen=compile_packet(dict(sample(),director_model="User-selected model"))
    assert chosen["director_model"]=="User-selected model"
    assert chosen["handoffs"]==auto["handoffs"]
    assert chosen["human_final_approval"]=="pending"


def test_optional_pipeline_assigns_tools_without_running_them(tmp_path):
    p = tmp_path / "brief.json"
    p.write_text(json.dumps(dict(sample(), tools_by_phase={
        "storyboards": ["Python", "SVG"],
        "previsualization": ["Blender", "Python"],
        "final_motion": ["user-selected video model"],
        "finishing": ["FFmpeg", "OpenCV"],
        "upscale": ["Apple VideoToolbox"],
    })))
    run = subprocess.run([sys.executable, "-m", "astrally.cli", "docs", "japanimation",
                          "--director-brief", str(p)], capture_output=True, check=True)
    v = json.loads(run.stdout)
    plan = {phase["phase"]: phase for phase in v["tool_plan"]["phases"]}
    assert plan["storyboards"]["tools"] == ["Python", "SVG"]
    assert plan["final_motion"]["tools"] == ["user-selected video model"]
    assert "tool usage or upload not authorized by this packet" in v["tool_plan"]["execution"]
    assert "design review" in plan["final_motion"]["requires"]
    assert plan["music"]["tools"] == []
    assert v["human_final_approval"] == "pending"


def test_tool_plan_rejects_unknown_phase_and_shell_command_field():
    for invalid in ({"replace_model_key": ["tool"]}, {"visual_development": [" "]},
                    {"final_motion": {"command": "render movie"}}):
        with pytest.raises(ValueError, match="tool|phase"):
            compile_packet(dict(sample(), tools_by_phase=invalid))
