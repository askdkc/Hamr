import hashlib
import json

import pytest
from PIL import Image

from astrally.surface.textures import load_maps


def setup_maps(tmp_path):
    files = {}
    for role, mode in [("normal", "RGB"), ("roughness", "L"), ("base_color", "RGB")]:
        p = tmp_path / (role + ".png")
        Image.new(mode, (8, 8), 128).save(p)
        files[role] = {"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    return dict(version="astrally.surface-maps/1", maps=files, normal_y="directx")


def save(tmp_path, recipe):
    f = tmp_path / "texture-set.json"
    f.write_text(json.dumps(recipe))
    return f


def test_maps_keep_color_encoding_and_exact_content(tmp_path):
    doc = setup_maps(tmp_path)
    f = save(tmp_path, doc)
    raw = load_maps(f)
    assert {k: v["intent"] for k, v in raw["maps"].items()} == {
        "normal": "Non-Color",
        "roughness": "Non-Color",
        "base_color": "sRGB",
    }
    assert raw["normal_y"] == "directx"
    Image.new("L", (8, 8), 0).save(tmp_path / "roughness.png")
    with pytest.raises(ValueError, match="digest mismatch"):
        load_maps(f)


def test_rejects_escape_and_two_channel_normal(tmp_path):
    doc = setup_maps(tmp_path)
    doc["maps"]["normal"]["file"] = "../normal.png"
    with pytest.raises(ValueError, match="inside"):
        load_maps(save(tmp_path, doc))
    p = tmp_path / "normal.png"
    Image.new("LA", (8, 8), 128).save(p)
    doc["maps"]["normal"] = dict(file=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="requires RGB"):
        load_maps(save(tmp_path, doc))


def test_cannot_mistake_color_for_normal_channel_or_misread_y(tmp_path):
    doc = setup_maps(tmp_path)
    doc["normal_y"] = "unknown"
    with pytest.raises(ValueError, match="normal_y"):
        load_maps(save(tmp_path, doc))
    doc["normal_y"] = "opengl"
    doc["maps"]["occlusion"] = doc["maps"]["normal"]
    with pytest.raises(ValueError, match="texture channels"):
        load_maps(save(tmp_path, doc))
