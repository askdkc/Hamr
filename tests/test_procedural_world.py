"""World/2 invariants independent of installed graphics hardware."""

import argparse
import json
import wave
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from astrally.harness import cli
from astrally.movie.project import read_json, sha256
from astrally.procedural.audio import soundtrack
from astrally.procedural.compiler import build, load
from astrally.procedural.observe import query, repair, simulate
from astrally.procedural.schema import WorldV2

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/procedural"


def recipe(folder, **generators):
    path = folder / "scene.json"
    path.write_text(
        json.dumps(dict(version="astrally.world/2", seed=4, duration=2, generators=generators))
    )
    return path


def body(**kwargs):
    return dict(type="physics.body", size_m=[0.5, 0.5, 1], **kwargs)


def test_world_commands(tmp_path, capsys):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    path = recipe(tmp_path, lead=body())

    def run(*args):
        parsed = parser.parse_args(["world", *map(str, args)])
        assert parsed.func(parsed) == 0
        return json.loads(capsys.readouterr().out)

    schema = run("schema")
    assert schema["world_v2"]["properties"]["version"]["const"] == "astrally.world/2"
    assert schema["world"]["properties"]["version"]["const"] == "astrally.world/1"
    assert run("generate", path, "--plan")["order"] == ["lead"]
    root = tmp_path / "compiled"
    assert not root.exists()
    assert run("generate", path, "--out", root)["instances"] == 1
    assert run("simulate", root)["steps"] == 480
    assert run("query", root, "--time", 1)["objects"][0]["hidden"]


@pytest.mark.parametrize(
    "generators",
    [
        {"a": body(parent="a")},
        {"a": body(parent="b"), "b": body(parent="a")},
        {"a": dict(type="surface.weathering", target="missing")},
        {"a": dict(type="fauna.school", count=0)},
        {"a": dict(type="python.import")},
        {"a": body(origin=[1, float("inf"), 2])},
        {"a": body(misspelled=True)},
    ],
)
def test_invalid_graph(tmp_path, generators):
    with pytest.raises(ValidationError):
        build(recipe(tmp_path, **generators))


def test_instances_are_packed_and_seekable(tmp_path):
    root = tmp_path / "world"
    summary = build(EXAMPLES / "school.json", root)
    assert summary["instances"] >= 100000
    data = load(root)
    chunks = [c for c in data["chunks"] if c["prototype"] == "shoal/fish"]
    assert len(chunks) > 1
    assert sum((root / c["file"]).stat().st_size for c in chunks) == 3200000
    ids = np.concatenate(
        [np.fromfile(root / c["file"], dtype="<f4").reshape(-1, 8)[:, 6] for c in chunks]
    )
    np.testing.assert_array_equal(np.sort(ids), np.arange(100000))

    def fish(t, cam):
        return query(root, data, t, cam, object_id="shoal/fish/90544")["objects"][0]

    now = fish(0.2, "main")
    later = fish(1.2, "main")
    assert now == fish(0.2, "reverse")
    assert later["position"][0] - now["position"][0] == pytest.approx(1.5, abs=2e-6)
    assert now["velocity"][0] == 1.5
    assert data["prototypes"]["shoal/fish"]["lod"]


