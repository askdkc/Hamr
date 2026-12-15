import argparse
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from test_reconstruct import fixture

from astrally.direct import sandbox
from astrally.harness import runner
from astrally.movie.project import read_json, sha256
from astrally.production import reconstruct


def change(args, profile, **options):
    spec = read_json(args[1])
    spec["subjects"]["part"]["appearance"] = dict(profile=profile, **options)
    args[1].write_text(json.dumps(spec))
    return reconstruct.reconstruct(*args)["subjects"]["part"]


def test_surface_revision(tmp_path):
    args = fixture(tmp_path)
    part = change(args, "anime")
    skin = change(args, "skin")
    assert part["mesh"] == skin["mesh"]
    a, b = (read_json(Path(p["appearance"]["mesh"])) for p in (part, skin))
    assert a["vertices"] == b["vertices"] and a["colors_srgb"] == b["colors_srgb"]
    assert a["optics_rgba"][0][3] > 200 and b["optics_rgba"][0][2] > 0
    assert part["appearance"]["sha256"] != skin["appearance"]["sha256"]
    b["optics_rgba"][0][1] = 256
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(b))
    with pytest.raises(ValueError, match="optical"):
        runner._mesh(bad)
    Path(skin["appearance"]["mesh"]).write_text("{}")
    with pytest.raises(ValueError, match="appearance evidence"):
        change(args, "skin")


@pytest.mark.skipif(os.getenv("RUN_DIRECT_METAL") != "1", reason="needs Metal")
def test_mesh_lighting(tmp_path):
    args = fixture(tmp_path)
    samples = []
    for profile in ("skin", "anime", "metal"):
        project = Path(
            change(args, profile, atlas_size=1024 if profile == "anime" else None)["appearance"][
                "sandbox"
            ]
        )
        out = tmp_path / profile
        report = sandbox.command(
            argparse.Namespace(
                project=project, out=out, action="run", plates=None, trust_source=True
            )
        )
        assert report["gpu"]["triangles"] > 0
        frames = [np.asarray(Image.open(f)) for f in sorted(out.glob("*.png"))]
        assert len(frames) == 3
        assert 0 < frames[0][:, :, 3].mean() < 255
        for frame in frames[1:]:
            assert np.array_equal(frame[:, :, 3], frames[0][:, :, 3])
            assert not np.array_equal(frame, frames[0])
        samples.append(sha256(out / "frame-000000.png"))
    assert len(set(samples)) == 3


@pytest.mark.blender
@pytest.mark.parametrize("atlas", [False, True])
def test_world_surface(tmp_path, atlas):
    import shutil
    import subprocess

    part = change(fixture(tmp_path), "anime", atlas_size=1024 if atlas else None)["appearance"]
    example = Path(__file__).resolve().parents[1] / "examples/world/terrace.json"
    data = read_json(example)
    data["models"]["orb"].update(
        geometry="mesh",
        smooth=True,
        mesh=dict(file=str(Path(part["mesh"]).relative_to(tmp_path)), sha256=part["sha256"]),
    )
    if atlas:
        albedo = Path(part["albedo"])
        data["materials"]["baked"] = dict(
            color=[1.0, 1.0, 1.0],
            albedo=dict(file=str(albedo.relative_to(tmp_path)), sha256=sha256(albedo)),
        )
        data["models"]["orb"]["material"] = "baked"
    shutil.copytree(example.parent, tmp_path, dirs_exist_ok=True)
    spec = tmp_path / "test.json"
    runner.write(spec, data)
    blender, assets, w, _ = runner.plan(spec, True, None)
    scene = tmp_path / "model.blend"
    jobs = []
    if os.getenv("RUN_WORLD_METAL") == "1":
        frames = tmp_path / "frames"
        frames.mkdir()
        shot = w["shots"][0]
        jobs.append(({**shot, "frames": [shot["start"]]}, str(frames)))
    runner._worker(blender, tmp_path, w, scene, True, jobs, assets, tmp_path / "worker.log")
    if jobs:
        assert read_json(frames / "device.json")["engine"] == "CYCLES_METAL"
        assert (frames / "000000.png").is_file()
    check = """
import bpy
ob = bpy.data.objects["orb"]
tree = ob.active_material.node_tree
assert ob.data.attributes["Surface Toon"].data[0].value > .8
for key in ("Base Color","Roughness","Metallic","Subsurface Weight"):
    assert tree.nodes["Principled BSDF"].inputs[key].is_linked
assert any(n.type == "BSDF_TOON" and n.outputs[0].is_linked for n in tree.nodes)
"""
    if atlas:
        check += """
assert ob.data.uv_layers.active
assert any(n.type == 'TEX_IMAGE' and n.image.packed_file for n in tree.nodes)
"""
    subprocess.run(
        [
            blender,
            "-b",
            "--disable-autoexec",
            scene,
            "--python-exit-code",
            "1",
            "--python-expr",
            check,
        ],
        check=True,
        timeout=90,
    )


def test_registered_maps(tmp_path):
    args = fixture(tmp_path)
    spec = read_json(args[1])
    path = tmp_path / "optical.png"
    Image.new("RGBA", (96, 96), (32, 201, 0, 0)).save(path)
    subject = spec["subjects"]["part"]
    subject["appearance"] = dict(
        profile="skin",
        maps=dict(front=dict(file=path.name, sha256=sha256(path))),
        lights=dict(front=dict(direction=[0, 1, 0], fill=0.5)),
        zones=[dict(vertices=[0], profile="anime")],
    )
    args[1].write_text(json.dumps(spec))
    result = reconstruct.reconstruct(*args)["subjects"]["part"]["appearance"]
    data = read_json(Path(result["mesh"]))
    rows = data["optics_rgba"]
    assert [32, 201, 0, 0] in rows and rows[0][3] > 200
    assert any(row[2] > 0 for row in rows)
    assert any(c[1] > 150 for c in data["colors_srgb"])
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        reconstruct.reconstruct(*args)


def test_texel_atlas_is_pinned(tmp_path):
    args = fixture(tmp_path)
    result = change(args, "anime", atlas_size=1024)["appearance"]
    atlas = Path(result["albedo"])
    report = read_json(Path(result["report"]))
    mesh = read_json(Path(result["mesh"]))
    assert len(mesh["corner_uv"]) == 3 * len(mesh["faces"])
    assert report["unobserved_tile_pixels"] < 1024**2
    assert report["world"]["material"]["albedo"]["sha256"] == sha256(atlas)
    assert (Path(result["sandbox"]) / "albedo.bin").stat().st_size == 4 * 1024**2
    atlas.write_bytes(b"modified")
    with pytest.raises(ValueError, match="changed appearance"):
        change(args, "anime", atlas_size=1024)
