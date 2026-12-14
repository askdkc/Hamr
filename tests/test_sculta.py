"""Actual Sculta, GLB transfer, and background Blender interchange checks."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from astrally import sculta
from astrally.blender_bridge.runner import resolve_blender, run_inline_script
from astrally.export.scene_transfer import Glb
from astrally.harness import runner
from astrally.model import compile_model
from astrally.movie.project import sha256

native = pytest.mark.skipif(not sculta.executable(), reason="requires Sculta")
PANEL = 'panel=box(1,2,3) | mat("enamel",color=(1,1,1)) | unwrap()'


def cli(*args):
    cmd = [sys.executable, "-m", "astrally.cli", "--json", *args]
    return json.loads(subprocess.check_output(cmd, text=True, timeout=60))


def rigged(folder: Path) -> Path:
    """Two joints deform opposite ends of a textured panel. One animated morph."""
    source = folder / "panel.sculta"
    source.write_text(PANEL)
    for name, color in {
        "color": (180, 50, 30),
        "orm": (240, 90, 200),
        "normal": (128, 128, 255),
        "glow": (50, 100, 30),
    }.items():
        Image.new("RGB", (4, 4), color).save(folder / f"{name}.png")
    patch = dict(
        pbrMetallicRoughness=dict(
            baseColorTexture=dict(file="color.png"),
            metallicRoughnessTexture=dict(file="orm.png"),
            metallicFactor=0.9,
            roughnessFactor=0.4,
        ),
        occlusionTexture=dict(file="orm.png", strength=0.6),
        normalTexture=dict(file="normal.png", scale=0.8),
        emissiveTexture=dict(file="glow.png"),
        emissiveFactor=[0.1, 0.2, 0.3],
        extensions={"KHR_materials_clearcoat": {"clearcoatFactor": 0.75}},
    )
    maps = folder / "panel.pbr.json"
    maps.write_text(json.dumps({"enamel": patch}))
    original = folder / "original.glb"
    assert compile_model(source, original)["images"] == 4
    maps.unlink()
    glb = Glb(original.read_bytes())
    doc = glb.doc
    mesh = doc["meshes"][0]
    prim = mesh["primitives"][0]
    attrs = prim["attributes"]
    pos = glb.array(attrs["POSITION"], "VEC3").copy()

    def add(rows, kind="VEC3", byte=False, **extra):
        data = np.asarray(rows, dtype="u1" if byte else "<f4")
        view = glb.append(data.tobytes())
        doc["accessors"].append(
            dict(
                bufferView=view,
                count=len(rows),
                type=kind,
                componentType=5121 if byte else 5126,
                **extra,
            )
        )
        return len(doc["accessors"]) - 1

    attrs["JOINTS_0"] = add([[int(y > 0), 0, 0, 0] for x, y, z in pos], "VEC4", True)
    attrs["WEIGHTS_0"] = add([[1, 0, 0, 0]] * len(pos), "VEC4")
    mesh.update(weights=[0.0], extras={"targetNames": ["Flex"]})
    prim["targets"] = [
        {
            "POSITION": add(
                [[0, 0, 0.1 if x > 0 else 0] for x, y, z in pos], min=[0, 0, 0], max=[0, 0, 0.1]
            )
        }
    ]
    doc["nodes"][0]["skin"] = 0
    doc["nodes"].extend([dict(name="Root", children=[2]), dict(name="Tip", translation=[0, 1, 0])])
    doc["scenes"][0]["nodes"].append(1)
    matrices = np.tile(np.eye(4).ravel(), (2, 1))
    matrices[1, 13] = -1
    doc["skins"] = [
        dict(name="Hinge", joints=[1, 2], skeleton=1, inverseBindMatrices=add(matrices, "MAT4"))
    ]
    times = add([0, 1], "SCALAR", min=[0], max=[1])
    doc["animations"] = [
        dict(
            name="Move",
            samplers=[
                dict(input=times, output=add([[0, 1, 0], [0.5, 1, 0]]), interpolation="LINEAR"),
                dict(input=times, output=add([0, 1], "SCALAR"), interpolation="LINEAR"),
            ],
            channels=[
                dict(sampler=0, target=dict(node=2, path="translation")),
                dict(sampler=1, target=dict(node=0, path="weights")),
            ],
        )
    ]
    (folder / "panel.transfer.glb").write_bytes(glb.pack())
    source.write_text(PANEL.replace("1,2,3", "1.25,2,3"))
    return source


@native
def test_rich_scene_and_automatic_build(tmp_path):
    source = rigged(tmp_path)
    report = cli("build", source, "-o", tmp_path / "built")
    assert report["skins"] == 1 and report["clips"] == ["Move"]
    assert report["images"] == report["textures"] == 4
    donor = Glb((tmp_path / "panel.transfer.glb").read_bytes())
    path = Path(report["output_path"])
    scene = Glb(path.read_bytes())
    for key in ("textures", "images", "materials", "animations", "skins"):
        assert scene.doc[key] == donor.doc[key]
    assert scene.data[: len(donor.data)] == donor.data
    attrs = scene.doc["meshes"][0]["primitives"][0]["attributes"]
    assert {"JOINTS_0", "WEIGHTS_0", "TEXCOORD_0"} <= attrs.keys()
    assert np.ptp(scene.array(attrs["POSITION"], "VEC3")[:, 0]) == pytest.approx(1.25)
    assert (
        scene.doc["materials"][0]["extensions"]["KHR_materials_clearcoat"]["clearcoatFactor"]
        == 0.75
    )
    copied = tmp_path / "direct.glb"
    cli("model", path, "-o", copied)
    assert copied.read_bytes() == path.read_bytes()
    with pytest.raises(ValueError, match="fresh"):
        compile_model(source, copied)
    source.write_text("panel=cyl(2,3)")
    with pytest.raises(ValueError, match="Topology"):
        compile_model(source, tmp_path / "bad.glb")
    assert not (tmp_path / "bad.glb").exists()


def test_discovery(monkeypatch):
    monkeypatch.delenv("ASTRALLY_SCULTA", raising=False)
    monkeypatch.setattr(sculta.shutil, "which", lambda _: None)
    assert sculta.primitive("box") is None
    monkeypatch.setenv("ASTRALLY_SCULTA", "/missing")
    with pytest.raises(ValueError, match="not executable"):
        sculta.primitive("box")


@native
def test_invalid_source_and_map_fail_closed(tmp_path):
    script = tmp_path / "x.sculta"
    target = tmp_path / "test.glb"
    script.write_text('a=load("other.glb")')
    with pytest.raises(ValueError, match="filesystem import disabled"):
        compile_model(script, target)
    script.write_text(PANEL.split(" | unwrap")[0])
    maps = tmp_path / "x.pbr.json"
    maps.write_text(json.dumps({"enamel": {"normalTexture": {"file": "../escape.png"}}}))
    with pytest.raises(ValueError, match="inside"):
        compile_model(script, target)
    Image.new("RGB", (4, 4)).save(tmp_path / "normal.png")
    maps.write_text(json.dumps({"enamel": {"normalTexture": {"file": "normal.png"}}}))
    with pytest.raises(ValueError, match="UV set"):
        compile_model(script, target)
    assert not target.exists()


def world_input(root, asset):
    path = root / "world.json"
    path.write_text(
        json.dumps(
            dict(
                version="astrally.world/1",
                brief="Hinge test",
                width=128,
                height=128,
                samples=1,
                materials=dict(matte=dict(color=[0.6, 0.6, 0.6])),
                models=dict(
                    hinge=dict(
                        geometry="scene",
                        mesh=dict(file=asset.name, sha256=sha256(asset)),
                        position=[0, 0, 0],
                        scale=[1, 1, 1],
                    ),
                    base=dict(material="matte", position=[0, 0, -1.6], scale=[1, 1, 0.1]),
                    ball=dict(
                        material="matte", geometry="sphere", position=[2, 0, 0], scale=[0.2] * 3
                    ),
                ),
                cameras=dict(front=dict(position=[0, -9, 0], target=[0, 0, 0])),
                lights=dict(
                    sun=dict(
                        kind="sun", position=[2, -3, 1], target=[0, 0, 0], power=2, color=[1] * 3
                    )
                ),
                shots=dict(show=dict(start=0, end=25, camera="front", intent="Check movement")),
            )
        )
    )
    return runner.plan(
        path, True, None, lambda: ("unused", dict(numpy="test", ffmpeg="test", ffprobe="test"))
    )


@native
def test_pinned_sculta_world(tmp_path):
    source = tmp_path / "solid.sculta"
    source.write_text(PANEL)
    _, assets, world, plan = world_input(tmp_path, source)
    assert len(world["models"]["base"]["sculta"]["vertices"]) == 8
    assert len(world["models"]["ball"]["sculta"]["faces"]) == 512
    assert assets[world["models"]["hinge"]["mesh"]][0][:4] == b"glTF"
    source.write_text("panel=cyl(1,2)")
    with pytest.raises(ValueError, match="stale"):
        runner.plan(tmp_path / "world.json", True, None, lambda: (None, {}))
    assert world_input(tmp_path, source)[3]["world_key"] != plan["world_key"]


@native
@pytest.mark.blender
def test_real_blender_interchange(tmp_path):
    script = rigged(tmp_path)
    glb, blend = tmp_path / "animated.glb", tmp_path / "editable.blend"
    compile_model(script, glb)
    compile_model(glb, blend)
    exported = compile_model(blend, tmp_path / "return.glb")
    assert exported["skins"] and exported["animations"] and exported["textures"]
    _, assets, world, _ = world_input(tmp_path, glb)
    master = tmp_path / "world.blend"
    runner._worker(
        resolve_blender(), tmp_path, world, master, True, [], assets, tmp_path / "worker.log"
    )
    audit = json.loads((tmp_path / "world-audit.json").read_text())
    assert audit["geometry"]["hinge"] == {"meshes": 1, "armatures": 1, "faces": 12}
    second = compile_model(script, tmp_path / "next.glb", transfer=tmp_path / "return.glb")
    assert second["skins"] == second["animations"] == 1
    for path in (blend, master):
        checked = run_inline_script(f"""
import bpy
bpy.ops.wm.open_mainfile(filepath={str(path)!r}, use_scripts=False)
s=bpy.context.scene
mesh=next(o for o in s.objects if o.type=='MESH' and o.find_armature())
assert len(mesh.find_armature().data.bones)==2 and len(mesh.data.uv_layers)>0
assert 'Flex' in mesh.data.shape_keys.key_blocks
assert len([i for i in bpy.data.images if i.packed_file]) >= 4
shader=mesh.data.materials[0].node_tree.nodes.get('Principled BSDF')
for key in ('Base Color','Roughness','Metallic','Normal','Emission Color'):
    assert shader.inputs[key].is_linked, key
assert abs(shader.inputs['Coat Weight'].default_value-0.75)<1e-5
def x(frame):
    s.frame_set(frame)
    obj=mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return max((obj.matrix_world @ v.co).x for v in obj.data.vertices)
start=1 if s.get("astrally_world") else 0
for i in range(25):
    assert abs(x(start+i)-0.625-0.5*i/24)<1e-4, (i, x(start+i))
print('TRANSFER_OK')
""")
        assert "TRANSFER_OK" in checked.stdout, checked.stdout + checked.stderr
