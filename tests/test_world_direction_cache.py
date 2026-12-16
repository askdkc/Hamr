"""Cache boundaries for terrace art direction and scoring, without starting Blender."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from astrally.harness import runner

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "world"
Data = dict[str, Any]


@pytest.fixture
def terrace(tmp_path: Path) -> Data:
    """Keep the terrace's pinned assets beside the editable world."""
    for name in ("banner.jpg", "basin.json"):
        shutil.copyfile(EXAMPLE / name, tmp_path / name)
    return dict(json.loads((EXAMPLE / "terrace.json").read_text()))


def _runtime() -> tuple[str, dict[str, str]]:
    return "/not-executed", {"numpy": "testing", "ffmpeg": "testing", "ffprobe": "testing"}


def _plan(tmp_path: Path, world: Data) -> Data:
    path = tmp_path / "terrace.json"
    path.write_text(json.dumps(world))
    result: Data = runner.plan(path, True, None, _runtime)[3]
    return result


def _changed(before: Data, after: Data) -> set[str]:
    assert before.keys() == after.keys()
    return {name for name in before if before[name] != after[name]}


def _shots(plan: Data) -> Data:
    return {shot["id"]: shot["key"] for shot in plan["shots"]}


def _picture_edit(
    before: Data,
    after: Data,
    shots: set[str],
    *,
    models: set[str] | None = None,
    materials: set[str] | None = None,
) -> None:
    assert _changed(before["materials"], after["materials"]) == (materials or set())
    assert _changed(before["models"], after["models"]) == (models or set())
    assert _changed(_shots(before), _shots(after)) == shots
    assert before["world_key"] != after["world_key"]
    assert before["audio_key"] == after["audio_key"]
    assert before["export_key"] != after["export_key"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("spin_degrees_s", [3.5, -5.0, 11.0]), ("smooth", True), ("bevel_mm", 1.5)],
)
def test_model_only_affects_visible_shots(
    tmp_path: Path, terrace: Data, field: str, value: object
) -> None:
    """A plank excluded from the close shot only dirties the wide shot."""
    terrace["shots"]["close"]["models"].remove("plank-00")
    before = _plan(tmp_path, terrace)
    terrace["models"]["plank-00"][field] = value
    _picture_edit(before, _plan(tmp_path, terrace), {"wide"}, models={"plank-00"})


@pytest.mark.parametrize(
    ("field", "value"), [("coat", 0.4), ("emission", 0.25), ("transmission", 0.65)]
)
def test_color_material_only_affects_visible_users(
    tmp_path: Path, terrace: Data, field: str, value: float
) -> None:
    """Simple PBR controls follow the pearl through its only model into the wide shot."""
    terrace["shots"]["close"]["models"].remove("orb")
    before = _plan(tmp_path, terrace)
    terrace["materials"]["pearl"][field] = value
    _picture_edit(before, _plan(tmp_path, terrace), {"wide"}, models={"orb"}, materials={"pearl"})


def test_shared_material_invalidates_all_users(tmp_path: Path, terrace: Data) -> None:
    """A coating on all the wood reaches both shots and only wooden models."""
    before = _plan(tmp_path, terrace)
    terrace["materials"]["wood"]["coat"] = 0.3
    wood = {name for name, model in terrace["models"].items() if model["material"] == "wood"}
    _picture_edit(
        before, _plan(tmp_path, terrace), {"wide", "close"}, models=wood, materials={"wood"}
    )


@pytest.mark.parametrize(
    ("camera", "field", "value"),
    [
        ("wide", "ease", True),
        ("close", "focus_m", 3.8),
        ("close", "end_focus_m", 4.2),
        ("wide", "end_lens_mm", 72),
    ],
)
def test_camera_only_affects_its_shot(
    tmp_path: Path, terrace: Data, camera: str, field: str, value: object
) -> None:
    """Ease and each focus endpoint are separate camera inputs."""
    if field == "end_focus_m":
        terrace["cameras"][camera]["focus_m"] = 3.8
    before = _plan(tmp_path, terrace)
    terrace["cameras"][camera][field] = value
    _picture_edit(before, _plan(tmp_path, terrace), {camera})


