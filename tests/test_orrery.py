"""Exercise the actual Solstice recipe, its asset pins and the world compiler."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from astrally.harness.contracts import World
from astrally.harness.orrery import create
from astrally.harness.runner import _mesh, plan
from astrally.movie.project import read_json


@pytest.fixture(scope="module")
def recipe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return create(tmp_path_factory.mktemp("solstice") / "source")


def test_repeatable_self_contained_recipe(recipe: Path, tmp_path: Path) -> None:
    other = create(tmp_path / "copy")
    assert recipe.name == "world.json"
    assert other.read_bytes() == recipe.read_bytes()
    world = World.model_validate(read_json(recipe))
    for model in world.models.values():
        asset = model.mesh
        assert asset is not None and model.geometry == "mesh"
        assert not Path(asset.file).is_absolute()
        _mesh(asset.resolve(recipe.parent))
        asset.resolve(other.parent)
    # No overwrite path, including an already populated sibling directory.
    with pytest.raises(FileExistsError):
        create(other.parent)
    assert other.read_bytes() == recipe.read_bytes()


def test_camera_cuts_relighting_and_finished_surfaces(recipe: Path) -> None:
    world = World.model_validate(read_json(recipe))
    assert (world.width, world.height, world.fps, world.samples) == (960, 540, 24, 16)
    assert [(s.start, s.end, s.camera) for _, s in world.timeline()] == [
        (0, 36, "macro"),
        (36, 96, "reveal"),
    ]
    assert world.cameras["macro"].lens_mm > world.cameras["reveal"].lens_mm
    for camera in world.cameras.values():
        assert camera.ease and camera.position_end != camera.position
        assert camera.f_stop > 0 and camera.focus_m and camera.end_focus_m
    assert world.materials["sun"].emission > 0
    assert {"key", "fill", "rim"} <= world.lights.keys()
    assert world.finish.bloom > 0 and world.finish.denoise
    assert world.score is not None
    assert any(note.frame == 36 and note.voice == "glass" for note in world.score.notes)
    assert all(0 <= note.frame < 96 for note in world.score.notes)


def test_motion_uses_one_rigid_planet_carrier(recipe: Path) -> None:
    world = World.model_validate(read_json(recipe))
    body = world.models["ocean"]
    fixed = world.models["helios"]
    assert body.position == fixed.position
    assert any(body.spin_degrees_s) and not any(fixed.spin_degrees_s)
    for name in ("luna", "latitude", "counterpoise"):
        member = world.models[name]
        assert (member.position, member.rotation_degrees, member.spin_degrees_s) == (
            body.position,
            body.rotation_degrees,
            body.spin_degrees_s,
        )
    # Mesh coordinates encode the eccentric offset, so spin produces revolution.
    assert body.mesh is not None
    vertices = read_json(body.mesh.resolve(recipe.parent))["vertices"]
    center = [(min(axis) + max(axis)) / 2 for axis in zip(*vertices, strict=True)]
    assert math.hypot(*center[:2]) == pytest.approx(0.13)
    assert world.models["nodes"].spin_degrees_s[2] * world.models["ecliptic"].spin_degrees_s[2] < 0


def test_runtime_plan_finds_every_packet_and_rejects_corrupted_data(tmp_path: Path) -> None:
    path = create(tmp_path / "instrument")

    def tools() -> tuple[str, dict[str, str]]:
        return "not-launched", dict(numpy="fixture", ffprobe="fixture", ffmpeg="fixture")

    _, assets, world, _ = plan(path, True, None, tools)
    assert world["end"] == 96
    assert set(assets) == {row["mesh"] for row in world["models"].values()}
    packet = path.parent / read_json(path)["models"]["ocean"]["mesh"]["file"]
    packet.write_bytes(packet.read_bytes() + b" ")
    with pytest.raises(ValueError, match="stale or missing input"):
        plan(path, True, None, tools)


def test_reveal_frames_keep_the_crown_and_whole_foot(recipe: Path) -> None:
    """Check the nearest foot and tallest finial against Blender's 36 mm gate."""
    world = World.model_validate(read_json(recipe))
    camera = world.cameras["reveal"]
    assert camera.position_end is not None and camera.target_end == camera.target
    plate = world.models["plinth"].mesh
    finial = world.models["gimbal_crowns"]
    assert finial.mesh and plate
    radius = max(
        math.hypot(x, y) for x, y, _ in read_json(plate.resolve(recipe.parent))["vertices"]
    )
    top = finial.position[2] + max(
        p[2] for p in read_json(finial.mesh.resolve(recipe.parent))["vertices"]
    )
    gate = camera.lens_mm * world.width / (36 * world.height)
    for eye in (camera.position, camera.position_end):
        distance = math.hypot(*eye[:2])
        pitch = math.atan2(camera.target[2] - eye[2], distance)
        foot = math.atan2(-eye[2], distance - radius)
        crown = math.atan2(top - eye[2], distance)
        assert gate * math.tan(pitch - foot) < 0.47
        assert gate * math.tan(crown - pitch) < 0.47


def test_inner_yokes_meet_the_stationary_polar_axle(recipe: Path) -> None:
    world = World.model_validate(read_json(recipe))
    for name in ("nodes", "ecliptic"):
        hoop = world.models[name]
        assert hoop.mesh
        vertices = read_json(hoop.mesh.resolve(recipe.parent))["vertices"]
        angle = math.radians(hoop.rotation_degrees[0])
        # Subsequent Z rotation leaves distance from the polar axis unchanged.
        radius = min(
            math.hypot(x, y * math.cos(angle) - z * math.sin(angle)) for x, y, z in vertices
        )
        assert radius < 0.004
