"""Static background reconstruction and held-out camera checks."""

import argparse
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.direct import atlas
from astrally.direct.hybrid import Layout
from astrally.docs.japanimation import from_source, plan
from astrally.docs.production import production_root
from astrally.movie.project import read_json, sha256
from astrally.procedural import cli
from astrally.procedural.compiler import build
from astrally.procedural.verification import verify


def plates(root: Path, perspective=True):
    # A plane at z=2 and a camera translating by exactly one pixel per exposure.
    rows = []
    for frame in (10, 11, 12):
        offset = frame - 10
        path = root / f"frame-{frame:06d}.png"
        rgb = np.zeros((4, 8, 3), dtype=np.uint8)
        rgb[:, :, 0] = np.arange(8) + offset
        Image.fromarray(rgb).save(path)
        np.save(path.with_suffix(".npy"), np.full((4, 8), 2, np.float32))
        focal = 2 if perspective else 1
        projection = [[focal, 0, 0, -offset * focal], [0, focal, 0, 0], [0, 0, 1, 0]]
        rows.append(
            dict(
                frame=frame,
                camera="main",
                proxies={},
                beauty=sha256(path),
                depth=sha256(path.with_suffix(".npy")),
                exr="a" * 64,
                calibration=dict(
                    perspective=perspective, projection=projection, clip_start=0.1, clip_end=100
                ),
            )
        )
    layout = dict(
        fps=24,
        start=10,
        endExclusive=13,
        size=[8, 4],
        objects={},
        scene="set.blend",
        scene_sha256="b" * 64,
        blender="test",
        frames=rows,
    )
    (root / "layout.json").write_text(json.dumps(layout))
    return argparse.Namespace(layout=root, out=root / "review", views=2, holdout=[11])


@pytest.mark.parametrize("perspective", [True, False])
def test_reconstruction_does_not_see_holdout(tmp_path, perspective):
    args = plates(tmp_path, perspective)
    atlas.command(args)
    report = read_json(args.out / "report.json")
    assert report["selected"] == report["candidates"] == [10, 12]
    assert report["covisibility"] == [[1, 0.75], [0.75, 1]]
    assert report["points"] == 64
    first, middle, last = report["frames"]
    assert first["coverage"] == last["coverage"] == 0.75  # no self-copy
    assert middle["coverage"] == 1 and middle["mean_max_rgb_error"] == 0
    binary = (args.out / "world.ply").read_bytes().split(b"end_header\n")[1]
    points = np.frombuffer(binary, dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3), ("f", "<i4")])
    np.testing.assert_allclose(points[32]["xyz"], [2.5, 0.5, 2])
    assert set(points["f"]) == {10, 12}
    with pytest.raises(FileExistsError):
        atlas.command(args)

    # Alter both reserved buffers and their pins. Only evaluation should change.
    path = tmp_path / "frame-000011.png"
    Image.new("RGB", (8, 4), "red").save(path)
    depth = np.full((4, 8), 2, np.float32)
    depth[0, :4] = 1
    depth[0, 4:] = 1e10
    np.save(path.with_suffix(".npy"), depth)
    layout = read_json(tmp_path / "layout.json")
    layout["frames"][1].update(beauty=sha256(path), depth=sha256(path.with_suffix(".npy")))
    (tmp_path / "layout.json").write_text(json.dumps(layout))
    args.out = tmp_path / "changed"
    atlas.command(args)
    changed = read_json(args.out / "report.json")
    assert changed["cloud_sha256"] == report["cloud_sha256"]
    row = changed["frames"][1]
    assert row["preview_sha256"] == middle["preview_sha256"]
    assert row["projection_sha256"] == middle["projection_sha256"]
    assert row["extra"] == row["depth_conflict"] == 4
    assert row["mean_max_rgb_error"] > 200
    issues = np.array(Image.open(args.out / "difference" / path.name))
    assert issues[0, 0].tolist() == [255, 128, 0]
    assert issues[0, 7].tolist() == [0, 192, 255]


