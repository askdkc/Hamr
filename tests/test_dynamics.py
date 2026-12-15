"""World/2 dynamics, archived references and shared random-access state."""

import json
import math

import pytest
from PIL import Image

from astrally.movie.project import read_json, sha256
from astrally.procedural.compiler import build, load
from astrally.procedural.observe import node_at, query, repair, simulate
from astrally.production.board import freeze


def box(mode="dynamic", **values):
    return dict(type="physics.body", mode=mode, size_m=[1, 1, 1]) | values


def recipe(root, **generators):
    path = root / "world.json"
    path.write_text(
        json.dumps(dict(version="astrally.world/2", duration=2, seed=1, generators=generators))
    )
    return path


def state(root, world, key, t):
    return query(root, world, t, "main", object_id=key + "/body/0")["objects"][0]


def test_impulse_seek_and_geometry_reuse(tmp_path):
    root = tmp_path / "build"
    a = box(origin=[-2, 0, 0], velocity_m_s=[2, 0, 0], gravity_m_s2=0, restitution=1)
    b = box(gravity_m_s2=0, mass_kg=3)
    path = recipe(tmp_path, a=a, b=b)
    revision = build(path, root)["revision"]
    world = load(root)
    assert build(recipe(tmp_path, b=b, a=a), root)["revision"] == revision
    audit = simulate(world, 30)
    assert audit["solver_hz"] == 240
    assert audit["contacts"] == simulate(world, 480)["contacts"]
    assert not audit["defects"]
    (event,) = audit["contacts"]
    assert event["time"] == pytest.approx(0.5)
    assert event["impulse_ns"] == pytest.approx(3)
    assert event["normal"] == [-1, 0, 0]
    for t in (1.75, 0.5, 0.4999, 1.75):
        first = state(root, world, "a", t)
        second = state(root, world, "b", t)
        assert first["velocity"][0] == (2 if t < 0.5 else -1)
        assert second["velocity"][0] == (0 if t < 0.5 else 1)
        assert first["position"] == pytest.approx(node_at(world["nodes"]["a"], t))
    assert audit["end"]["a"] == pytest.approx([-2.5, 0, 0])
    b["mass_kg"] = 1
    path = recipe(tmp_path, a=a, b=b)
    assert build(path, root)["reused"] == ["a"]
    assert state(root, load(root), "a", 1)["velocity"] == [0, 0, 0]


def test_swept_impact_with_static_wall_and_near_filter(tmp_path):
    root = tmp_path / "build"
    path = recipe(
        tmp_path,
        wall=box("static", size_m=[0.01, 1, 1]),
        body=box(
            size_m=[0.01, 0.1, 0.1],
            origin=[-0.05, 0, 0],
            velocity_m_s=[24, 0, 0],
            restitution=1,
            gravity_m_s2=0,
        ),
    )
    build(path, root)
    world = load(root)
    audit = simulate(world, 1)
    assert not audit["defects"]
    (event,) = audit["contacts"]
    assert event["time"] == pytest.approx(0.04 / 24)
    assert audit["end"]["wall"] == [0, 0, 0]
    (item,) = query(root, world, 0.5, "main", near=[-11.97, 0, 0], radius=0.001)["objects"]
    assert item["velocity"] == [-24, 0, 0]


def test_fractional_floor_bounce_and_slide(tmp_path):
    root = tmp_path / "build"
    path = recipe(
        tmp_path,
        ball=box(origin=[0, 0, 2], floor_m=0, restitution=0.5),
        slider=box(origin=[10, 0, 0.5], floor_m=0, friction=0.4, velocity_m_s=[2, 0, 0]),
    )
    build(path, root)
    world = load(root)
    audit = simulate(world)
    hits = [e for e in audit["contacts"] if e["node"] == "ball"]
    t = hits[0]["time"]
    assert t == pytest.approx(math.sqrt(3 / 9.81))
    assert state(root, world, "ball", t)["velocity"][2] == pytest.approx(9.81 * t / 2)
    assert state(root, world, "ball", 1.5 * t)["position"][2] == pytest.approx(0.875)
    assert audit["end"]["ball"][2] == pytest.approx(0.5)
    assert state(root, world, "slider", 0)["velocity"][0] == 2
    assert state(root, world, "slider", 0.25)["velocity"][0] == pytest.approx(2 - 0.4 * 9.81 * 0.25)
    assert state(root, world, "slider", 2)["velocity"][0] == 0
    assert audit["end"]["slider"][0] == pytest.approx(10 + 2 / (0.4 * 9.81), abs=0.005)


