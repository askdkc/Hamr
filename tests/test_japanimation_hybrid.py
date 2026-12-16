"""Small, deterministic technical fixtures for cel timing and Cycles plate registration."""

import argparse
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.direct import cli, hybrid, rife
from astrally.docs.japanimation import plan, search
from astrally.docs.production import agent_context, production_root
from astrally.movie.project import read_json, sha256


def args(*argv):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    return parser.parse_args(["direct", *map(str, argv)])


def write(path, data):
    path.write_text(json.dumps(data))


def artwork(root, numbers):
    keys = root / "keys"
    keys.mkdir()
    ideals = []
    for i, number in enumerate(numbers):
        path = keys / f"frame-{number:06d}.png"
        image = Image.new("RGBA", (6, 6))
        image.paste((255, number, 0, 255), (1, 1, 5, 5))
        image.save(path)
        if i % 2 == 0:
            ideals.append(
                dict(
                    frame=number,
                    path=path.name,
                    sha256=sha256(path),
                    approved_by="test",
                    protect="marker",
                )
            )
    write(keys / "character.json", dict(character="lead", ideals=ideals))
    return keys


@pytest.mark.parametrize("backend", ["metal", "mlx"])
def test_exposure_sampling_and_pair_reuse(tmp_path, monkeypatch, backend):
    keys = artwork(tmp_path, [10, 17, 23])
    calls = []
    info = dict(model_sha256="1" * 64)

    def infer(cmd, jobs, times, batch):
        ((a, b, output),) = jobs
        calls.append(times)
        for i in range(len(times)):
            path = output if len(times) == 1 else output.with_stem(f"{output.stem}_t{times[i]:.4f}")
            Image.open(a).save(path)

    class Engine:
        def frames(self, a, b, times):
            times = list(times)
            calls.append(times)
            for _ in times:
                yield a.convert("RGB")

    engine = Engine()
    engine.info = info
    monkeypatch.setattr(rife, "_engine", lambda _: ([], info.copy()))
    monkeypatch.setattr(rife, "_run", infer)
    monkeypatch.setattr(rife, "_mlx_engine", lambda _: engine)

    def run(name, *extra):
        return rife.command(
            args(
                "inbetween",
                keys,
                tmp_path / name,
                "--fps",
                24,
                "--on",
                3,
                "--backend",
                backend,
                *extra,
            )
        )

    first = run("a")
    assert calls == [[3 / 7, 6 / 7]] * 2 + [[0.5]] * 2
    assert (first["keys"], first["held"], first["generated"]) == (3, 8, 3)
    rows = read_json(Path(first["report"]))["frames"]
    assert [row["frame"] for row in rows if row["kind"] == "rife"] == [13, 16, 20]
    assert rows[5]["exposure"] == 13 and rows[5]["sha256"] == rows[3]["sha256"]
    assert rows[7]["kind"] == "key"
    old = tmp_path / "a"
    calls.clear()
    assert run("b", "--reuse", old)["reused"] == 3 and not calls
    (old / "frames/frame-000016.png").write_bytes(b"broken")
    assert run("c", "--reuse", old)["reused"] == 1 and len(calls) == 2
    info["model_sha256"] = "2" * 64
    assert run("d", "--reuse", tmp_path / "b")["reused"] == 0
    info["model_sha256"] = "1" * 64
    path = keys / "frame-000017.png"
    with Image.open(path) as im:
        im.putpixel((2, 2), (1, 2, 3, 255))
        im.save(path)
    assert run("e", "--reuse", tmp_path / "b")["reused"] == 0


def fixture(root):
    keys = artwork(root, [10, 12])
    rife.command(args("inbetween", keys, root / "cel", "--fps", 24, "--on", 2))
    plates = root / "plates"
    plates.mkdir()
    rows = []
    for frame in range(10, 13):
        plate = plates / f"frame-{frame:06d}.png"
        Image.new("RGB", (12, 8), (0, 30, frame)).save(plate)
        depth = np.full((8, 12), 12, dtype=np.float32)
        depth[:, 5] = 4
        np.save(plate.with_suffix(".npy"), depth)
        rows.append(
            dict(
                frame=frame,
                camera="Camera",
                beauty=sha256(plate),
                depth=sha256(plate.with_suffix(".npy")),
                exr="1" * 64,
                proxies=dict(lead=dict(x=frame - 6, y=4, z=8, pixels_per_unit=1)),
            )
        )
    write(
        plates / "layout.json",
        dict(
            fps=24,
            start=10,
            endExclusive=13,
            blender="fixture",
            scene="test.blend",
            scene_sha256="2" * 64,
            objects=dict(lead="Proxy"),
            frames=rows,
            size=[12, 8],
        ),
    )
    recipe = root / "hybrid.json"
    write(
        recipe,
        dict(
            layout="plates",
            characters=dict(lead=dict(take="cel", anchor=[3, 3], pixels_per_unit=1)),
        ),
    )
    return recipe