def test_greedy_coverage_needs_a_mutual_connection():
    matrix = np.array(
        [
            [1, 0.9, 0.7, 0.1, 0],
            [0.9, 1, 0.4, 0.1, 0],
            [0.7, 0.4, 1, 0.2, 0],
            [0.3, 0.1, 0.2, 1, 0],
            [0, 0, 0, 0, 1],
        ]
    )
    assert atlas.select(matrix, 5) == [0, 2, 3, 1]
    assert atlas.select(matrix, 2) == [0, 2]


def test_border_guard_uses_an_independent_connected_camera():
    matrix = np.full((4, 4), 0.8)
    matrix[3, :3] = 0.1
    np.fill_diagonal(matrix, 1)
    border = np.ones_like(matrix)
    np.fill_diagonal(border, 0)
    border[0, 1] = 0.1
    border[0, 2] = 0.9
    initial = [0, 1]
    repaired = atlas._guard_borders(matrix, border, initial)
    assert len(repaired) == 2 and 2 in repaired and 3 not in repaired
    assert initial == [0, 1]
    border[0, 1] = 1
    assert atlas._guard_borders(matrix, border, initial) == initial


def test_border_visibility_respects_camera_bounds_and_never_uses_self():
    views = []
    for offset in (0, 0, 24):
        camera = np.eye(3, 4)
        camera[0, 3] = offset
        views.append(atlas.View(len(views), camera, True, 0.1, 20, np.full((4, 8), 2)))
    border = atlas._border_visibility(views, [8, 4], 1)
    np.testing.assert_array_equal(border, [[0, 1, 0], [1, 0, 0], [0, 0, 0]])


def test_silhouette_color_ignores_excluded_cloud_and_target_depth():
    z = np.full((6, 8), 2.0)
    z[:, 4:] = 0
    rgb = np.full((6, 8, 3), 20, dtype=np.uint8)
    rgb[:, 4:] = 200
    sources = [
        atlas.Cloud.from_view(atlas.View(i, np.eye(3, 4), True, 0.1, 20, z, z == 0), rgb)
        for i in (1, 2)
    ]
    camera = np.eye(3, 4)
    camera[0, 3] = 0.5
    target = atlas.View(3, camera, True, 0.1, 20, z.copy(), z == 0)
    first, depth = atlas.preview(target, sources)
    assert 20 < first[2, 4, 0] < 200
    target.depth[:] = 10
    target.sky = None
    replacement = atlas.Cloud.from_view(target, np.full_like(rgb, 255))
    second, again = atlas.preview(target, [*sources, replacement])
    np.testing.assert_array_equal(first, second)
    np.testing.assert_array_equal(depth, again)


def test_isolated_specks_are_limited_without_erasing_branch_tips():
    rgba = np.full((7, 9, 4), [60, 80, 40, 255], np.uint8)
    rgba[1, 1, :3] = 255
    rgba[3, 1, :3] = 0
    rgba[2:5, 4, :3] = 0
    rgba[3, 7, :3] = 255
    uncertain = np.ones((7, 9), bool)
    uncertain[:, 7] = False
    atlas._reject_isolated(rgba, uncertain)
    assert rgba[1, 1].tolist() == [68, 88, 48, 255]
    assert rgba[3, 1].tolist() == [52, 72, 32, 255]
    assert not rgba[2:5, 4, :3].any()
    assert np.all(rgba[3, 7] == 255)
    assert np.all(rgba[:, :, 3] == 255)


def test_border_uses_original_area_samples_without_propagating_a_stripe():
    rgba = np.zeros((8, 128, 4), np.uint8)
    rgba[:, 4:] = [20, 20, 20, 255]
    rgba[:, 4, :3] = 200
    raw = rgba.copy()
    display = atlas._presentation(rgba, np.ones((8, 128)))
    assert np.array_equal(raw, rgba)
    assert np.array_equal(display[:, 4:], rgba[:, 4:])
    assert np.all(display[:, :4, 3] == 255)
    assert np.all(display[:, 0, :3] == 80)  # Direct mean of columns 4–6.
    assert np.all(display[:, 3, :3] == 200)