@pytest.mark.parametrize("restitution", [0, 0.5])
def test_stack_and_initial_penetration(tmp_path, restitution):
    root = tmp_path / "build"
    build(
        recipe(
            tmp_path,
            low=box(floor_m=0, origin=[0, 0, 0.4]),
            high=box(origin=[0, 0, 2], mass_kg=100, restitution=restitution),
            other=box("proxy", origin=[0, 0, 5]),
        ),
        root,
    )
    world = load(root)
    audit = simulate(world)
    assert set(audit["defects"]) == {"low"}
    assert audit["defects"]["low"]["depth_m"] == pytest.approx(0.1)
    for key, height in (("low", 0.5), ("high", 1.5)):
        assert audit["end"][key][2] == pytest.approx(height)
        assert state(root, world, key, 2)["velocity"] == pytest.approx([0, 0, 0])
    if restitution:
        assert len(audit["contacts"]) > 3
    else:
        assert len(audit["contacts"]) == 3


@pytest.mark.parametrize(
    "bad",
    [
        box("static", velocity_m_s=[1, 0, 0]),
        box("static", floor_m=0),
        box(mass_kg=0),
        box(restitution=1.1),
        box(friction=-1),
        box(gravity_m_s2=-1),
        box("proxy", mass_kg=2),
    ],
)
def test_invalid_bodies(tmp_path, bad):
    with pytest.raises(ValueError):
        build(recipe(tmp_path, bad=bad))


def test_board_go_and_archived_repair(tmp_path):
    art = tmp_path / "art"
    art.mkdir()
    image = art / "pin.png"
    Image.new("RGB", (2, 2)).save(image)
    panel = dict(
        id="main",
        role="shot",
        direction="fixture",
        preserve=["fixture"],
        image=dict(file=image.name, sha256=sha256(image)),
    )
    board = art / "board.json"
    board.write_text(
        json.dumps(
            dict(
                version="astrally.image-board/3",
                author="Astra",
                request="fixture",
                panels=[panel],
                cast={},
            )
        )
    )
    lock = freeze(board)
    digest = read_json(lock)["digest"]
    path = recipe(tmp_path, test=box(floor_m=0))
    source = read_json(path)
    source["board"] = dict(file="art/board.lock.json", sha256=sha256(lock))
    path.write_text(json.dumps(source))
    with pytest.raises(ValueError, match="both"):
        build(path)

    def attest(user, board_sha256=digest):
        go = tmp_path / "go.json"
        go.write_text(
            json.dumps(
                dict(
                    version="astrally.board-go/1",
                    user=user,
                    note="fixture",
                    decision="go",
                    board_sha256=board_sha256,
                )
            )
        )
        source["go"] = dict(file=go.name, sha256=sha256(go))
        path.write_text(json.dumps(source))

    for user, pin in ((" Astra ", digest), ("fixture", "0" * 64)):
        attest(user, pin)
        with pytest.raises(ValueError, match="GO must"):
            build(path)
    attest("fixture")
    source["cameras"] = dict(side=dict(position=[0, -5, 1], target=[0, 0, 1]))
    path.write_text(json.dumps(source))
    with pytest.raises(ValueError, match="missing cameras"):
        build(path)
    source.pop("cameras")
    path.write_text(json.dumps(source))
    out = tmp_path / "repair"
    repair(path, out)
    snapshot = load(out / "build")
    saved = out / "build" / snapshot["archive"] / "art" / "pin.png"
    saved.write_bytes(b"bad")
    with pytest.raises(ValueError, match="stale"):
        load(out / "build")
    image.write_bytes(b"stale")
    with pytest.raises(ValueError, match="stale"):
        build(path)
    report = build(out / "revision-1/world.json")
    assert report["art"]["board_sha256"] == digest
    assert not report["release"]


def test_flush_platform_seam_does_not_block_slide(tmp_path):
    root = tmp_path / "build"
    path = recipe(
        tmp_path,
        box=box(origin=[-1.5, 0, 0.5], velocity_m_s=[1, 0, 0], friction=0, floor_m=0),
        platform=box("static", origin=[0, 0, -0.5]),
    )
    build(path, root)
    world = load(root)
    assert simulate(world)["end"]["box"] == pytest.approx([0.5, 0, 0.5])


def test_swept_render_bounds_include_intermediate_apex_and_endpoint(tmp_path):
    root = tmp_path / "build"
    build(recipe(tmp_path, flight=box(velocity_m_s=[4, 0, 9.81])), root)
    world = load(root)
    track = world["prototypes"]["flight/body"]["motion"]["track"]
    assert [key[0] for key in track] == [0, 1, 2]
    assert track[1][3] == pytest.approx(4.905)
    assert track[-1][1:4] == pytest.approx([8, 0, 0])
