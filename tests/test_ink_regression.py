"""Original MIT geometric keys and analytic in-between targets (no external artwork)."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from test_japanimation_hybrid import args, fixture
from test_japanimation_motion import fixture as rig_fixture
from test_japanimation_motion import run

from astrally.direct import cut_report, hybrid, stroke_tracking
from astrally.direct.hair import _penetrates
from astrally.direct.lighting import InkLight
from astrally.direct.sakuga_render import Renderer
from astrally.direct.sakuga_rig import Stroke
from astrally.docs.production import export_sakuga
from astrally.eyes.build import packet
from astrally.eyes.curves import template
from astrally.movie import media
from astrally.movie.project import read_json
from astrally.production.line_detail import measure_lines

native = pytest.mark.skipif(not shutil.which("c++"), reason="C++ required")


@native
@pytest.mark.parametrize(("scale", "mass"), [(1, 255), (0.5, 128), (0.25, 64)])
def test_key_to_key_alpha_and_chroma(scale, mass):
    render = run_path(str(Path(__file__).parents[1] / "tools/japanimation/line_study.py"))["frames"]
    art = Image.new("RGBA", (64, 64))
    art.paste((235, 33, 65, 255), (17, 0, 18, 64))
    totals = []
    for i, frame in enumerate(render(art, scale)):
        row = np.asarray(frame)[4]
        totals.append(int(row[:, 3].sum()))
        assert np.all(row[row[:, 3] > 0, :3] == [235, 33, 65])
        if scale == 1:
            # Exact 1px translation from x=17 to x=18.
            expected = np.zeros(64)
            expected[17:19] = [255 * (16 - i) / 16, 255 * i / 16]
            np.testing.assert_allclose(row[:, 3], expected, atol=0.5)
        elif i == 4 and scale == 0.5:
            assert row[8, 3] == 64 and row[9, 3] == 64
    assert len(totals) == 17 and min(totals) == mass and max(totals) <= mass + 1


@native
def test_fractional_ink_clips_to_owner_without_thickening_alpha():
    r = Renderer(
        (20, 20),
        SimpleNamespace(charts={}, face_charts=[]),
        np.array([[0, 1, 2]], np.int32),
        None,
        None,
    )
    r.ids = np.ones((20, 20), np.uint32)
    r.ids[:, 15:] = 2
    for width in [0.5, 1, 1.5, 2]:
        canvas = Image.new("RGBA", (20, 20), (255, 255, 255, 92))
        r.ink(
            canvas,
            dict(a=[[1.0, 4.5], [12.0, 4.5], [19.0, 12.0]]),
            dict(a=Stroke(part="eye", width=width)),
            dict(eye=1),
        )
        ink = 255 - np.asarray(canvas)[:, :, 0]
        assert int(ink[:, 6].sum()) == pytest.approx(255 * width, abs=1)
        assert np.any((ink[:, 13:15] > 0) & (ink[:, 13:15] < 255))
        assert not ink[:, 15:].any() and canvas.getchannel("A").getextrema() == (92, 92)
    with pytest.raises(ValueError):
        Stroke(part="eye", width=1.25)


def test_hatching_area_and_hidden_color(tmp_path):
    path = tmp_path / "cel.png"
    cel = Image.new("RGBA", (60, 60), (0, 255, 0, 0))
    for x in range(0, 60, 3):
        cel.paste((255, 0, 0, 255), (x, 0, x + 1, 60))
    cel.save(path)
    plate = Image.new("RGB", (30, 30))
    layer = hybrid.Layer(take="a", anchor=[0, 0], pixels_per_unit=2)
    proxy = hybrid.Projection(x=0, y=0, z=1, pixels_per_unit=1)
    hybrid._draw(plate, np.full((30, 30), 10), path, layer, proxy, {})
    pixels = np.asarray(plate)
    assert not pixels[:, :, 1:].any()
    np.testing.assert_array_equal(pixels[:, :, 0], np.tile([128, 128, 0], (30, 10)))


def test_screen_and_scaled_shadow_and_zoom(tmp_path):
    path = tmp_path / "cel.png"
    cel = Image.new("RGBA", (8, 8))
    cel.paste((255, 255, 255, 255), (1, 1, 7, 7))
    cel.save(path)
    shadow = tmp_path / "shadow.png"
    Image.new("RGB", (8, 8), (128, 255, 64)).save(shadow)
    layer = hybrid.Layer(take="a", anchor=[4, 4], pixels_per_unit=1, max_scale=2)
    proxy = hybrid.Projection(x=4, y=4, z=1, pixels_per_unit=1)
    depth = np.full((8, 8), 10)
    plate = Image.new("RGB", (8, 8))
    for passes in (dict(screen=path), {}):
        hybrid._draw(plate, depth, path, layer, proxy, dict(passes, shadow=shadow))
        assert plate.getpixel((3, 3)) == (128, 255, 64)
    proxy.pixels_per_unit = 3
    with pytest.raises(ValueError, match="max_scale"):
        hybrid._draw(plate, depth, path, layer, proxy, {})
    hi = tmp_path / "hi.png"
    cel.paste((0, 0, 255, 255), (1, 1, 7, 7))
    cel.resize((16, 16)).save(hi)
    hybrid._draw(plate, depth, path, layer, proxy, dict(high_res=hi))
    assert plate.getpixel((3, 3)) == (0, 0, 255)


def test_lighting_shadow_and_reuse(tmp_path):
    recipe = fixture(tmp_path)
    layout = tmp_path / "plates/layout.json"
    plates = read_json(layout)
    data = read_json(recipe)
    data["characters"]["lead"].update(normals="normals", shadow="shadow")
    recipe.write_text(json.dumps(data))
    for name, color in [("normals", (128, 128, 255)), ("shadow", (255, 255, 255))]:
        (tmp_path / name).mkdir()
        for row in plates["frames"]:
            Image.new("RGB", (12, 8), color).save(tmp_path / name / f"frame-{row['frame']:06d}.png")
    for row in plates["frames"]:
        row["lighting"] = dict(
            direction=[0, 0, -1], shadow=[0.5, 0.5, 0.5], rim=[1, 1, 1], ramp=[0, 0.1]
        )
    layout.write_text(json.dumps(plates))
    first = tmp_path / "first"
    hybrid.command(args("hybrid", recipe, first))
    assert Image.open(first / "frames/frame-000010.png").getpixel((3, 4))[0] == 128
    Image.new("RGB", (12, 8), "black").save(tmp_path / "shadow/frame-000010.png")
    result = hybrid.command(args("hybrid", recipe, tmp_path / "next", "--reuse", first))
    assert result["reused"] == 2
    with pytest.raises(ValueError):
        InkLight(**dict(row["lighting"], direction=[0, 0, 0]))


def test_line_gate_distinguishes_fading_width_and_displacement():
    def image(tone=0, width=1, x=32):
        canvas = Image.new("RGBA", (128, 128), "white")
        canvas.paste((tone, tone, tone, 255), (x, 24, x + width, 104))
        return canvas

    assert measure_lines(image(), image())["score"] == 1
    assert measure_lines(image(), image(128))["score"] < 0.51
    assert measure_lines(image(), image(width=2))["width_px"] == [1, 2]
    offset = measure_lines(image(), image(x=33))
    assert offset["ink_chamfer_px"] == 1 and offset["score"] < 0.9


def test_tracking_and_ambiguity():
    def tracked(points):
        keys = [SimpleNamespace(contours=dict(lid=p)) for p in ([[0, 0], [4, 0]], points)]
        stroke_tracking.track(
            SimpleNamespace(drawings=keys, strokes={"lid": Stroke(part="eye", samples=5)})
        )
        return keys[-1].contours["lid"]

    assert tracked([[4, 1], [3, 1], [0, 1]]) == [[i, 1] for i in range(5)]
    with pytest.raises(ValueError, match="crossing"):
        tracked([[0, 0], [3, 3], [0, 3], [3, 0]])
    assert _penetrates(0, 10, 1, 0, 5 - 3j, 5 + 4j)
    assert not _penetrates(0, 10, 1, 0, 5 + 1j, 5 + 4j)


def test_gaze_moves_both_glints_and_preserves_liner():
    models = dict(left=template("T19"), right=template("T37"))
    base, _, _, groups = packet(models, 0.25)
    shifted = packet(models, 0.25, (0.04, 0.01))[0]
    for name, a, b in groups:
        if name.endswith(".glint"):
            assert shifted[a:b, 0].mean() > base[a:b, 0].mean()
        if name.endswith(".liner"):
            np.testing.assert_array_equal(shifted[a:b], base[a:b])


def test_dialogue_and_cut_report(tmp_path):
    rig = rig_fixture(tmp_path)
    closed = rig["bones"][-1].pop("cels")[0]
    mouth = tmp_path / "track.json"
    sheet = dict(
        character="lead",
        fps=60,
        mouths=[
            dict(
                bone="tail",
                cels=dict(closed=closed, a=rig["bones"][0]["cels"][0]),
                intervals=[dict(start=14, endExclusive=18, vowel="a")],
            )
        ],
    )
    mouth.write_text(json.dumps(sheet))
    run(tmp_path, rig, "--dialogue", str(mouth))
    take = tmp_path / "take"
    report = read_json(take / "report.json")
    assert report["visemes"]["tail"] == {"10": "closed", "14": "a", "18": "closed"}
    result = cut_report.command(args("cut-report", take, "--reference", take))
    assert result["max_contact_error_px"] < 1e-10 and result["rgb_mae"] == 0
    assert result["source_drawings"] == 5 and result["ink_mae"] is None
    (take / "frames/frame-000010.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed frame"):
        cut_report.command(args("cut-report", take))


def test_bundle(tmp_path):
    dest = tmp_path / "study"
    params = argparse.Namespace(output=dest, json=False)
    assert export_sakuga(params) == 0
    assert (dest / "docs/SakugaTools.md").is_file()
    assert (dest / "tools/japanimation/line_study.py").is_file()
    assert export_sakuga(params) == 1


@pytest.mark.skipif(
    not shutil.which("ffprobe") or not shutil.which("ffmpeg"), reason="FFmpeg needed"
)
def test_verification_master_chroma(tmp_path):
    path = tmp_path / "master.mov"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=96x64:rate=24",
            "-frames:v",
            "2",
            *media.LOSSLESS_VIDEO,
            str(path),
        ],
        check=True,
    )
    assert media._probe(path, audio=False)["frames"][0]["pix_fmt"] == "yuv444p"
    assert media.preview_video(18)[-1] == "yuv420p"


@native
def test_footprint_is_continuous_across_integer_minification():
    render = run_path(str(Path(__file__).parents[1] / "tools/japanimation/line_study.py"))["frames"]
    art = Image.new("RGBA", (64, 64))
    art.paste((0, 0, 255, 255), (17, 0, 18, 64))
    for divisor in (1, 2, 3, 4):
        before, after = [
            np.asarray(next(render(art, 1 / (divisor + eps))))[4, :, 3].astype(int)
            for eps in (-0.00001, 0.00001)
        ]
        assert abs(before - after).max() <= 1


@native
@pytest.mark.parametrize(
    ("keys", "middle", "rgb", "width"),
    [
        # Original vector keys and separately specified breakdowns in pixel-edge units.
        (
            [[[3, 11], [8, 5], [15, 4], [21, 8]], [[3, 12], [8, 11], [15, 10], [21, 9]]],
            [[3, 11.5], [8, 8], [15, 7], [21, 8.5]],
            [36, 12, 44],
            1.5,
        ),
        (
            [[[5, 2], [12, 8], [14, 13], [9, 21]], [[5, 2], [10, 8], [8, 14], [1, 18]]],
            [[5, 2], [11, 8], [11, 13.5], [5, 19.5]],
            [18, 43, 119],
            0.5,
        ),
    ],
)
def test_ink_against_supersampled_breakdowns(keys, middle, rgb, width):
    # 16x area ground truth, independent of the native distance ramp.
    y, x = (np.mgrid[:384, :384] + 0.5) / 16
    inside = np.zeros(x.shape, bool)
    for a, b in zip(middle[:-1], middle[1:], strict=True):
        dx, dy = np.subtract(b, a)
        u = np.clip(((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy), 0, 1)
        inside |= (x - a[0] - u * dx) ** 2 + (y - a[1] - u * dy) ** 2 <= (width / 2) ** 2
    alpha = inside.reshape(24, 16, 24, 16).mean((1, 3))
    expected = 255 + (np.array(rgb) - 255) * alpha[:, :, None]
    renderer = Renderer(
        (24, 24),
        SimpleNamespace(charts={}, face_charts=[]),
        np.array([[0, 1, 2]], np.int32),
        None,
        None,
    )
    renderer.ids = np.ones((24, 24), np.uint32)
    canvas = Image.new("RGBA", (24, 24), "white")
    renderer.ink(
        canvas,
        dict(line=np.mean(keys, axis=0)),
        dict(line=Stroke(part="art", width=width, rgb=rgb)),
        dict(art=1),
    )
    actual = np.asarray(canvas)[:, :, :3]
    assert np.abs(expected - actual).mean() < 1.5
    assert np.all(actual[alpha > 0.15, 0] < 255)
    assert (255 - actual[:, :, 0]).sum() / (255 - rgb[0]) == pytest.approx(alpha.sum(), rel=0.08)


def test_albedo_texels_remove_registered_light_and_reflection(tmp_path):
    from astrally.direct.shot import Asset
    from astrally.movie.project import sha256
    from astrally.production.appearance import Appearance, geometry
    from astrally.production.atlas import bake
    from astrally.production.volume import View

    def asset(name, im):
        path = tmp_path / name
        im.save(path)
        return Asset(file=name, sha256=sha256(path))

    # A split colour patch on one triangle. Three equal vertex colours cannot encode it.
    art = Image.new("RGBA", (64, 64), (128, 128, 128, 255))
    art.paste((64, 64, 64, 255), (32, 0, 64, 64))
    art.putpixel((0, 0), (0, 0, 0, 0))
    panels = {"front": SimpleNamespace(image=asset("source.png", art))}
    shade = asset("shadow.png", Image.new("L", art.size, 128))
    reflection = asset("gloss.png", Image.new("RGB", art.size, (32, 32, 32)))
    subject = SimpleNamespace(
        views={"front": View(azimuth=0)},
        appearance=Appearance(
            atlas_size=64, shadows={"front": shade}, reflections={"front": reflection}
        ),
    )
    mesh = dict(
        vertices=[[-0.45, 0, 0.45], [0.45, 0, 0.45], [-0.45, 0, -0.45]],
        faces=[[0, 1, 2]],
        colors_srgb=[[127, 127, 127]] * 3,
    )
    _, triangles, normals = geometry(mesh)
    path = tmp_path / "albedo.png"
    bake(path, mesh, subject, panels, tmp_path, tmp_path / "recipe.json", triangles, normals)
    with Image.open(path) as im:
        assert im.getpixel((12, 10))[0] == pytest.approx(170, abs=1)
        assert im.getpixel((48, 10))[0] == pytest.approx(77, abs=1)
