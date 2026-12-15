"""Regression checks for procedural set dressing, aquatic motion and the frame clock."""

import json
import wave
from pathlib import Path

import numpy as np
import pytest

from astrally.procedural.audio import soundtrack
from astrally.procedural.compiler import build, load
from astrally.procedural.observe import query
from astrally.procedural.schooling import swim

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/procedural/cinema"


def compile_scene(tmp_path, **generators):
    src = tmp_path / "recipe.json"
    src.write_text(json.dumps(dict(version="astrally.world/2", seed=12, generators=generators)))
    build(src, tmp_path / "out")
    return load(tmp_path / "out")


def test_lamps_only_on_outward_ends_and_no_unconnected_cars(tmp_path):
    scene = compile_scene(tmp_path, cars=dict(type="mechanical.train", cars=4, interior=True))

    def rows(key):
        return np.concatenate(
            [
                np.fromfile(tmp_path / "out" / c["file"], "<f4").reshape(-1, 8)
                for c in scene["chunks"]
                if c["prototype"] == "cars/" + key
            ]
        )

    assert rows("lamps")[:, 1] == pytest.approx([35.775])
    assert rows("rear")[:, 1] == pytest.approx([-35.775])
    np.testing.assert_allclose(np.sort(rows("gangway")[:, 1]), [-18, 0, 18])
    assert scene["prototypes"]["cars/windows"]["transmission"] > 0.9
    assert rows("ceiling").shape == (4, 8)


def test_deforming_school_is_shared_and_seekable(tmp_path):
    graph = compile_scene(
        tmp_path, shoal=dict(type="fauna.school", count=501, tail_hz=3.4, strands=True, variants=5)
    )
    assert sum(c["count"] for c in graph["chunks"]) == 501
    assert len(graph["prototypes"]) == 5
    for p in graph["prototypes"].values():
        assert len(p["colors"]) == len(p["vertices"])
        mesh = np.array(p["vertices"])
        t = 0.583
        forward = swim(mesh, p["motion"], t)
        assert abs(forward - mesh).max() > 0.002
        np.testing.assert_allclose(forward[mesh[:, 0] > 0.1], mesh[mesh[:, 0] > 0.1])
        np.testing.assert_array_equal(forward, swim(mesh, p["motion"], t))
        assert np.isfinite(forward).all()


def test_floor_impact_controls_audio_onset(tmp_path):
    src = tmp_path / "world.json"
    src.write_text(
        json.dumps(
            dict(
                version="astrally.world/2",
                seed=44,
                duration=1,
                generators=dict(
                    rock=dict(
                        type="physics.body",
                        mode="dynamic",
                        size_m=[0.5, 0.5, 1],
                        floor_m=0,
                        origin=[0, 0, 1.72625],
                    )
                ),
                sounds=[dict(source="rock", kind="impact", seconds=0.12, frequency=180)],
            )
        )
    )
    build(src, tmp_path / "out")
    scene = load(tmp_path / "out")
    assert scene["sounds"][0]["start"] == pytest.approx(0.5)
    assert query(tmp_path / "out", scene, 0.45, "main")["sounds"] == []
    assert query(tmp_path / "out", scene, 0.51, "main")["sounds"]
    soundtrack(scene, "main", tmp_path / "take.wav", 24, 24)
    with wave.open(str(tmp_path / "take.wav")) as f:
        pcm = np.frombuffer(f.readframes(48000), "<i2").reshape(-1, 2)
        assert not pcm[:24000].any() and pcm[24001:26000].any()
        assert not pcm[30000:].any()


@pytest.mark.parametrize("name", ["station", "school", "japanimation", "cathedral"])
def test_cinema_examples_compile(tmp_path, name):
    recipe = EXAMPLES / f"{name}.json"
    build(recipe, tmp_path)
    data = load(tmp_path)
    assert set(data["cameras"]) == {"main", "close", "reverse"}
    assert data["sounds"]
    for key, p in data["prototypes"].items():
        v = np.array(p["vertices"])
        a, b, c = v[p["faces"]].transpose(1, 0, 2)
        area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        assert (area > 1e-14).all(), key