def test_occlusion_moves_on_held_cel_and_only_changed_frames_recompose(tmp_path):
    recipe = fixture(tmp_path)
    out = tmp_path / "first"
    result = hybrid.command(args("hybrid", recipe, out))
    assert result["frames"] == 3 and result["review"] == "pending"
    a, b, c = [Image.open(out / f"frames/frame-{i:06d}.png") for i in range(10, 13)]
    assert a.getpixel((2, 4)) == b.getpixel((3, 4)) == (255, 10, 0)
    assert b.getpixel((2, 4)) == (0, 30, 11)
    assert c.getpixel((6, 4)) == (255, 12, 0)
    for f, im in enumerate([a, b, c], 10):
        assert im.getpixel((5, 4)) == (0, 30, f)
    (out / "frames/frame-000010.png").write_bytes(b"broken")
    layout = tmp_path / "plates/layout.json"
    data = read_json(layout)
    data["frames"][2]["proxies"]["lead"]["x"] = 10
    write(layout, data)
    second = tmp_path / "second"
    result = hybrid.command(args("hybrid", recipe, second, "--reuse", out))
    assert result["reused"] == 1
    assert Image.open(second / "frames/frame-000012.png").getpixel((10, 4)) == (255, 12, 0)
    with pytest.raises(FileExistsError):
        hybrid.command(args("hybrid", recipe, second))


@pytest.mark.parametrize("fault", ["depth", "cel", "clock", "proxy", "edit", "order"])
def test_broken_handoff_does_not_publish(tmp_path, fault):
    recipe = fixture(tmp_path)
    layout = tmp_path / "plates/layout.json"
    data = read_json(layout)
    if fault == "depth":
        np.save(tmp_path / "plates/frame-000012.npy", np.ones((8, 12), dtype=np.float32))
    elif fault == "cel":
        Image.new("RGBA", (6, 6)).save(tmp_path / "cel/frames/frame-000011.png")
    elif fault == "clock":
        data["fps"] = 25
    elif fault == "order":
        data["frames"].reverse()
    elif fault == "edit":
        path = tmp_path / "cel/report.json"
        write(path, dict(read_json(path), edit={"fps": 24}))
    else:
        data["frames"][-1]["proxies"].clear()
    write(layout, data)
    new = tmp_path / "out"
    with pytest.raises(ValueError):
        hybrid.command(args("hybrid", recipe, new))
    assert not new.exists()


def test_matte_override_and_light(tmp_path):
    recipe = fixture(tmp_path)
    data = read_json(recipe)
    data["characters"]["lead"].update(matte="mask", light="light")
    for name, color in (("mask", (255, 255, 255)), ("light", (125, 255, 255))):
        (tmp_path / name).mkdir()
        for n in range(10, 13):
            Image.new("RGB", (12, 8), color).save(tmp_path / name / f"frame-{n:06d}.png")
    write(recipe, data)
    hybrid.command(args("hybrid", recipe, tmp_path / "out"))
    assert Image.open(tmp_path / "out/frames/frame-000010.png").getpixel((5, 4)) == (125, 10, 0)


def test_hybrid_is_discoverable():
    folder = production_root() / ".agents/skills/japanimation-workflow/references"
    assert "cel-cg" in search(folder, "不可視プロキシで2コマ打ち")["scenes"]
    assert {"guide", "book", "register"} <= plan(folder, ["cel-cg"])["techniques"].keys()


def test_batch_groups_equal_intervals_and_respects_cut(tmp_path, monkeypatch):
    keys = artwork(tmp_path, [0, 4, 8, 12, 16])
    calls = []

    def batch(cmd, **kwargs):
        assert cmd[-3:] == ["--batch", "--timesteps", "0.25,0.5,0.75"]
        jobs = [line.split("\t") for line in kwargs["input"].splitlines()]
        calls.append(len(jobs))
        for a, _, target in jobs:
            p = Path(target)
            for t in ("0.25", "0.5", "0.75"):
                Image.open(a).save(p.with_stem(f"{p.stem}_t{t}"))
        return argparse.Namespace(returncode=0)

    monkeypatch.setattr(rife, "_engine", lambda _: (["rife-metal"], {}))
    monkeypatch.setattr(rife.subprocess, "run", batch)
    result = rife.command(
        args("inbetween", keys, tmp_path / "batch", "--fps", 24, "--batch", "--cut", 8)
    )
    assert calls == [6]
    assert (result["held"], result["generated"]) == (3, 9)
    assert read_json(Path(result["report"]))["execution"]["pairs"] == 3


