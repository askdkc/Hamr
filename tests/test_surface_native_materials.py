from __future__ import annotations

import os
import struct

import pytest
from PIL import Image, ImageChops

from astrally.movie.project import sha256
from astrally.surface import catalog, native_materials


def test_packet_contains_all_catalog_materials_with_weaves():
    records = catalog.templates("material")
    data, (w, h), cols = native_materials.packet(records)
    assert (w, h, cols) == (1152, 960, 6)
    assert len(data) == 40 + 64 * 26
    families = [int(struct.unpack_from("<16f", data, 40 + i * 64)[12]) for i in range(len(records))]
    assert set(families) == set(range(10))


def test_matched_color_preserves_optical_controls():
    records = [catalog.get(k) for k in ("silk_satin", "latex_polished", "lycra_shiny", "velvet")]
    packet, *_ = native_materials.packet(records, same_color="#756790")
    values = [struct.unpack_from("<16f", packet, 40 + 64 * i) for i in range(4)]
    assert values[0][:3] == values[1][:3] == values[2][:3] == values[3][:3]
    assert values[0][:3] == pytest.approx(catalog.srgb_linear("#756790"))
    assert [row[12] for row in values] == [4.0, 0.0, 3.0, 7.0]
    assert values[1][8:10] == (0.0, 0.0)
    assert values[3][7] > values[1][7]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tile": 95},
        {"tile": 481},
        {"warp_deg": float("nan")},
        {"span_mm": 0},
        {"same_color": "not a color"},
    ],
)
def test_packet_rejects_invalid_settings(kwargs):
    with pytest.raises(ValueError):
        native_materials.packet([catalog.get("velvet")], **kwargs)


def test_packet_rejects_empty_duplicate_and_wrong_family():
    velvet = catalog.get("velvet")
    for inputs in ([], [velvet, velvet], [catalog.get("kimono")]):
        with pytest.raises(ValueError):
            native_materials.packet(inputs)


@pytest.mark.skipif(
    os.environ.get("RUN_SURFACE_NATIVE_MATERIALS") != "1", reason="requires Metal GPU"
)
def test_actual_device_matched_materials_and_rotation(tmp_path):
    records = [catalog.get(k) for k in ("silk_satin", "latex_polished", "lycra_shiny", "velvet")]
    options = {"tile": 160, "same_color": "#756790"}
    first = native_materials.render(tmp_path / "base", records, **options)
    second = native_materials.render(tmp_path / "rotate", records, warp_deg=90, **options)
    assert first["command_status"] == second["command_status"] == "completed"
    p = tmp_path / "base" / "raw.png"
    assert first["raw_png_sha256"] == sha256(p)
    assert first["device"]
    with Image.open(p) as base, Image.open(tmp_path / "rotate" / "raw.png") as rotate:
        tiles = [base.crop((i * 160, 0, (i + 1) * 160, 160)) for i in range(4)]
        assert len({i.tobytes() for i in tiles}) == 4
        assert ImageChops.difference(tiles[0], rotate.crop((0, 0, 160, 160))).getbbox()
        assert not ImageChops.difference(tiles[1], rotate.crop((160, 0, 320, 160))).getbbox()


def test_map_packet_distinguishes_srgb_and_noncolor(tmp_path):
    img = tmp_path / "test.png"
    Image.new("RGB", (8, 6), (176, 93, 208)).save(img)
    data, flags, proof = native_materials.texture_packet({"albedo": img, "normal": img}, "directx")
    assert data[:8] == b"ASTMAP01" and flags == 13
    assert len(data) == 8 + 2 * (8 + 8 * 6 * 4)
    assert proof["albedo"]["sha256"] == sha256(img)
    assert proof["albedo"]["gpu_format"] == "rgba8unorm-srgb"
    assert proof["normal"]["gpu_format"] == "rgba8unorm"
    with pytest.raises(ValueError, match="controlled"):
        native_materials.packet([catalog.get("velvet")], map_flags=13, same_color="#fdfdfd")


@pytest.mark.skipif(
    os.environ.get("RUN_SURFACE_NATIVE_MATERIALS") != "1", reason="requires Metal GPU"
)
def test_actual_uv_maps_change_material_and_directx_normals(tmp_path):
    records = [catalog.get("latex_polished")]
    sources = {
        "albedo": tmp_path / "surface.png",
        "roughness": tmp_path / "rough.png",
        "normal": tmp_path / "normal.png",
    }
    img = Image.new("RGB", (32, 16), (34, 43, 199))
    img.paste((220, 46, 30), (16, 0, 32, 16))
    img.save(sources["albedo"])
    Image.new("L", (16, 12), 98).save(sources["roughness"])
    Image.new("RGB", (12, 16), (143, 217, 223)).save(sources["normal"])
    first = native_materials.render(tmp_path / "x", records, maps=sources)
    second = native_materials.render(tmp_path / "y", records, maps=sources, normal_format="directx")
    assert first["map_flags"] == 7 and second["map_flags"] == 15
    with Image.open(tmp_path / "x" / "raw.png") as before:
        blue = before.getpixel((64, 96))
        red = before.getpixel((128, 96))
        assert blue[2] > blue[0] and red[0] > red[2]
    assert first["raw_png_sha256"] != second["raw_png_sha256"]


@pytest.mark.skipif(
    os.environ.get("RUN_SURFACE_NATIVE_MATERIALS") != "1", reason="requires Metal GPU"
)
def test_gpu_texture_color_and_roughness_match_numeric_values(tmp_path):
    records = [catalog.get("latex_polished")]
    records[0]["parameters"]["roughness"] = 128 / 255
    albedo, roughness = tmp_path / "albedo.png", tmp_path / "roughness.png"
    Image.new("RGB", (8, 8), (128, 128, 128)).save(albedo)
    Image.new("L", (8, 8), 128).save(roughness)
    native_materials.render(tmp_path / "numeric", records, tile=96, same_color="#808080")
    native_materials.render(
        tmp_path / "maps", records, tile=96, maps={"albedo": albedo, "roughness": roughness}
    )
    with (
        Image.open(tmp_path / "numeric" / "raw.png") as first,
        Image.open(tmp_path / "maps" / "raw.png") as second,
    ):
        # Constant sRGB should decode to the same radiance as an explicit linear parameter;
        # a raw albedo or sRGB-converted roughness would differ visibly at many pixels.
        assert max(last for _, last in ImageChops.difference(first, second).getextrema()) <= 1