def test_saved_take_requires_the_same_camera_clock_and_pixels(tmp_path):
    from PIL import Image

    from astrally.movie.project import sha256
    from astrally.procedural.observe import pose
    from astrally.procedural.verification import verify

    graph = compile_scene(tmp_path, marker=dict(type="physics.body", size_m=[1, 2, 1]))
    root = tmp_path / "out"
    take = tmp_path / "take"
    take.mkdir()
    job = dict(camera="main", time=0.5, name="sample")
    request = dict(
        manifest_sha256=sha256(root / "manifest.json"),
        jobs=[job],
        device="cpu",
        width=40,
        height=20,
        subsamples=1,
        fps=24,
        shutter=0.5,
    )
    camera = pose(graph, "main", 0.5)
    matrix = np.eye(4)
    matrix[:3, 3] = -np.array(camera["target"])
    frame = dict(**job, **camera, world_to_clip=matrix.tolist(), exposures=[0.5])
    Image.new("L", (40, 20), 65).save(take / "sample.png")
    (take / "world.blend").write_bytes(b"saved")
    (take / "request.json").write_text(json.dumps(request))
    original = dict(revision=graph["revision"], frames=[frame])
    (take / "captures.json").write_text(json.dumps(original))
    frame["sha256"] = sha256(take / "sample.png")
    report = dict(**original, backend="cycles-cpu", scene_sha256=sha256(take / "world.blend"))
    path = take / "report.json"
    path.write_text(json.dumps(report))
    assert verify(root, take)["flat"] == ["sample"]
    frame["exposures"] = [0.6]
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="mismatch"):
        verify(root, take)
    frame["exposures"] = [0.5]
    path.write_text(json.dumps(report))
    (take / "sample.png").write_bytes(b"different")
    with pytest.raises(ValueError, match="changed capture"):
        verify(root, take)


def test_hybrid_check_replays_proxy_position(tmp_path):
    from astrally.movie.project import sha256
    from astrally.procedural.verification import _hybrid

    for ext in ("png", "exr", "npy"):
        (tmp_path / f"frame-000000.{ext}").write_bytes(b"capture")
    (tmp_path / "world.blend").write_bytes(b"test")
    pin = sha256(tmp_path / "frame-000000.png")
    point = dict(x=48.0, y=16.0, z=2.0, pixels_per_unit=32.0)
    layout = dict(
        fps=24,
        start=0,
        endExclusive=1,
        size=[64, 32],
        objects=dict(body="body/body"),
        scene="world.blend",
        scene_sha256=sha256(tmp_path / "world.blend"),
        blender="test",
        frames=[
            dict(frame=0, beauty=pin, depth=pin, exr=pin, camera="main", proxies=dict(body=point))
        ],
    )
    params = dict(width=64, height=32, fps=24, jobs=[{}])
    world = dict(nodes=dict(body=dict(origin=[0, 0, 0], velocity=[2, 0, 0], hidden=True)))
    matrix = np.eye(4)
    matrix[3, 3] = 2
    frames = [dict(time=0.5, world_to_clip=matrix.tolist(), lens_mm=36)]
    path = tmp_path / "layout.json"
    path.write_text(json.dumps(layout))
    assert _hybrid(tmp_path, params, world, frames) == (1, 0)
    point["x"] += 2
    path.write_text(json.dumps(layout))
    with pytest.raises(ValueError, match="changed projection"):
        _hybrid(tmp_path, params, world, frames)


def test_read_only_queries_during_render(tmp_path, capsys):
    import argparse

    from astrally.harness import cli
    from astrally.harness.runner import locked

    compile_scene(tmp_path, ballast=dict(type="physics.body", size_m=[1, 1, 1]))
    root = tmp_path / "out"
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    with locked(root):
        for command in ("query", "simulate"):
            args = parser.parse_args(["world", command, str(root)])
            assert args.func(args) == 0
            assert json.loads(capsys.readouterr().out)["revision"] == load(root)["revision"]


def test_tracked_vertices_follow_time_not_call_order(tmp_path):
    from astrally.procedural.tracking import track

    root = tmp_path / "out"
    world = compile_scene(
        tmp_path, probe=dict(type="physics.body", size_m=[0.2, 0.2, 0.2], velocity_m_s=[0.5, 0, 0])
    )
    frames = [dict(time=t, world_to_clip=np.eye(4).tolist(), name=str(t)) for t in (1.0, 0.0, 1.0)]
    key = "probe/body/0"
    paths = track(root, world, frames, 200, 200, [key, key + "@0"])
    assert paths[key][0] == paths[key][-1]
    assert paths[key][0]["pixel"] == pytest.approx([150, 100])
    assert paths[key + "@0"][1]["pixel"] == pytest.approx([90, 110])
    with pytest.raises(ValueError, match="invalid vertex"):
        track(root, world, frames, 200, 200, [key + "@8"])
