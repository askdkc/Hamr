"""Artist-authored shots do not require an exported Blender stream."""

import json
import math
import os
import struct
from pathlib import Path

import numpy as np
import pytest

from astrally.direct import shot
from astrally.movie.project import sha256


def spec():
    asset = {"file": "actor.astrmesh", "sha256": "0" * 64}
    return dict(
        version="astrally.render/1",
        backend="metal",
        width=960,
        height=1740,
        fps=12,
        pivot=[144, 290, 0],
        yaw=[0, math.degrees(0.38)],
        direction="Upper left key",
        reference={"file": "target.png", "sha256": "1" * 64},
        origin="Dedicated sculpt",
        source=dict(
            kind="astrmesh/1",
            poses=[asset],
            center=[160, 290, 0],
            height_units=580,
            depth_units=600,
        ),
    )


def test_camera_orbit_distinguishes_near_and_far():
    recipe = shot.Recipe.model_validate(spec())

    def project(x, z, i):
        m = np.frombuffer(shot.camera(recipe, recipe.yaw[i]), "<f4").reshape(4, 4)
        return (m @ [x, 290, z, 1] + [1, 1, 0, 0])[0] * 160

    assert project(109, 41, 0) == pytest.approx(109)
    assert project(144, 0, 1) == pytest.approx(144)
    assert project(109, 41, 1) == pytest.approx(126.704477)
    assert project(109, -41, 1) == pytest.approx(96.288999)


def test_default_blender_rejects_implicit_mesh_and_crossed_backend():
    data = spec()
    del data["backend"]
    with pytest.raises(ValueError, match="explicit metal"):
        shot.Recipe.model_validate(data)
    data["source"] = dict(kind="blend", scene={"file": "scene.blend", "sha256": "2" * 64})
    assert shot.Recipe.model_validate(data).backend == "blender"
    with pytest.raises(ValueError, match="cannot consume"):
        shot.Recipe.model_validate(dict(data, backend="metal"))


@pytest.mark.parametrize(
    "update",
    [
        dict(shader="custom.metal"),
        dict(width=65),
        dict(fps=0),
        dict(yaw=[1] * 49),
        dict(yaw=[1] * 29),
        dict(yaw=[float("nan")]),
        dict(yaw=[181]),
        dict(backend="cpu"),
    ],
)
def test_bounded(update):
    with pytest.raises(ValueError):
        shot.Recipe.model_validate({**spec(), **update})


def test_per_pose_length_and_untrusted_path():
    data = spec()
    data["source"]["poses"] *= 3
    with pytest.raises(ValueError, match="one per frame"):
        shot.Recipe.model_validate(data)
    data["source"]["poses"].pop()
    shot.Recipe.model_validate(data)
    data["source"]["poses"][0]["file"] = "../model.astrmesh"
    with pytest.raises(ValueError, match="inside"):
        shot.Recipe.model_validate(data)


def packet():
    return (
        shot.HEADER.pack(b"ASTRM01\0", 3, 1)
        + struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        + struct.pack("<4I", 0, 1, 2, 0)
        + struct.pack("<4f", 0, 0, 1, 1) * 3
        + struct.pack("<4f", 1, 0.5, 0.25, 1) * 3
    )


@pytest.mark.parametrize(
    "offset,payload",
    [
        (0, b"UNKNOWN"),
        (16, struct.pack("<f", float("inf"))),
        (52, struct.pack("<I", 3)),
        (64, struct.pack("<I", 19)),
        (68, struct.pack("<f", 5)),
        (128, struct.pack("<f", 0.3)),
    ],
)
def test_reject_corruption(tmp_path, offset, payload):
    path = tmp_path / "sample.astrmesh"
    data = packet()
    path.write_bytes(data)
    assert shot.mesh(path)[:2] == (3, 1)
    path.write_bytes(data[:offset] + payload + data[offset + len(payload) :])
    with pytest.raises(ValueError):
        shot.mesh(path)
    path.write_bytes(data[:-1])
    with pytest.raises(ValueError, match="length"):
        shot.mesh(path)


def test_no_fallback_or_overwrite(tmp_path: Path, monkeypatch):
    data = spec()
    for item in [data["reference"], data["source"]["poses"][0]]:
        f = tmp_path / item["file"]
        f.write_bytes(packet())
        item["sha256"] = sha256(f)
    recipe = tmp_path / "take.json"
    recipe.write_text(json.dumps(data))
    out = tmp_path / "out"

    def failed(*args):
        raise RuntimeError("no GPU")

    monkeypatch.setattr(shot.character, "draw", failed)
    monkeypatch.setattr(shot, "_blender", lambda *a: pytest.fail("unrequested fallback"))
    with pytest.raises(ValueError, match="conflicts"):
        shot.render(recipe, out, "blender")
    assert not out.exists()
    with pytest.raises(RuntimeError, match="no GPU"):
        shot.render(recipe, out, None)
    assert not (out / "receipt.json").exists()
    with pytest.raises(FileExistsError):
        shot.render(recipe, out, None)
    (tmp_path / "actor.astrmesh").write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        shot.render(recipe, tmp_path / "new", None)


