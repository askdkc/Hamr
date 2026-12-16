"""Artwork, contour, motion and disocclusion tests for direct sakuga."""

import argparse
import json
import shutil

import numpy as np
import pytest
from PIL import Image

from astrally.direct import cli, parts, sakuga, temporal_quality, world
from astrally.direct.sakuga_render import Renderer
from astrally.direct.sakuga_rig import (
    Master,
    Vertex,
    _dual,
    cage,
    check_pose,
    correct,
    register,
    skin,
)
from astrally.movie.project import read_json, sha256

native = pytest.mark.skipif(not shutil.which("c++"), reason="C++ required")


def args(*argv):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    return parser.parse_args(["direct", *map(str, argv)])


def dump(path, data):
    path.write_text(json.dumps(data))
    return path


def master(**options):
    data = dict(
        character="lead",
        world_sha256="0" * 64,
        start=0,
        endExclusive=4,
        drawings=[dict(frame=0, parts="parts", sha256="1" * 64)],
        joints=["a", "b", "c", "d"],
        faces=[[0, 1, 2], [0, 2, 3]],
    )
    return Master.model_validate({**data, **options})


def test_dual_quaternion_and_half_turn():
    unit = np.eye(4)[:3]
    transform = np.array([[-1.0, 0, 0, 1], [0, -1, 0, 2], [0, 0, 1, 0]])
    dq = _dual(transform, unit)
    p = Vertex(position_m=[1.0, 0.0, 0.0], weights={"left": 0.6, "right": 0.4})
    np.testing.assert_allclose(skin(p, dict(left=dq, right=-dq)), [0, 2, 0], atol=1e-9)
    p.weights = {"left": 0.5, "right": 0.5}
    np.testing.assert_allclose(
        skin(
            p,
            dict(
                left=_dual(unit, unit), right=_dual(transform * np.array([1.0, 1.0, 1.0, 0]), unit)
            ),
        ),
        [0, 1, 0],
        atol=1e-9,
    )


def test_pose_view_and_exposure():
    model = master(
        shapes=dict(
            elbow=dict(kind="pose", joints=["a", "b", "c"], center_deg=90, delta_px={"a": [1, 0]}),
            angle=dict(kind="view", joints=["a"], center_deg=0, delta_px={"c": [1, 0]}),
            lip=dict(
                kind="art",
                strength=[dict(frame=0, value=0.0), dict(frame=1, value=1.0)],
                exposure_ticks=5,
                delta_px={"d": [0, 2]},
            ),
        )
    )
    model.validate_mesh()
    xy = {"a": [0, 0], "b": [10, 0], "c": [10, 10], "d": [0, 10]}
    row = dict(
        tick_120=0,
        characters=dict(lead=dict(joints={k: [*v, 1] for k, v in xy.items()}, drawing_px=xy)),
        nodes={"a": np.eye(4)[:3]},
        camera=dict(position=[0, 0, 1]),
    )
    pose, weights = cage(model, dict(row, tick_120=4), row, 24)
    assert weights == {"elbow": 1, "angle": 1, "lip": 0}
    assert pose[:, 0].tolist() == [1, 10, 11, 0]
    assert cage(model, dict(row, tick_120=5), row, 24)[0][3, 1] == 12


def test_inverse_curve_and_fold():
    model = master(
        strokes={"eye": dict(part="eye", weight=10)},
        drawings=[
            dict(frame=0, parts="parts", sha256="1" * 64, contours={"eye": [[6, 4], [7, 4]]})
        ],
        fixed=["a", "d"],
    )
    faces = model.validate_mesh()
    bind = np.array([[0, 0, 1], [10, 0, 2], [10, 10, 2], [0, 10, 1]], float)
    basis = {"eye": register([[6, 4], [7, 4]], bind, faces)}
    pose = bind.copy()
    curves, errors = correct(model, basis, pose, {"eye": np.array([[7, 4], [8, 4]])})
    assert 0 < errors["eye"] < 1 and curves["eye"][0, 0] > 6
    np.testing.assert_array_equal(pose[[0, 3]], bind[[0, 3]])
    with pytest.raises(ValueError, match="Folded"):
        check_pose(bind[[0, 2, 1, 3]], faces)
    with pytest.raises(ValueError, match="outside"):
        register([[20, 30]], bind, faces)
    with pytest.raises(ValueError, match="indices"):
        master(faces=[[0, 1, -1]]).validate_mesh()


