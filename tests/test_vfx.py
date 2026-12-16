"""VFX routing, reproducibility and temporal diagnostics for both production workflows."""

import argparse
import json
import os

import pytest
from PIL import Image

from astrally.direct import cli, sandbox, vfx
from astrally.docs.japanimation import REFERENCES, lookup
from astrally.docs.production import agent_context, production_root
from astrally.docs.scene import scene_skills
from astrally.movie.project import sha256


def test_vfx_follows_each_shot_even_with_genre_override():
    result = scene_skills(
        {"sea": "雲の切れ間から光が差す水面に飛沫", "mist": "Fog and SMOKE", "line": "会話"},
        ["stage"],
    )
    shots = result["vfx"]["shots"]
    assert shots["sea"]["candidates"] == [
        "pbr",
        "volume",
        "atmosphere",
        "water",
        "particles",
        "post",
    ]
    assert shots["mist"]["candidates"] == ["pbr", "volume", "atmosphere", "post"]
    assert shots["line"]["candidates"] == []
    assert "check-vfx" in result["vfx"]["guide"]
    assert "rigging" not in result
    for name in ("astrally-cg-production", "japanimation-workflow"):
        assert "vfx.md" in agent_context()["skills"][name]


def test_anime_plan():
    folder = production_root() / REFERENCES
    cards, _ = lookup(folder, query="水面と雲のキラキラ")
    assert "vfx" in cards["scenes"]
    plan, sheets = lookup(folder, ids=["ocean", "vfx"])
    assert "check-vfx" in plan["scenes"]["vfx"]["再検査"]
    assert "VFXの時間検査" in sheets["template"]


def invoke(*args):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    command = parser.parse_args(["direct", *map(str, args)])
    return command.func(command)


def test_template(tmp_path):
    project = tmp_path / "vfx"
    assert invoke("sandbox", "init", project, "--template", "vfx") == 0
    job = sandbox.Job.model_validate_json((project / "job.json").read_bytes())
    assert job.count == job.fps == 60
    for ext in ("cpp", "metal"):
        assert (project / f"scene.{ext}").read_bytes() == (sandbox.BASE / f"vfx.{ext}").read_bytes()


def take(folder, fps):
    source = folder / "source"
    sandbox.init(source, "vfx")
    scale = fps // 60
    job = sandbox.Job(width=19, height=17, start=5 * scale, count=4 * scale, fps=fps)
    (source / "job.json").write_text(job.model_dump_json())
    outputs = {}
    for n in range(job.start, job.start + job.count):
        path = folder / f"frame-{n:06}.png"
        level = n * 2 // scale
        Image.new("RGBA", (19, 17), (level, level, level, 255)).save(path)
        outputs[path.name] = sha256(path)
    report = dict(
        source={p.name: sha256(p) for p in source.iterdir()},
        inputs={},
        outputs=outputs,
        gpu={"frames": job.count, "command_status": "completed"},
    )
    (folder / "report.json").write_text(json.dumps(report))
    return folder


def test_common_times_and_odd_frame_flash(tmp_path, capsys):
    a, b = take(tmp_path / "a", 60), take(tmp_path / "b", 120)
    data = vfx.check(a, b, 0)
    assert data["pairs"] == 4 and data["within_limits"] and data["review"] == "pending"
    assert data["luma_60"]["peak"]["value"] == 0
    path = b / "frame-000013.png"
    with Image.open(path) as img:
        img.paste((213, 213, 213, 255), (16, 16, 19, 17))
        img.save(path)
    with pytest.raises(ValueError, match="Changed VFX frame"):
        vfx.check(a, b)
    assert invoke("check-vfx", a, b, "--png", "--max-pulse", "120") == 1
    result = json.loads(capsys.readouterr().out)
    assert result["mismatched_at_60"] == []
    assert result["luma_120"]["exceeded"] == [13]
    assert result["luma_120"]["peak"] == {"x": 16, "y": 16, "value": 200, "frame": 13}


def test_sequence_mismatch_gap_and_wrong_sources(tmp_path):
    a, b = take(tmp_path / "a", 60), take(tmp_path / "b", 120)
    path = b / "frame-000012.png"
    Image.new("RGBA", (19, 17), (12, 12, 12, 0)).save(path)
    result = vfx.check(a, b, png=True)
    assert result["mismatched_at_60"] == [6] and not result["within_limits"]
    path.rename(b / "missing.png")
    with pytest.raises(ValueError, match="continuous"):
        vfx.check(a, b, png=True)
    (a / "source/scene.cpp").write_text("changed")
    with pytest.raises(ValueError, match="Changed sandbox source"):
        vfx.check(a, b)
    with pytest.raises(ValueError, match="60 fps"):
        vfx.check(b, a)
    with pytest.raises(ValueError, match="max-pulse"):
        vfx.check(a, b, float("nan"))


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="requires a local Metal GPU")
def test_vfx_metal_and_seek(tmp_path):
    project = tmp_path / "vfx"
    sandbox.init(project, "vfx")

    def render(name, fps, start, count):
        job = sandbox.Job(width=192, height=108, fps=fps, start=start, count=count)
        (project / "job.json").write_text(job.model_dump_json())
        out = tmp_path / name
        assert invoke("sandbox", "run", project, out, "--trust-source") == 0
        return out

    a = render("a", 60, 8, 5)
    b = render("b", 120, 16, 10)
    single = render("still", 60, 12, 1)
    result = vfx.check(a, b)
    assert result["within_limits"] and not result["luma_120"]["repeated_luma"]
    name = "frame-000012.png"
    assert sha256(a / name) == sha256(single / name)


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="requires a local Metal GPU")
def test_effects_change_the_expected_regions(tmp_path):
    """Disable each effect at a fixed time. Smoke is off by default."""
    import re

    from PIL import ImageChops

    project = tmp_path / "vfx"
    sandbox.init(project, "vfx")
    job = sandbox.Job(width=320, height=180, fps=60, start=56)
    (project / "job.json").write_text(job.model_dump_json())
    scene = project / "scene.cpp"
    original = scene.read_text()

    def render(name, code):
        scene.write_text(code)
        out = tmp_path / name
        assert invoke("sandbox", "run", project, out, "--trust-source") == 0
        with Image.open(out / "frame-000056.png") as im:
            return im.convert("RGB")

    base = render("base", original)
    for effect in (
        "clouds",
        "mist",
        "smoke",
        "shafts",
        "waves",
        "caustics",
        "spray",
        "bloom",
        "glare",
    ):
        value = "1.f" if effect == "smoke" else "0.f"
        code = re.sub(rf"\b{effect} = [0-9.]+f", f"{effect} = {value}", original)
        diff = ImageChops.difference(base, render(effect, code))
        bounds = diff.getbbox()
        assert bounds, effect
        if effect in ("waves", "caustics", "spray"):
            assert bounds[1] >= job.height // 2, effect
        if effect in ("clouds", "smoke", "glare"):
            assert bounds[1] < job.height // 2, effect