def test_sky_opening_uses_interior_sky_instead_of_repeating_the_foreground():
    rgba = np.full((16, 256, 4), [180, 205, 240, 255], np.uint8)
    depth = np.full((16, 256), np.inf)
    rgba[:, 52:54, :3] = 25
    depth[:, 52:54] = 3
    rgba[:, 54:60] = 0
    display = atlas._presentation(rgba, depth)
    assert np.all(display[:, 52:54, :3] == 25)
    assert np.array_equal(display[:, 54:60], rgba[:, 60:66])
    assert np.isinf(depth[:, 54:60]).all()


def test_nearer_surface_wins_and_sky_stays_transparent():
    view = atlas.View(5, np.eye(3, 4), True, 0.1, 100, np.ones((1, 2)))
    points = np.array([[1, 1, 2], [0.5, 0.5, 1], [0, 0, -1], [150, 50, 100], [0, 0, 0.01]])
    colors = np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255], [99, 99, 99], [1, 1, 1]])
    rgba, z = atlas.preview(view, [atlas.Cloud(4, points, colors)])
    assert rgba.tolist() == [[[0, 255, 0, 255], [0, 0, 0, 0]]]
    assert z[0, 0] == 1 and np.isinf(z[0, 1])


def test_sky_is_directional_and_never_a_surface_or_a_self_sample():
    matrix = np.eye(3, 4)
    depth = np.array([[2.0, 0, 0, 0]])
    source = atlas.View(1, matrix, True, 0.1, 20, depth, depth == 0)
    rgb = np.array([[[10, 5, 7], [90, 90, 90], [90, 90, 90], [90, 90, 90]]], np.uint8)
    cloud = atlas.Cloud.from_view(source, rgb)
    assert cloud.points.shape == (1, 3)
    assert not atlas.preview(source, [cloud])[0].any()
    camera = matrix.copy()
    camera[0, 3] = 2
    target = atlas.View(2, camera, True, 0.1, 20, depth)
    rgba, z = atlas.preview(target, [cloud])
    assert rgba[0, 1, :3].tolist() == [10, 5, 7]
    assert z[0, 1] == 2
    assert rgba[0, 3].tolist() == [90, 90, 90, 255] and np.isinf(z[0, 3])
    camera[0, 2] = -1  # Principal point shift moves both sky and foreground.
    rgba, z = atlas.preview(target, [cloud])
    assert z[0, 0] == 2 and not rgba[0, 3].any()


def test_subpixel_translation_blends_neighbors_without_depth_averaging():
    colors = np.array([[100, 20, 40], [0, 20, 40]], np.uint8)
    points = np.array([[1, 1, 2], [3, 1, 2]])
    cloud = atlas.Cloud(0, points, colors)
    camera = np.eye(3, 4)
    target = atlas.View(3, camera, True, 0.1, 10, np.zeros((1, 3)))
    for shift in (0.25, 0.49, 0.51, 0.75):
        camera[0, 3] = 2 * shift
        rgba, z = atlas.preview(target, [cloud])
        assert rgba[0, 1, 0] == round(100 * shift) and z[0, 1] == 2


def test_color_extension_does_not_count_as_a_depth_match(tmp_path):
    for name in ("projection", "preview", "difference"):
        (tmp_path / name).mkdir()
    target = atlas.View(2, np.eye(3, 4), True, 0.1, 20, np.ones((1, 80)))
    cloud = atlas.Cloud(1, np.array([[0.5, 0.5, 1]]), np.array([[20, 40, 80]]))
    result = atlas._review(tmp_path, target, np.zeros((1, 80, 3), np.uint8), [cloud])
    assert result["consistent"] == 1 and result["missing"] == 79
    assert result["extended_pixels"] == 2 and result["transparent_pixels"] == 77
    assert result["preview_sha256"] != result["projection_sha256"]
    raw = np.array(Image.open(tmp_path / "projection/frame-000002.png"))
    assert raw[0, 1, 3] == 0
    diff = np.array(Image.open(tmp_path / "difference/frame-000002.png"))
    assert diff[0, 1].tolist() == [255, 0, 255]