@native
def test_depth_and_hidden_surface():
    model = master(
        joints=list("abcdefgh"),
        faces=[[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]],
        charts=dict(front=["arm"], back=["lining"]),
        face_charts=["front"] * 2 + ["back"] * 2,
    )
    renderer = Renderer([8, 8], model, model.validate_mesh(), None, None)
    rect = np.array([[0, 0, 1], [8, 0, 1], [8, 8, 1], [0, 8, 1]], float)
    bind = np.vstack([rect, rect * [1, 1, 2]])
    textures = {
        name: (np.full((8, 8, 4), 255, np.uint8), np.full((8, 8), i, np.uint32))
        for i, name in enumerate(["front", "back"], 1)
    }
    renderer.draw(bind, bind, textures)
    assert (renderer.ids == 1).all()
    moved = bind.copy()
    moved[:4, 0] += 4
    renderer.draw(moved, bind, textures)
    assert (renderer.ids[:, :4] == 2).all() and (renderer.ids[:, 4:] == 1).all()
    assert (renderer.depth[:, :4] == 2).all()


@native
@pytest.mark.parametrize("pitch", [None, 4, 5])
def test_native_take(tmp_path, pitch):
    corners = dict(a=(-0.5, 0.5), b=(0.5, 0.5), c=(0.5, -0.5), d=(-0.5, -0.5))
    nodes = {
        name: dict(position=[[dict(frame=0, value=x), dict(frame=3, value=x + 0.1)], y, 0])
        for name, (x, y) in corners.items()
    }
    stage = tmp_path / "stage"
    scene = dict(
        intent="test",
        size=[32, 32],
        fps=24,
        start=0,
        endExclusive=4,
        nodes=nodes,
        camera=dict(name="Camera", position=[0, 0, 1], target=[0, 0, 0], lens_mm=36),
        characters=dict(lead=dict(anchor="a", joints=list(nodes))),
    )
    world.command(args("world", dump(tmp_path / "scene.json", scene), stage, "--native", 120))
    drawings = []
    for f in [0, 2]:
        im = Image.new("RGBA", (32, 32))
        im.paste((42, 80, 91, 255), (5, 5, 28, 28))
        im.putpixel((11, 8), (18, 255, 66, 128 + f))
        source = tmp_path / f"{f}.png"
        im.save(source)
        guide = dump(
            tmp_path / f"guide{f}.json",
            dict(
                character="lead",
                ideals=[
                    dict(
                        frame=f,
                        path=source.name,
                        sha256=sha256(source),
                        approved_by="test",
                        protect="ink",
                    )
                ],
            ),
        )
        sheet = dict(
            guide=guide.name,
            frame=f,
            parts=[
                dict(name="face", joint="a", pivot=[0, 0]),
                dict(
                    name="eye",
                    joint="b",
                    pivot=[20, 0],
                    polygon=[[7, 6], [18, 6], [18, 12], [7, 12]],
                ),
            ],
        )
        folder = tmp_path / f"parts{f}"
        parts.command(args("parts", dump(tmp_path / f"s{f}.json", sheet), folder))
        drawings.append(
            dict(
                frame=f,
                parts=folder.name,
                sha256=sha256(folder / "report.json"),
                contours={"lid": [[8 + f, 8], [15 + f, 8]]},
            )
        )
    body = None
    if pitch == 5:
        section = dump(
            tmp_path / "body.json",
            dict(
                character="lead",
                parts=[dict(name="head", sections=[[0, 0, 0, 8, 4], [18, 0, 0, 6, 3]])],
            ),
        )
        body = dict(
            path=section.name,
            sha256=sha256(section),
            surfaces={"eye": "head", "face": "head"},
            scale=1,
        )
    data = master(
        body=body,
        world_sha256=sha256(stage / "report.json"),
        drawings=drawings,
        material_pitch=pitch,
        strokes=dict(lid=dict(part="eye", width=1)),
    )
    recipe = dump(tmp_path / "master.json", data.model_dump(by_alias=True))
    takes = []
    for rate in [60, 120]:
        out = tmp_path / f"take{rate}"
        params = args(
            "sakuga", recipe, out, "--world", stage, "--native", rate, "--temporal", "cpu"
        )
        result = sakuga.command(params)
        assert result["review"] == "pending" and result["interpolated_frames"] == 0
        takes.append(read_json(out / "report.json")["frames"])
        assert temporal_quality.measure(out)["parts"]["eye"]["updates"] > 1
        for frame in (0, rate // 12):
            assert takes[-1][frame]["temporal"]["history_pixels"] == 0
            actual = Image.open(out / "frames" / f"frame-{frame:06d}.png")
            np.testing.assert_array_equal(
                actual, Image.open(tmp_path / ("0.png" if frame == 0 else "2.png"))
            )
        assert takes[-1][2]["temporal"]["history_pixels"] > 0
        with pytest.raises(FileExistsError):
            sakuga.command(params)
    assert [r["sha256"] for r in takes[0]] == [r["sha256"] for r in takes[1][::2]]
    if pitch == 5:
        assert result["body_sha256"] == sha256(section)
        with np.load(out / "temporal/frame-000000.npz") as archive:
            assert 0 < archive["depth_m"][10, 10] < 1
        section.write_text("{}")
        with pytest.raises(ValueError, match="Changed"):
            sakuga.command(args("sakuga", recipe, tmp_path / "bad", "--world", stage))
        return
    (tmp_path / "parts0/eye.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed"):
        sakuga.command(args("sakuga", recipe, tmp_path / "bad", "--world", stage))
    assert not (tmp_path / "bad").exists()


def test_temporal_archive_equivalent(tmp_path):
    from PIL import ImageFilter

    from astrally.direct.temporal import _archive, _ink

    rng = np.random.default_rng(401)
    gray = Image.fromarray(rng.integers(0, 255, (128, 192), dtype=np.uint8))
    parts = rng.integers(0, 5, (128, 192), dtype=np.uint32)
    expected = (
        np.asarray(gray.filter(ImageFilter.MaxFilter(3)))
        - np.asarray(gray.filter(ImageFilter.MinFilter(3)))
        > 32
    ) & (parts != 0)
    ink = _ink(gray, parts)
    np.testing.assert_array_equal(ink, expected)
    for filename in ["a", "b"]:
        path = tmp_path / filename
        _archive(path, line_art=ink, object_id=parts, tick_120=240)
        with np.load(path, allow_pickle=False) as data:
            assert data["tick_120"] == 240
            np.testing.assert_array_equal(data["line_art"], expected)
            np.testing.assert_array_equal(data["object_id"], parts)
    assert sha256(tmp_path / "a") == sha256(tmp_path / "b")


def test_contour_matches_respect_material():
    from astrally.direct.sakuga_landmarks import silhouette

    a = np.zeros((100, 100, 4), np.uint8)
    a[10:50, 10:50] = 255
    b = np.roll(a, 4, axis=1)
    first = (a, (a[:, :, 3] > 0).astype(np.uint32))
    second = (b, (b[:, :, 3] > 0).astype(np.uint32))
    args = (np.zeros((1, 3)), np.array([[4.0, 0, 0]])), np.zeros(2, dtype=int)
    x, y, _ = silhouette(first, second, *args)
    np.testing.assert_allclose(y - x, np.tile([4, 0], (len(x), 1)))
    assert silhouette(first, (b, second[1] * 2), *args) is None


def test_limb_backing_requires_enclosed_material():
    from types import SimpleNamespace

    from astrally.direct.sakuga_domain import Domain

    ids = np.zeros((40, 40), np.uint32)
    ids[3:37, 3:37] = 1
    ids[9:11, 15:19] = 0
    ids[:18, 25:27] = 0
    ids[27:30, 23:26] = 0
    ids[26, 23:26] = 2
    tex = np.full((40, 40, 4), 210, np.uint8)
    tex[:, :, 3] = np.where(ids, 255, 0)
    domain = Domain(tex, 5, np.array([[10, 10, 1]], float), [0], {})
    domain.sections = {"hand": np.array([[11.0, 10.0]])}
    rig = SimpleNamespace(limbs=[SimpleNamespace(parts=["hand"])])
    result, total = domain.backing(rig, {"all": (tex, ids)}, dict(hand=1, sleeve=2))
    assert total == 8 and tex[9, 15, 3] == 0
    color, owners = result["all"]
    assert owners[9, 15] == 1 and color[9, 15, 3] == 255
    assert owners[9, 25] == 0 and owners[28, 24] == 0


def test_angular_selection_uses_relative_directions():
    model = master(
        material_pitch=6,
        limbs=[dict(chain=["a", "b", "c"], parts=["arm"], blend_px=8, select_by_angle=True)],
    )
    with pytest.raises(ValueError, match="body"):
        model.validate_mesh()
    q = np.array([[0.0, 0.0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]])
    assert sakuga._angular_distance(model, q, q + 1) == pytest.approx(0)
    assert sakuga._angular_distance(model, q, q[[0, 1, 3, 2]]) > 0
