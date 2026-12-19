"""Compile independent production handoffs from one explicit directing brief."""
from __future__ import annotations

from fractions import Fraction

ROLES = {
    "layout": ("camera", "composition", "eyelines", "screen_direction"),
    "acting": ("expression", "gesture", "dialogue_timing", "key_poses"),
    "secondary": ("hair", "cloth", "attachments", "contact"),
    "finishing": ("light", "occlusion", "color", "audio"),
}
PHASES = (
    ("storyboards", "layout", ("story intent",), "timed editable storyboard and animatic"),
    ("previsualization", "layout", ("approved animatic",), "editable scene with camera and scale"),
    ("props", "layout", ("approved animatic", "scene scale"), "editable props with units and pivots"),
    ("visual_development", "acting", ("approved animatic",), "editable look references and color targets"),
    ("final_motion", "acting", ("approved animatic", "design review", "camera and scale"),
     "timed performance with reference and editability status"),
    ("secondary_motion", "secondary", ("locked performance timing",), "editable hair, cloth and accessory motion"),
    ("finishing", "finishing", ("approved shot motion",), "editable composite and time-aligned preview"),
    ("color_and_grain", "finishing", ("edit clock", "color targets"), "graded preview and editable settings"),
    ("typography", "finishing", ("edit clock",), "editable text, safe areas and font provenance"),
    ("music", "finishing", ("cue timings",), "timed music stems and provenance"),
    ("upscale", "finishing", ("approved native-quality candidate",), "delivery comparison against native render"),
)

STAGES = ("intent", "layout", "key_poses", "secondary", "finishing", "playback")


def _label(value, name):
    if not isinstance(value,str) or not value.strip():
        raise ValueError(f"Missing {name}")
    return value.strip()


def _interval(item):
    try:
        start,end=item
        if not all(isinstance(x,str) for x in (start,end)):
            raise ValueError("Expected exact time strings")
        a,b=Fraction(start),Fraction(end)
    except (TypeError,ValueError,ZeroDivisionError) as exc:
        raise ValueError("Expected exact [start, end) seconds") from exc
    if not 0<=a<b:
        raise ValueError("Invalid shot or beat interval")
    return a,b


def _list(data,name):
    if not isinstance(data,list) or not data:
        raise ValueError(f"Missing {name}")
    return data


def _tool_plan(assignments):
    if not isinstance(assignments, dict):
        raise ValueError("Expected tools_by_phase object")
    unexpected = assignments.keys() - {phase[0] for phase in PHASES}
    if unexpected:
        raise ValueError(f"Unknown tool phase: {sorted(unexpected)}")
    entries = []
    for phase, role, requires, artifact in PHASES:
        selected = assignments.get(phase, [])
        if not isinstance(selected, list):
            raise ValueError(f"Expected tool labels for {phase}")
        tools = [_label(value, "tool label") for value in selected]
        entries.append(dict(phase=phase, role=role, requires=requires, artifact=artifact, tools=tools))
    return dict(execution="planning only; tool usage or upload not authorized by this packet", phases=entries)


def compile_packet(x):
    if not isinstance(x,dict) or x.get("version")!="astrally.director-brief/1":
        raise ValueError("Unsupported director brief")
    shot=_label(x.get("shot"),"shot ID")
    revision=_label(x.get("reference_revision"),"reference revision")
    focus=_label(x.get("story_intent"),"story intent")
    model=_label(x["director_model"],"director model") if "director_model" in x else None
    transfer=x.get("transfer_stage")
    if transfer not in ("observe","production"):
        raise ValueError("transfer_stage must be observe or production")
    start,end=_interval(x.get("interval"))
    preserve=[_label(v,"protected feature") for v in _list(x.get("protect"),"protected features")]
    authored=[_label(v,"changed feature") for v in _list(x.get("change"),"changed features")]
    if not set(preserve).isdisjoint(authored):
        raise ValueError("A feature cannot be changed and protected")
    beats=[]
    last=start
    for raw in _list(x.get("beats"),"beats"):
        if not isinstance(raw,dict):
            raise ValueError("Invalid beat")
        a,b=_interval(raw.get("interval"))
        if not last<=a<b<=end:
            raise ValueError("Beats overlap or fall outside the shot")
        last=b
        beats.append({"interval":[str(a),str(b)],"intent":_label(raw.get("intent"),"beat intent"),
                      "observable":_label(raw.get("observable"),"beat evidence")})
    packet=dict(shot=shot,reference_revision=revision,story_intent=focus,transfer_stage=transfer,
                interval=[str(start),str(end)],protect=preserve,change=authored,beats=beats)
    handoffs=[]
    for name,scope in ROLES.items():
        handoffs.append(dict(role=name,focus=scope,scope="read_only" if transfer=="observe" else "isolated_candidate",
                             input=packet,return_required=["candidate_revision","compared_timestamps","visible_change","regressions"]))
    result = dict(director="calling_model",director_model=model,stages=STAGES,shot=packet,handoffs=handoffs,
                delivery=dict(producer="Astrally",required=["editable_scene_or_layers","playable_preview",
                              "timed_review_evidence","unresolved_items"]),
                reviewer=dict(independent_preferred=True,inputs=["reference","candidate","clock","intent"],
                              exclude=["implementation_notes","previous_verdicts"],state="pending"),
                human_final_approval="pending")
    if "tools_by_phase" in x:
        result["tool_plan"] = _tool_plan(x["tools_by_phase"])
    return result