@pytest.mark.parametrize("field", ["focus_m", "end_focus_m"])
def test_focus_requires_aperture(tmp_path: Path, terrace: Data, field: str) -> None:
    """Do not silently cache focus settings that cannot be rendered."""
    terrace["cameras"]["close"].update({"f_stop": 0.0, field: 3.8})
    with pytest.raises(ValueError, match="f_stop"):
        _plan(tmp_path, terrace)


@pytest.mark.parametrize(
    ("field", "value"),
    [("exposure", -0.5), ("contrast", True), ("bloom", 0.25), ("denoise", True)],
)
def test_finish_affects_every_shot(
    tmp_path: Path, terrace: Data, field: str, value: object
) -> None:
    """Global finishing settings affect all pictures without rebuilding models or sound."""
    before = _plan(tmp_path, terrace)
    terrace["finish"] = {field: value}
    _picture_edit(before, _plan(tmp_path, terrace), {"wide", "close"})


@pytest.mark.parametrize("strength", [-0.01, 1.01])
def test_reject_out_of_range_bloom(tmp_path: Path, terrace: Data, strength: float) -> None:
    """Reject strengths beyond the declared unit interval before rendering."""
    terrace["finish"] = {"bloom": strength}
    with pytest.raises(ValueError, match="bloom"):
        _plan(tmp_path, terrace)


def test_explicit_defaults_reuse_the_plan(tmp_path: Path, terrace: Data) -> None:
    """Spelling out neutral controls preserves existing terrace identities."""
    before = _plan(tmp_path, terrace)
    terrace["models"]["plank-00"].update(spin_degrees_s=[0.0, 0.0, 0.0], smooth=False, bevel_mm=0.0)
    terrace["models"]["orb"]["smooth"] = True
    terrace["models"]["banner"]["smooth"] = True
    terrace["materials"]["pearl"].update(coat=0.0, emission=0.0, transmission=0.0)
    terrace["cameras"]["wide"].update(ease=False, focus_m=None, end_focus_m=None)
    terrace["finish"] = {"exposure": 0.0, "contrast": False, "bloom": 0.0, "denoise": False}
    terrace["score"] = None
    assert _plan(tmp_path, terrace) == before


def _score() -> Data:
    note = {"frame": 0, "voice": "velvet", "midi": 38, "level": 0.6, "pan": 0.0, "seconds": 1.0}
    return {"version": "astrally.score/1", "gain": 1.0, "notes": [note]}


def _audio_edit(before: Data, after: Data) -> None:
    for key in ("world_key", "materials", "models", "shots"):
        assert before[key] == after[key]
    assert before["audio_key"] != after["audio_key"]
    assert before["export_key"] != after["export_key"]


def test_score_only_invalidates_audio_and_export(tmp_path: Path, terrace: Data) -> None:
    """Adding, retuning and mixing a score preserve all picture identities."""
    ambient = _plan(tmp_path, terrace)
    terrace["score"] = _score()
    scored = _plan(tmp_path, terrace)
    _audio_edit(ambient, scored)
    terrace["score"]["notes"][0]["midi"] += 1
    retuned = _plan(tmp_path, terrace)
    _audio_edit(scored, retuned)
    terrace["score"]["gain"] = 0.5
    _audio_edit(retuned, _plan(tmp_path, terrace))


def test_score_onset_respects_exclusive_world_end(tmp_path: Path, terrace: Data) -> None:
    """A note can begin on the final frame but cannot begin at the exclusive end."""
    end = max(shot["end"] for shot in terrace["shots"].values())
    terrace["score"] = _score()
    note = terrace["score"]["notes"][0]
    note["frame"] = end - 1
    _plan(tmp_path, terrace)
    note["frame"] = end
    with pytest.raises(ValueError, match="outside"):
        _plan(tmp_path, terrace)