def test_pose_writer(tmp_path):
    from astrally.direct.astrmesh import write_pose

    p = tmp_path / "one.astrmesh"
    data = (
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2, 0]],
        [[[0, 0, 1]] * 3],
        [[[1, 0.5, 0.25]] * 3],
    )
    assert write_pose(p, *data) == sha256(p)
    assert p.read_bytes() == packet()
    with pytest.raises(FileExistsError):
        write_pose(p, *data)
    bad = tmp_path / "bad.astrmesh"
    with pytest.raises(ValueError):
        write_pose(bad, data[0], [[0, 1, 2, 2**32]], *data[2:])
    with pytest.raises(ValueError):
        write_pose(bad, *data[:3], [[[1, 2, 3]] * 3])
    assert not bad.exists()


def test_orbit_packet_reuse_and_pose_changes(tmp_path):
    first, second = tmp_path / "a.astrmesh", tmp_path / "b.astrmesh"
    first.write_bytes(packet())
    second.write_bytes(packet()[:16] + struct.pack("<f", 1.5) + packet()[20:])
    recipe = shot.Recipe.model_validate(dict(spec(), yaw=[0, 1, 2, 3]))
    rows = shot._packets(recipe, [first, first, second, first], tmp_path)
    assert [r["reuse_geometry"] for r in rows] == [False, True, False, False]
    for i, path in enumerate([first, None, second, first]):
        frame = tmp_path / f"{i:03}.bin"
        assert rows[i]["digest"] == sha256(frame)
        assert frame.read_bytes()[16:80] == shot.camera(recipe, i)
        assert frame.read_bytes()[80:] == (path.read_bytes()[16:] if path else b"")


def test_preview_shares_camera_and_assets_without_embedding_recipe(tmp_path, monkeypatch):
    from astrally.direct import preview

    data = spec()
    data["direction"] = "</script><script>untrusted()</script>"
    pose = tmp_path / "actor.astrmesh"
    pose.write_bytes(packet())
    data["source"]["poses"][0]["sha256"] = sha256(pose)
    ref = tmp_path / "target.png"
    ref.write_bytes(b"reference-never-embedded")
    data["reference"]["sha256"] = sha256(ref)
    recipe = tmp_path / "shot.json"
    recipe.write_text(json.dumps(data))
    out = tmp_path / "preview.html"
    with pytest.raises(ValueError, match="install three"):
        preview.export(recipe, out, tmp_path)
    assert not out.exists()
    monkeypatch.setattr(preview, "_runtime", lambda root: "<!-- test runtime -->")
    result = preview.export(recipe, out, tmp_path)
    assert result["sha256"] == sha256(out) and result["release"] is False
    page = out.read_text()
    assert "test runtime" in page and "/* settings */" not in page
    assert "untrusted()" not in page and "reference-never-embedded" not in page
    assert page.count('id="pose0"') == 1 and 'id="pose1"' not in page
    settings = json.loads(page.split("const job = ")[1].split(";")[0])
    assert settings["poses"] == [0, 0] and settings["recipe_sha256"] == sha256(recipe)
    for matrix, angle in zip(settings["matrices"], data["yaw"], strict=True):
        assert struct.pack("<16f", *matrix) == shot.camera(shot.Recipe.model_validate(data), angle)
    with pytest.raises(ValueError, match="already exists"):
        preview.export(recipe, out, tmp_path)
    pose.write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        preview.export(recipe, tmp_path / "new.html", tmp_path)


def test_preview_refuses_modified_runtime(tmp_path):
    from astrally.direct import preview

    (tmp_path / "build").mkdir()
    (tmp_path / "build/three.core.js").write_text("alert(1)")
    with pytest.raises(ValueError, match="expected three"):
        preview._runtime(tmp_path)


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="requires Metal")
def test_metal_reuses_only_adjacent_poses(tmp_path):
    data = dict(spec(), width=128, height=96, pivot=[0, 0, 0], yaw=[0] * 4)
    data["source"].update(center=[0, 0, 0], height_units=3, depth_units=4)
    pins = []
    for i in range(2):
        path = tmp_path / f"{i}.astrmesh"
        path.write_bytes(packet()[:16] + struct.pack("<f", -float(i)) + packet()[20:])
        pins.append(dict(file=path.name, sha256=sha256(path)))
    data["source"]["poses"] = [pins[0], pins[0], pins[1], pins[0]]
    data["reference"] = pins[0]
    recipe = tmp_path / "test.json"
    recipe.write_text(json.dumps(data))
    out = tmp_path / "take"
    shot.render(recipe, out, "metal")
    shot.verify(out)
    assert json.loads((out / "metal/proof.json").read_text())["geometry_uploads"] == 3
    a, b, c, d = [sha256(f) for f in sorted((out / "metal").glob("*.png"))]
    assert a == b == d and a != c