def test_clean_edge_preserves_unrelated_colors_and_original_points():
    depth = np.zeros((7, 10))
    depth[:, :5] = 3
    source = atlas.View(0, np.eye(3, 4), True, 0.1, 20, depth, depth == 0)
    rgb = np.full((7, 10, 3), 200, dtype=np.uint8)
    rgb[:, :4] = 20
    rgb[:, 4] = 120
    rgb[3, 4] = (255, 0, 0)
    cloud = atlas.Cloud.from_view(source, rgb)
    assert cloud.colors[4].tolist() == [120] * 3
    assert np.all((cloud.filtered[4] < 120) & (cloud.filtered[4] > 20))
    assert cloud.filtered[19].tolist() == [255, 0, 0]


@pytest.mark.parametrize("perspective", [True, False])
def test_strided_samples_keep_original_pixel_centers(tmp_path, perspective):
    plates(tmp_path, perspective)
    layout = Layout.model_validate(read_json(tmp_path / "layout.json"))
    for plate in layout.frames:
        full = atlas._read_view(tmp_path, plate, layout.size, 1)
        sparse = atlas._read_view(tmp_path, plate, layout.size, 2)
        expected = full.unproject().reshape(4, 8, 3)[::2, ::2]
        np.testing.assert_allclose(sparse.unproject(), expected.reshape(-1, 3))


@pytest.mark.parametrize("bad", ["legacy", "order", "singular", "depth", "rgb", "holdout", "sky"])
def test_rejects_unusable_sources_without_publishing(tmp_path, bad):
    args = plates(tmp_path)
    path = tmp_path / "layout.json"
    layout = read_json(path)
    if bad == "legacy":
        for plate in layout["frames"]:
            del plate["calibration"]
        Layout.model_validate(layout)  # still usable in direct hybrid
    if bad == "order":
        layout["frames"].reverse()
    if bad == "singular":
        layout["frames"][0]["calibration"]["projection"][1] = [0, 0, 0, 0]
    if bad in ("depth", "rgb"):
        (tmp_path / ("frame-000011.npy" if bad == "depth" else "frame-000011.png")).write_bytes(
            b"x"
        )
    if bad == "holdout":
        args.holdout = [12, 99]
    if bad == "sky":
        for row in layout["frames"]:
            depth = tmp_path / f"frame-{row['frame']:06d}.npy"
            np.save(depth, np.full((4, 8), 1e10, np.float32))
            row["depth"] = sha256(depth)
    path.write_text(json.dumps(layout))
    with pytest.raises(ValueError):
        atlas.command(args)
    assert not args.out.exists()


def test_background_plan_reaches_the_paper():
    cards = production_root() / ".agents/skills/japanimation-workflow/references"
    assert "atlas" in plan(cards, ["pan", "wide"])["techniques"]
    assert "atlas" in from_source(cards, "Atlas")["techniques"]


@pytest.mark.blender
def test_background_capture_without_character(tmp_path):
    recipe = tmp_path / "ground.json"
    recipe.write_text(
        json.dumps(
            dict(
                version="astrally.world/2",
                seed=9,
                duration=0.5,
                generators=dict(ground=dict(type="terrain.heightfield", size_m=40, relief_m=0)),
            )
        )
    )
    root, out = tmp_path / "world", tmp_path / "plates"
    build(recipe, root)
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers(dest="op"), None)
    params = [
        "render",
        str(root),
        "--out",
        str(out),
        "--backend",
        "cycles-cpu",
        "--frames",
        "3",
        "--samples",
        "2",
        "--width",
        "96",
        "--height",
        "64",
    ]
    with pytest.raises(ValueError, match="hidden"):
        cli.command(parser.parse_args([*params, "--hybrid"]))
    cli.command(parser.parse_args([*params, "--plates"]))
    assert verify(root, out)["plates"] == 3
    layout = Layout.model_validate(read_json(out / "layout.json"))
    assert all(p.calibration.depth_source == "surface" for p in layout.frames)
    # The static plane must not pick up stochastic fog holes.
    for i in range(3):
        z = np.load(out / f"frame-{i:06d}.npy")
        assert (z[-1, 36:60] < 1e9).all()
    args = argparse.Namespace(layout=out, out=tmp_path / "atlas", views=2, holdout=[1])
    assert atlas.command(args)["points"] > 0
