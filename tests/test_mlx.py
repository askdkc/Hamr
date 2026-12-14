"""Optional GPU integrations run with RUN_MLX=1. CPU tests need no Apple runtime."""

import argparse
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.core.portrait_qa import _distance
from astrally.core.textures import shift_hsv, tint_texture
from astrally.direct import cli, rife, rife_mlx
from astrally.direct.shutter import _LINEAR, expose
from astrally.direct.shutter_metal import MetalExposure
from astrally.direct.shutter_mlx import MLXExposure
from astrally.production.volume import View, fuse

gpu = pytest.mark.skipif(os.getenv("RUN_MLX") != "1", reason="requires MLX and Metal")


def _args(root):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    return parser.parse_args(
        [
            "direct",
            "inbetween",
            str(root / "keys"),
            str(root / "take"),
            "--fps",
            "24",
            "--backend",
            "mlx",
        ]
    )


def test_bad_model_never_publishes(tmp_path):
    args = _args(tmp_path)
    args.frames.mkdir()
    for i in [0, 2]:
        Image.new("RGB", (64, 64), (i, 80, 70)).save(args.frames / f"frame-{i:06d}.png")
    args.model = tmp_path / "bad.rmw"
    for data in (b"bad", b"RMW1\1\0\0\0\2\0\0\0{}"):
        args.model.write_bytes(data)
        with pytest.raises(ValueError, match="RMW|rife"):
            rife.command(args)
        assert not args.out.exists()
    args.tier = "fast"
    with pytest.raises(ValueError, match="hq"):
        rife.command(args)


def test_mlx_hold_requires_no_runtime_or_model(tmp_path, monkeypatch):
    args = _args(tmp_path)
    args.frames.mkdir()
    for i in [0, 3]:
        Image.new("RGBA", (8, 8), (i, 80, 70, 0)).save(args.frames / f"frame-{i:06d}.png")
    monkeypatch.setattr(rife_mlx, "runtime", lambda: pytest.fail("unexpected inference"))
    assert rife.command(args)["held"] == 2


@gpu
def test_projection_search_and_topology():
    rng = np.random.default_rng(23)
    v = View(azimuth=47, elevation=-23, target=[0.25, -0.1, 0])
    for shape in [(3,), (2, 3), (811, 3)]:
        xyz = rng.uniform(-1, 1, shape)
        np.testing.assert_allclose(
            v.project(xyz, (640, 480), device="mlx"), v.project(xyz, (640, 480)), atol=0.0002
        )
    for n in [1, 31, 33, 513, 2049]:
        a, b = rng.normal(size=(2, n, 2))
        if n > 3:
            b[:3] = a[0] + np.array([[1e-7, 0], [0, 1e-8], [0, -1e-8]])
        np.testing.assert_array_equal(
            _distance(a, b[::-1], device="mlx"), _distance(a, b[::-1], device="cpu")
        )
    views = {"front": View(azimuth=0), "side": View(azimuth=90), "oblique": v}
    mask = np.clip(41.5 - np.hypot(*np.mgrid[-64:64, -64:64]), 0, 1)
    args = views, dict.fromkeys(views, mask), [0, 0, 0], 1.05, 42, {}
    assert fuse(*args, device="cpu") == fuse(*args, device="mlx")


@gpu
def test_hsv():
    rng = np.random.default_rng(32)
    for size in [(1, 1), (317, 171)]:
        image = Image.fromarray(rng.integers(256, size=(*size, 4), dtype=np.uint8))
        for fn, args in [
            (shift_hsv, (360, 1, 1, 1)),
            (shift_hsv, (-20, 1.4, 0.65, 0.25)),
            (tint_texture, ("#ac5a47", 0.65)),
        ]:
            np.testing.assert_array_equal(
                np.asarray(fn(image, *args, device="mlx")), np.asarray(fn(image, *args))
            )


@gpu
def test_mlx_flow_shutter_and_mask(tmp_path):
    rng = np.random.default_rng(28)
    size = (518, 274)
    small = (259, 137)
    native = MetalExposure(size, small, 90, _LINEAR, True)
    mlx = MLXExposure(size, small, 90, _LINEAR, True)
    a = rng.integers(256, size=small[::-1], dtype=np.uint8)
    b = np.roll(a, 7, axis=1)
    rgb = rng.integers(256, size=(*size[::-1], 3), dtype=np.uint8)
    try:
        flow = mlx.estimate(a, b)
        np.testing.assert_allclose(flow, native.estimate(a, b), atol=0.001)
        for mask in [None, rng.integers(256, size=size[::-1], dtype=np.uint8)]:
            got = mlx.apply(rgb, flow[0], mask)
            ref = native.apply(rgb, flow[0], mask)
            np.testing.assert_allclose(got, ref, atol=1)
            if mask is not None:
                np.testing.assert_array_equal(got[mask == 255], rgb[mask == 255])
    finally:
        native.close()
        mlx.close()
    paths = []
    for i, offset in enumerate([0, 0, 5, 10]):
        path = tmp_path / f"{i}.png"
        Image.fromarray(np.roll(rgb // 2, offset, axis=1)).save(path)
        paths.append(path)
    report = expose(paths, tmp_path / "out", size, 90, cuts=(3,), backend="mlx")
    assert [r["next_pair"] for r in report["frames"]] == ["hold", "tracked", "cut", "end"]
    assert report["execution"]["flow_gpu_pairs"] == 1


@gpu
@pytest.mark.parametrize("alpha", [False, True])
def test_real_mlx_rife_motion(tmp_path, alpha):
    args = _args(tmp_path)
    if os.getenv("RIFE_MODEL"):
        args.model = Path(os.environ["RIFE_MODEL"])
    elif not shutil.which("rife-metal"):
        pytest.skip("set RIFE_MODEL to local rife-v4.25.rmw")
    args.frames.mkdir()
    a = np.full((161, 257, 3), 20, np.uint8)
    a[50:125, 50:126] = [245, 140, 86]
    a[63:113, 74:76] = 243
    for i in [0, 4, 6]:
        key = Image.fromarray(np.roll(a, 4 * i, axis=1))
        if alpha:
            key.putalpha(
                Image.fromarray(np.where(np.asarray(key)[:, :, 0] > 130, 220, 0).astype(np.uint8))
            )
        key.save(args.frames / f"frame-{i:06d}.png")
    args.cut = [6]
    assert rife.command(args)["generated"] == 3
    report = json.loads((args.out / "report.json").read_text())
    assert report["execution"]["backend"] == "mlx"
    assert report["execution"]["pairs"] == 1
    for i in range(7):
        path = args.out / "frames" / f"frame-{i:06d}.png"
        if i in (0, 4, 5, 6):
            assert (
                path.read_bytes()
                == (args.frames / f"frame-{4 if i == 5 else i:06d}.png").read_bytes()
            )
            continue
        with Image.open(path) as im:
            assert im.size == (257, 161) and im.mode == ("RGBA" if alpha else "RGB")
            mask = np.asarray(im)[:, :, 3 if alpha else 0] > 130
            assert np.nonzero(mask)[1].mean() == pytest.approx(87.5 + 4 * i, abs=1)
