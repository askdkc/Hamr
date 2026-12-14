"""Camera inference from projections with unknown framing and magnification."""

import argparse
import json
from itertools import product
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from astrally.movie.project import read_json, sha256
from astrally.production import board, reconstruct, registration
from astrally.production.volume import View


def _object(root):
    panels = []
    for key, offset, scale, axes in (
        ("first", (6, -5), 1, (32, 36)),
        ("second", (-7, 9), 0.75, (20, 36)),
        ("third", (4, 4), 1.25, (32, 20)),
    ):
        y, x = np.mgrid[:112, :112] + 0.5 - 56
        shape = ((x - offset[0]) / (axes[0] * scale)) ** 2 + (
            (y - offset[1]) / (axes[1] * scale)
        ) ** 2 < 1
        image = Image.new("RGB", (112, 112), "white")
        image.paste((180, 70, 40), mask=Image.fromarray(shape))
        path = root / f"{key}.png"
        image.save(path)
        panels.append(
            dict(
                id=key,
                role="detail",
                image=dict(file=path.name, sha256=sha256(path)),
                direction="Turnaround",
                preserve=["Volume"],
            )
        )
    spec = root / "board.json"
    board.write_once(
        spec,
        dict(
            version="astrally.image-board/2",
            cast={},
            author="Astra",
            request="Shape test",
            panels=[*panels, dict(panels[0], id="shot", role="shot")],
        ),
    )
    return board.freeze(spec)


def test_cli_no_camera_setup(tmp_path, monkeypatch, capsys):
    lock = _object(tmp_path)
    parser = argparse.ArgumentParser()
    board.register(parser.add_subparsers())
    args = parser.parse_args(["board", "reconstruct", str(lock), str(tmp_path / "run")])
    assert args.setup is None
    original = reconstruct._candidate

    def check(*params):
        assert params[3] < 12
        return original(*params)

    monkeypatch.setattr(reconstruct, "_candidate", check)
    assert args.func(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert min(result["subjects"]["object"]["scores"].values()) >= 0.90
    camera = Path(result["cameras"])
    views = read_json(camera)["subjects"]["object"]["views"]
    for key, offset, scale in (
        ("first", (6, -5), 1),
        ("second", (-7, 9), 0.75),
        ("third", (4, 4), 1.25),
    ):
        view = View.model_validate(views[key])
        assert view.background == [255, 255, 255]
        assert view.width == pytest.approx(112 * 0.8 / (72 * scale), rel=0.02)
        assert view.project(np.zeros(3), (112, 112)) == pytest.approx(
            56 + np.array(offset), abs=0.15
        )
    assert views["second"]["azimuth"] == 90
    assert views["third"]["elevation"] == 90

    def fail(*_):
        pytest.fail("must reuse registered views")

    monkeypatch.setattr(registration, "estimate", fail)
    assert args.func(args) == 0
    camera.write_text("{}")
    with pytest.raises(ValueError, match="cameras changed"):
        reconstruct.reconstruct(lock, None, tmp_path / "run")


def test_oblique_registration_from_silhouette():
    vertices = np.array(list(product([-0.25, 0.25], [-0.15, 0.15], [-0.36, 0.36])))
    items = {}
    for key, az, el in [("front", 0, 0), ("side", 90, 0), ("top", 0, 90), ("other", 63, 29)]:
        v = View(
            azimuth=az,
            elevation=el,
            width=1.25 if key == "other" else 1.0,
            target=[0.06, 0.0, 0.03],
        )
        image = Image.new("RGBA", (200, 200))
        d = ImageDraw.Draw(image)
        xy = v.project(vertices, image.size)
        for axis in range(3):
            for val in set(vertices[:, axis]):
                face = xy[vertices[:, axis] == val][[0, 1, 3, 2]]
                d.polygon(face.flatten().tolist(), fill=(100, 200, 100, 255))
        items[key] = registration._inspect(image, key)
    views, methods = registration._subject(items)
    assert methods["other"] == "shared silhouette hull search"
    inferred = views["other"]
    assert abs(inferred.elevation) == pytest.approx(29, abs=3)
    # The symmetric box has reflected solutions.
    assert abs(np.cos(np.radians(inferred.azimuth))) == pytest.approx(
        np.cos(np.radians(63)), abs=0.06
    )
    assert inferred.width / views["front"].width == pytest.approx(1.25, abs=0.07)


def test_textured_detail_finds_its_source_without_camera_metadata():
    image = Image.new("RGBA", (192, 192))
    draw = ImageDraw.Draw(image)
    draw.rectangle((28, 32, 160, 170), fill="orange")
    draw.polygon([(50, 60), (69, 81), (40, 95)], fill="teal")
    draw.rectangle((64, 86, 84, 105), fill="red")
    patch = image.crop((16, 47, 92, 123))
    source = registration._inspect(image, "front")
    detail = registration._inspect(patch, "eye_shape")
    initial = View(azimuth=0, width=1.0)
    view, _ = registration._locate(detail, {"front": initial}, {"front": source})
    assert view.crop
    assert view.width == pytest.approx(76 / 192, abs=0.012)
    assert view.project(np.zeros(3), patch.size) == pytest.approx([80, 49], abs=1.5)