def test_svg_and_3d_design_handoff():
    context = agent_context()
    skill = "svg-3d-design:svg-3d-design"
    assert skill in context["instructions"]
    for name in ("astrally-cg-production", "japanimation-workflow"):
        assert skill in context["skills"][name]
    folder = production_root() / ".agents/skills/japanimation-workflow/references"
    assert "svg-3d-design" in search(folder, "SVGの題字と立体小物")["scenes"]
    cards = plan(folder, ["svg-3d-design", "cel-cg", "rife"])
    assert {"design", "guide", "book", "register"} <= cards["techniques"].keys()


def test_native_rig_take_registers_in_hybrid(tmp_path):
    from astrally.direct import motion

    recipe = fixture(tmp_path)
    guide = read_json(tmp_path / "keys/character.json")
    cel = dict(guide["ideals"][0], pivot=[3, 3], z=0)
    del cel["protect"]
    path = tmp_path / "keys/motion.json"
    write(
        path,
        dict(
            character="lead",
            fps=24,
            start=10,
            endExclusive=13,
            size=[6, 6],
            x=3,
            y=3,
            breakdown_px=1,
            bones=[dict(name="arm", length=2, cels=[cel])],
        ),
    )
    motion.command(args("motion", path, tmp_path / "rig"))
    comp = read_json(recipe)
    comp["characters"]["lead"]["take"] = "rig"
    write(recipe, comp)
    result = hybrid.command(args("hybrid", recipe, tmp_path / "output"))
    assert result["frames"] == 3
    with Image.open(tmp_path / "output/frames/frame-000010.png") as image:
        assert image.getpixel((2, 4)) == (255, 10, 0)
        assert image.getpixel((5, 4)) == (0, 30, 10)


def test_world_registered_hold_stays_on_mark_and_rejects_drift(tmp_path):
    from astrally.direct import world

    recipe = fixture(tmp_path)
    source = tmp_path / "world.json"
    write(
        source,
        dict(
            intent="support",
            fps=24,
            start=10,
            endExclusive=13,
            size=[12, 8],
            nodes=dict(
                root=dict(position=[[dict(frame=10, value=-2), dict(frame=12, value=0)], 0, 0]),
                foot=dict(position=[-2, 0, 0]),
                mark=dict(position=[-2, 0, 0]),
            ),
            contacts=[
                dict(start=10, endExclusive=13, joint="foot", target="mark", tolerance_m=0.001)
            ],
            characters=dict(lead=dict(anchor="root", joints=["root", "foot"], cadence={"10": 2})),
            camera=dict(name="Camera", position=[0, 0, 8], target=[0, 0, 0], lens_mm=24),
        ),
    )
    stage = tmp_path / "stage"
    world.command(args("world", source, stage))
    data = read_json(recipe)
    data["world"] = "stage"
    write(recipe, data)
    with pytest.raises(ValueError, match="timing sheet"):
        hybrid.command(args("hybrid", recipe, tmp_path / "bad"))
    rife.command(
        args(
            "inbetween",
            tmp_path / "keys",
            tmp_path / "timed",
            "--fps",
            24,
            "--timing",
            stage / "lead-timing.json",
        )
    )
    data["characters"]["lead"]["take"] = "timed"
    write(recipe, data)
    out = tmp_path / "registered"
    result = hybrid.command(args("hybrid", recipe, out))
    report = read_json(Path(result["report"]))
    assert report["world_sha256"] == sha256(stage / "report.json")
    assert report["frames"][1]["sources"]["lead"]["registration_px"] == [-1, 0]
    with Image.open(out / "frames/frame-000011.png") as im:
        assert im.getpixel((2, 4)) == (255, 10, 0)
        assert im.getpixel((5, 4)) == (0, 30, 11)
    path = tmp_path / "plates/layout.json"
    layout = read_json(path)
    layout["frames"][1]["proxies"]["lead"]["x"] += 1
    write(path, layout)
    with pytest.raises(ValueError, match="camera/proxy lead.x at 11"):
        hybrid.command(args("hybrid", recipe, tmp_path / "bad", "--reuse", out))
    assert not (tmp_path / "bad").exists()
