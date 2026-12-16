"""Exercise the part plan, solid gate and one-process assembly on saved inputs."""

import json
import subprocess
import sys

import pytest

from astrally import creation, sculta
from astrally.blender_bridge.runner import run_inline_script
from astrally.creation import Component, Creation, assemble, check_solids
from astrally.movie.project import sha256


def test_plan_without_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRALLY_SCULTA", "/unavailable")
    monkeypatch.setenv("BLENDER_PATH", "/unavailable")
    parts = {kind: dict(kind=kind) for kind in creation.REVIEWS}
    parts["approved"] = dict(kind="accessory", objects=["Charm"])
    spec = tmp_path / "creation.json"
    spec.write_text(json.dumps(dict(version="astrally.creation/1", parts=parts)))
    args = [sys.executable, "-m", "astrally.cli", "--json", "create-3d", str(spec), "--plan"]
    plan = json.loads(subprocess.check_output(args, text=True))
    assert plan["finish"] == "Blender"
    assert {k for k, v in plan["parts"].items() if v["geometry"] == "Sculta"} == {
        "mechanical",
        "architecture",
        "prop",
        "accessory",
    }
    assert all(row["review"] for row in plan["parts"].values())
    surface = plan["surface_plan"]
    assert set(surface["parts"]) == set(parts) - {"rig", "shot", "fx"}
    assert "silhouette" in surface["geometry"]
    assert "displacement" in surface["relief"] and "bump" in surface["relief"]
    assert "roughness" in surface["material"]
    assert "exposure" in surface["lighting"]
    assert list(tmp_path.iterdir()) == [spec]


def test_plan_without_surfaces():
    parts = {kind: dict(kind=kind) for kind in ("rig", "shot", "fx")}
    report = creation.plan(Creation(version="astrally.creation/1", parts=parts))
    assert "surface_plan" not in report
    assert set(report["parts"]) == set(parts)


@pytest.mark.parametrize(
    "row",
    [
        dict(kind="typo"),
        dict(kind="cloth", source="hair.sculta"),
        dict(kind="prop", source="master.blend"),
        dict(kind="accessory", objects=["Buckle"], source="b.sculta"),
        dict(kind="prop", positions_m=[[1, 0, 0], [1, 0, 0]]),
        dict(kind="prop", size_m=[1, 2, float("nan")]),
    ],
)
def test_invalid_route(row):
    with pytest.raises(ValueError):
        Component(**row)


def test_unsafe_or_incomplete_input(tmp_path):
    folder = tmp_path / "scene"
    folder.mkdir()
    outside = tmp_path / "panel.sculta"
    outside.write_text("panel=box(1,2,3)")
    output = folder / "staged.blend"
    recipe = Creation(version="astrally.creation/1", parts={"panel": dict(kind="prop")})
    with pytest.raises(ValueError, match="size_m"):
        assemble(recipe, folder, output, None, 30)
    part = recipe.parts["panel"]
    part.size_m = [1, 2, 3]
    part.source = "../panel.sculta"
    with pytest.raises(ValueError, match="local"):
        assemble(recipe, folder, output, None, 30)
    part.source = "panel.sculta"
    (folder / part.source).write_text(outside.read_text())
    (folder / "panel.transfer.glb").touch()
    with pytest.raises(ValueError, match="rig transfers"):
        assemble(recipe, folder, output, None, 30)
    assert not output.exists()


def test_solid_quality_report():
    panel = dict(
        watertight=True,
        consistent_winding=True,
        non_manifold_edges=0,
        non_manifold_verts=0,
        boundary_edges=0,
        degenerate_faces=0,
        nan_verts=0,
        signed_volume=1,
    )
    report = dict(parts={"panel": panel}, boolean_approximate=False)
    check_solids(report)
    with pytest.raises(ValueError, match="exact"):
        check_solids(dict(report, boolean_approximate=True))
    for key in panel:
        bad = dict(panel)
        bad[key] = not panel[key] if isinstance(panel[key], bool) else 1 - panel[key]
        with pytest.raises(ValueError, match="post"):
            check_solids(dict(report, parts={"panel": panel, "post": bad}))


@pytest.mark.blender
@pytest.mark.skipif(not sculta.executable(), reason="requires Sculta")
def test_saved_mixed_assembly_and_dimension_rejection(tmp_path):
    master, output = tmp_path / "master.blend", tmp_path / "stage.blend"
    result = run_inline_script(f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
obj = bpy.context.object
obj.name = "Performer"
obj.shape_key_add(name="Basis")
obj.shape_key_add(name="Smile")
obj.keyframe_insert(data_path="location", frame=1)
bpy.ops.wm.save_as_mainfile(filepath={str(master)!r})
""")
    assert result.success, result.stdout + result.stderr
    before = sha256(master)
    (tmp_path / "panel.sculta").write_text(
        'units("mm")\npanel=box(100,60,6)\npost=box(3,3,3,at=(150,0,0))'
    )
    panel = dict(kind="architecture", source="panel.sculta", size_m=[0.2015, 0.06, 0.006])
    recipe = Creation(
        version="astrally.creation/1",
        master=master.name,
        parts={
            "performer": dict(kind="character", objects=["Performer"]),
            "floor": dict(**panel, positions_m=[[0, 0, 0], [1, 0, 0]]),
            "extra": dict(**panel, positions_m=[[2, 0, 0]]),
        },
    )
    report = assemble(recipe, tmp_path, output, None, 60)
    assert sha256(master) == before
    assert sha256(output) == report["sha256"]
    assert len(report["solids"]) == len(report["reopened"]["size_m"]) == 1
    assert report["reopened"]["placements"] == {"floor": 2, "extra": 1}
    assert report["visual_review"] == "pending"
    checked = run_inline_script(f"""
import bpy
bpy.ops.wm.open_mainfile(filepath={str(output)!r}, use_scripts=False)
obj = bpy.context.scene.objects["Performer"]
assert "Smile" in obj.data.shape_keys.key_blocks and obj.animation_data.action
items = [o for o in bpy.context.scene.objects if o.instance_type == "COLLECTION"]
assert len(items) == 3 and len({{o.instance_collection for o in items}}) == 1
assert len(items[0].instance_collection.objects) == 2
""")
    assert checked.success, checked.stdout + checked.stderr
    with pytest.raises(ValueError, match="fresh"):
        assemble(recipe, tmp_path, output, None, 60)
    failed = tmp_path / "failed.blend"
    recipe.parts["extra"].size_m = [1, 2, 3]
    with pytest.raises(ValueError, match="extra: expected size_m"):
        assemble(recipe, tmp_path, failed, None, 60)
    recipe.parts["performer"].objects = ["Missing"]
    with pytest.raises(ValueError, match="Missing master object"):
        assemble(recipe, tmp_path, failed, None, 60)
    assert not failed.exists() and not list(tmp_path.glob(".astrally-*.blend"))
    assert sha256(master) == before
