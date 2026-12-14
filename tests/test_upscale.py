"""Offline numerical and end-to-end tests. No model download in the test suite."""

import argparse
import hashlib
import io
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally.production import upscale as sr
from astrally.production.upscale_png import write_rgb


@pytest.fixture(scope="module")
def model(tmp_path_factory):
    if not shutil.which("c++"):
        pytest.skip("requires a C++20 compiler")
    root = tmp_path_factory.mktemp("upscale")
    model = root / "test.npy"
    rng = np.random.default_rng(4)
    np.save(model, rng.integers(-127, 128, (17**4, 16), dtype=np.int8))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ASTRALLY_SR_HOME", str(root / "cache"))
        patch.setattr(sr, "DIGEST", hashlib.sha256(model.read_bytes()).hexdigest())
        sr.setup(model)
        return sr.Upscaler()


def _reference(plane, table):
    # Independent scalar traversal with actual image rotations and reflected borders.
    total = np.zeros(tuple(4 * n for n in plane.shape), dtype=np.int32)
    for turn in range(4):
        rotated = np.rot90(plane, turn)
        padded = np.pad(rotated, ((0, 1), (0, 1)), mode="reflect")
        output = np.rot90(total, turn)
        for y, x in np.ndindex(rotated.shape):
            patch = padded[y : y + 2, x : x + 2].flatten().astype(int)
            corner = patch // 16
            frac = patch % 16
            order = sorted(range(4), key=lambda i: -frac[i])
            a, b, c, d = frac
            if c > d > a > b:
                order = [2, 0, 3, 1]
            last = 16
            for axis in [*order, None]:
                current = frac[axis] if axis is not None else 0
                index = np.ravel_multi_index(corner, (17,) * 4)
                output[y * 4 : y * 4 + 4, x * 4 : x * 4 + 4] += table[index].reshape(4, 4).astype(
                    int
                ) * (last - current)
                if axis is not None:
                    corner[axis] += 1
                last = current
    return np.clip(np.rint(total / 16), 0, 255).astype(np.uint8)


@pytest.mark.parametrize("shape", [(1, 1, 1), (1, 7, 3), (13, 1, 1), (19, 23, 3)])
def test_rotations_edges_channels_and_rounding(model, shape):
    data = np.random.default_rng(3).integers(0, 256, shape, dtype=np.uint8)
    result = model.infer(data)
    for channel in range(shape[2]):
        expected = _reference(data[:, :, channel], model.table)
        np.testing.assert_array_equal(result[:, :, channel], expected)


def test_real_model_when_installed():
    if not (sr._home() / sr.MODEL).exists():
        pytest.skip("run astrally upscale setup for Model S parity test")
    data = np.random.default_rng(41).integers(0, 256, (51, 37, 3), dtype=np.uint8)
    pixels = sr.Upscaler().infer(data)
    # SHA-256 of upstream Test_Model_S.py RGB bytes on the same seeded array.
    expected = "9ad383d9ffb5df02d67645cc2d7e4360bc6267391779e55f282aecb7d3d1d2da"
    assert hashlib.sha256(pixels.tobytes()).hexdigest() == expected


def test_model_integrity_and_missing_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRALLY_SR_HOME", str(tmp_path))
    with pytest.raises(ValueError, match="setup"):
        sr.Upscaler()
    fake = tmp_path / "dummy.npy"
    fake.write_bytes(b"invalid")
    with pytest.raises(ValueError, match="SHA-256"):
        sr.setup(fake)


@pytest.mark.parametrize("mode", ["LA", "RGBA", "L", "RGB", "P"])
def test_custom_size_and_alpha(model, mode, tmp_path):
    source = tmp_path / "source.png"
    image = Image.new(mode, (11, 7))
    if "A" in mode:
        image.putalpha(Image.fromarray(np.arange(77, dtype=np.uint8).reshape(7, 11) * 3))
    image.save(source)
    for factor in (2, 4, 8):
        target = tmp_path / f"{factor}.png"
        size = (11 * factor, 7 * factor)
        report = model.run(source, target, f"{size[0]}x{size[1]}")
        assert report["passes"] == (2 if factor > 4 else 1)
        with Image.open(target) as saved:
            assert saved.size == size
            if "A" in mode:
                expected = image.getchannel("A").resize(size, Image.Resampling.BICUBIC)
                assert saved.getchannel("A").tobytes() == expected.tobytes()
        with pytest.raises(FileExistsError):
            model.run(source, target)
    assert Image.open(source).size == image.size


def test_oriented_size_and_profile(model, tmp_path):
    path = tmp_path / "turned.png"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (6, 5)).save(path, exif=exif, icc_profile=b"profile")
    out = tmp_path / "result.png"
    assert model.run(path, out)["original"] == (5, 6)
    assert Image.open(out).info["icc_profile"] == b"profile"


@pytest.mark.parametrize("bad", ["6x4", "2x1", "6x3", "204x136", "x", "0x0", "30000x20000"])
def test_reject_bad_size(bad):
    with pytest.raises(ValueError):
        sr._target((6, 4), bad)


def test_parallel_png_roundtrip():
    pixels = np.random.default_rng(11).integers(0, 256, (215, 1023, 3), dtype=np.uint8)
    buffer = io.BytesIO()
    write_rgb(buffer, pixels)
    with Image.open(buffer) as check:
        check.verify()
    with Image.open(buffer) as result:
        np.testing.assert_array_equal(np.asarray(result), pixels)


def test_batch(model, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sr, "Upscaler", lambda device: model)
    parser = argparse.ArgumentParser()
    sr.register(parser.add_subparsers())
    paths = [tmp_path / f"{i}.png" for i in range(2)]
    for path in paths:
        Image.new("RGB", (4, 3)).save(path)
    args = parser.parse_args(["upscale", "batch", str(tmp_path), *map(str, paths)])
    assert args.func(args) == 0
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [Path(r["output"]).name for r in reports] == ["0-sr.png", "1-sr.png"]
    assert args.func(args) == 2


def test_metal_parity_on_arbitrary_weights_and_strides(model, monkeypatch):
    from astrally.scripts import compute

    if compute._host() is None:
        pytest.skip("requires a live Apple silicon Metal device")
    rng = np.random.default_rng(11)
    for shape in ((1, 1, 1), (1, 17, 3), (23, 1, 1), (257, 351, 3)):
        image = rng.integers(0, 256, shape, dtype=np.uint8)[:, ::-1]
        monkeypatch.setattr(model, "device", "cpu")
        expected = model.infer(image)
        monkeypatch.setattr(model, "device", "metal")
        np.testing.assert_array_equal(model.infer(image), expected)
        assert model.last_device == "metal"


def test_metal_exif_to_saved_png(model, monkeypatch, tmp_path):
    if not sr.opencv_accel.probe():
        pytest.skip("OpenCV Metal bridge unavailable")
    pixels = np.random.default_rng(3).integers(0, 256, (187, 263, 3), dtype=np.uint8)
    source = tmp_path / "rotated.png"
    exif = Image.Exif()
    exif[274] = 6
    Image.fromarray(pixels).save(source, exif=exif, icc_profile=b"profile")
    outputs = []
    for device in ("cpu", "metal"):
        monkeypatch.setattr(model, "device", device)
        out = tmp_path / f"{device}.png"
        info = model.run(source, out)
        assert info["orientation"] == ("pillow" if device == "cpu" else "opencv-metal")
        assert info["pass_devices"] == [device]
        with Image.open(out) as image:
            assert image.size == (748, 1052)
            assert image.info["icc_profile"] == b"profile"
            outputs.append(image.tobytes())
    assert outputs[0] == outputs[1]