def test_incremental_cache_and_pins(tmp_path):
    root = tmp_path / "build"
    path = recipe(tmp_path, p=body(), child=body(parent="p"), other=body(origin=[4, 0, 0]))
    base = build(path, root)
    world = load(root)
    assert build(path, root)["revision"] == base["revision"]
    attrs = world["recipe"]
    attrs["cameras"] = {"test": {"position": [0, -4, 1], "target": [0, 0, 0]}}
    path.write_text(json.dumps(attrs))
    assert not build(path, root)["rebuilt"]
    assert world["chunks"] == load(root)["chunks"]
    attrs["generators"]["p"]["origin"] = [1, 0, 0]
    path.write_text(json.dumps(attrs))
    assert build(path, root)["rebuilt"] == ["p", "child"]
    updated = load(root)
    record = updated["chunks"][0]
    (root / record["file"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="invalid instance"):
        load(root)
    build(path, root)
    assert load(root) == updated
    updated["environment"]["power"] = 0
    (root / "manifest.json").write_text(json.dumps(updated))
    with pytest.raises(ValueError, match="changed compiled"):
        load(root)


def test_fixed_step_proxies_and_queries(tmp_path):
    root = tmp_path / "build"
    build(
        recipe(
            tmp_path,
            lead=body(origin=[0, 0, 2], floor_m=0, velocity_m_s=[1, 0, 0]),
            stop=body(origin=[1, 0, 0.5]),
        ),
        root,
    )
    graph = load(root)
    audit = simulate(graph, 240)
    assert audit["contacts"][0] == dict(kind="contact", node="lead", other="stop", time=0.5)
    assert audit["contacts"][1]["kind"] == "floor"
    assert audit["contacts"][1]["time"] == pytest.approx(np.ceil(np.sqrt(3 / 9.81) * 240) / 240)
    assert audit["defects"]["lead/stop"]["depth_m"] == 0.5
    assert audit["end"] == simulate(graph, 120)["end"]
    contact = query(root, graph, 0.75, "main", near=[0.75, 0, 0.5], radius=0.01)["objects"]
    assert len(contact) == 1 and contact[0]["velocity"] == [1, 0, 0]
    assert contact[0]["position"] == [0.75, 0, 0.5]
    with pytest.raises(ValueError, match="outside"):
        query(root, graph, 2.1, "main")


def test_repair_rebuilds_world_without_changing_source(tmp_path):
    path = recipe(
        tmp_path,
        platform=dict(type="transport.station"),
        train=dict(type="mechanical.train", parent="platform", gauge_m=1.2, origin=[1, 0, 0]),
        foot=body(floor_m=0),
    )
    pin = sha256(path)
    result = repair(path, tmp_path / "repair")
    assert sha256(path) == pin and not result["release"]
    assert len(result["revisions"]) == 1 and not result["audit"]["defects"]
    assert set(read_json(tmp_path / "repair/baseline.json")["defects"]) == {
        "train/gauge",
        "train/axis",
        "foot",
    }
    assert read_json(Path(result["revisions"][0]))["generators"]["foot"]["origin"] == [0, 0, 0.5]


def test_weather_reuses_geometry(tmp_path):
    root = tmp_path / "world"
    path = recipe(tmp_path, stone=dict(type="architecture.gothic"))
    build(path, root)
    before = load(root)
    recipe(
        tmp_path,
        stone=dict(type="architecture.gothic"),
        age=dict(type="surface.weathering", target="stone"),
    )
    assert build(path, root)["reused"] == ["stone"]
    wet = load(root)
    assert wet["chunks"] == before["chunks"]
    assert (
        wet["prototypes"]["stone/rib"]["roughness"] < before["prototypes"]["stone/rib"]["roughness"]
    )
    assert wet["prototypes"]["stone/glass0"] == before["prototypes"]["stone/glass0"]


def test_spatial_sound_moves_with_the_scene(tmp_path):
    path = recipe(tmp_path, source=body(origin=[-5, 1, 0], velocity_m_s=[5, 0, 0]))
    doc = read_json(path)
    doc.update(
        cameras=dict(main=dict(position=[0, 0, 0], target=[0, 1, 0])),
        sounds=[dict(source="source", start=0.1, seconds=1.9)],
    )
    path.write_text(json.dumps(doc))
    root = tmp_path / "build"
    build(path, root)
    world = load(root)
    for fps in (24, 120):
        soundtrack(world, "main", tmp_path / f"{fps}.wav", fps * 2, fps)
    assert sha256(tmp_path / "24.wav") == sha256(tmp_path / "120.wav")
    with wave.open(str(tmp_path / "24.wav")) as wav:
        assert wav.getframerate() == 48000 and wav.getnframes() == 96000
        x = np.frombuffer(wav.readframes(96000), "<i2").reshape(-1, 2)
        assert not x[:4800].any()
        assert np.abs(x[:24000]).sum(axis=0).argmax() == 0
        assert np.abs(x[-24000:]).sum(axis=0).argmax() == 1


def test_sculta_inputs_are_pinned(tmp_path):
    spec = read_json(EXAMPLES / "japanimation.json")["generators"]["seat"]
    (tmp_path / "seat.sculta").write_text("changed")
    with pytest.raises(ValueError, match="stale"):
        build(recipe(tmp_path, seat=spec))
    spec["source"]["file"] = "../seat.sculta"
    with pytest.raises(ValidationError):
        WorldV2.model_validate(read_json(recipe(tmp_path, seat=spec)))


def test_separating_contact_and_landing(tmp_path):
    root = tmp_path / "compiled"
    build(
        recipe(tmp_path, ball=body(origin=[0, 0, 0.5], velocity_m_s=[0, 0, 4.905], floor_m=0)), root
    )
    world = load(root)
    assert query(root, world, 0, "main")["objects"][0]["velocity"][2] == 4.905
    assert [c["time"] for c in simulate(world)["contacts"]] == [0, 1]


def test_collision_between_ticks(tmp_path):
    root = tmp_path / "compiled"
    thin = dict(type="physics.body", size_m=[0.01, 0.01, 0.01])
    build(
        recipe(tmp_path, a=thin, b=dict(**thin, origin=[-0.05, 0, 0], velocity_m_s=[24, 0, 0])),
        root,
    )
    world = load(root)
    for hz in (240, 480):
        overlap = simulate(world, hz)["defects"]["a/b"]
        assert overlap["depth_m"] == pytest.approx(0.01)
        assert overlap["time"] == pytest.approx(1 / 480)


def test_partial_frame_pads_audio(tmp_path):
    path = recipe(tmp_path, source=body())
    data = read_json(path)
    data.update(duration=1.013, sounds=[dict(seconds=2, source="source")])
    path.write_text(json.dumps(data))
    root = tmp_path / "build"
    build(path, root)
    soundtrack(load(root), "main", tmp_path / "master.wav", 25, 24)
    with wave.open(str(tmp_path / "master.wav")) as wav:
        samples = np.frombuffer(wav.readframes(50000), "<i2").reshape(-1, 2)
        assert len(samples) == 50000 and samples.any()
        assert not samples[48624:].any()


def test_repair_rolls_back_if_a_surviving_defect_worsens(tmp_path):
    path = recipe(
        tmp_path,
        a=body(origin=[0, 0, -0.5], floor_m=0, velocity_m_s=[0, 0, 4]),
        b=body(origin=[0, 0, 1.4]),
    )
    out = tmp_path / "review"
    with pytest.raises(ValueError, match="repair rejected"):
        repair(path, out)
    assert load(out / "build")["revision"] == read_json(out / "baseline.json")["revision"]
    assert (out / "reconstruction.json").exists()


def test_no_duplicate_final_samples():
    from astrally.procedural.observe import sample_count

    assert sample_count(31 / 30, 30) == 31
    assert sample_count(31 / 30, 240) == 248
    assert sample_count(1.013, 24) == 25


def test_population_sweep_matches_sampled_extents(tmp_path):
    from astrally.procedural.runtime import sample
    from astrally.procedural.sweep import sweep

    root = tmp_path / "build"
    path = recipe(tmp_path, group=dict(type="fauna.school", count=80, velocity_m_s=[-1, 2, 1]))
    build(path, root)
    scene = load(root)
    checked = sweep(root, scene, 30, "cpu")["group/fish"]
    rows = np.concatenate(
        [np.fromfile(root / c["file"], "<f4").reshape(-1, 8) for c in scene["chunks"]]
    )
    states = np.stack(
        [sample(rows, scene["prototypes"]["group/fish"], {}, i / 30) for i in range(61)]
    )
    assert checked["instances"] == 80 and checked["samples"] == 61
    np.testing.assert_allclose(checked["minimum_m"], states[:, :, :3].min(axis=(0, 1)))
    np.testing.assert_allclose(checked["maximum_m"], states[:, :, :3].max(axis=(0, 1)))


def test_snapshot_camera_does_not_recompile_world(tmp_path, monkeypatch):
    from astrally.procedural.cli import _captures

    root = tmp_path / "build"
    build(recipe(tmp_path, stage=body()), root)
    world = load(root)
    view = tmp_path / "eye.json"
    view.write_text(
        json.dumps(dict(seconds=0.725, camera=dict(position=[1, 0, 1], target=[2, 1, 1])))
    )
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    args = parser.parse_args(["world", "inspect", str(root), "--view", str(view)])

    def capture(source, out, jobs, **kwargs):
        assert jobs == [dict(name="view-000", camera="__view", time=0.725)]
        assert kwargs["override"]["position"] == [1, 0, 1]
        out.mkdir()
        return {}

    monkeypatch.setattr("astrally.procedural.render.render", capture)
    assert not _captures(args, world, "main")["release"]
    assert load(root) == world
