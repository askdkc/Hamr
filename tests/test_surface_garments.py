"""Exercise every atlas slot against the real reference-locked costume consumer."""

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from astrally.costume.route import plan
from astrally.costume.schema import load
from astrally.movie.project import sha256
from astrally.surface.catalog import get, templates
from astrally.surface.garments import assemble, construction_plan, write_brief

IDS = [x["id"] for x in templates("garment")]
HERE = Path(__file__).resolve().parents[1]


def make_fit(template_id, tmp_path, *, full=False):
    recipe = construction_plan(template_id)
    owned = {p["id"]: p["mask_label"] for p in recipe["slots"]}
    body = {
        "id": "adult-body",
        "label": 254,
        "category": "body",
        "subtype": "proxy",
        "side": "center",
        "layer": 0,
        "material": "proxy",
        "finish": "skin",
        "count": 1,
        "objects": ["AdultBody"],
        "binding": "fixed",
        "intent": "Trusted synthetic ownership control, not a sculpture.",
    }
    camera = {
        "object": "Camera",
        "position_m": [0.0, -3.0, 1.0],
        "rotation_xyz_deg": [90.0, 0.0, 0.0],
        "projection": "ortho",
        "width_m": 2.0,
        "calibration": "Synthetic same-coordinate pin lookup control.",
    }
    mapping = {}
    for slot in recipe["slots"]:
        name = "Object-" + slot["id"]
        mapping[slot["id"]] = {
            "objects": [name],
            "anchors": {name: {"object": "AdultBody", "vertex": 4, "offset_m": [0.0, 0.0, 0.0]}},
        }
    all_ids = {body["id"]: body["label"], **owned}
    view_roles = recipe["requirements"]["required_views"] if full else ["front"]
    views = []
    for idx, role in enumerate(view_roles):
        h, w = 17, 40
        image = Image.new("RGB", (w, h), (idx, 235, 107))
        mask = Image.new("L", (w, h))
        for i, value in enumerate(all_ids.values()):
            # Each image receives distinct bytes; mask ownership is complete by construction.
            mask.putpixel((i, 2 + idx), value)
        img, msk = (tmp_path / f"{role}-{ext}.png" for ext in ("photo", "mask"))
        image.save(img)
        mask.save(msk)
        views.append(
            {
                "id": role,
                "role": "fit" if idx == 0 else "holdout",
                "frame": idx,
                "image": {"path": img.name, "sha256": sha256(img)},
                "mask": {"path": msk.name, "sha256": sha256(msk)},
                "camera": camera,
                "observations": {
                    pid: {"state": "observed", "note": "Synthetic ownership marker."}
                    for pid in all_ids
                },
            }
        )
    if full and template_id in {"kimono", "furisode", "yukata"}:
        views[0]["crossings"] = [{"front": "overlap", "back": "body-panels", "x": 2, "y": 2}]
    return {
        "version": "astrally.surface-garment-fit/1",
        "producer": "Test Fixture",
        "provenance": "Native consumer smoke check only: drawn ownership controls.",
        "body": body,
        "bindings": mapping,
        "poses": list(range(max(2, len(views)))),
        "views": views,
        "view_roles": {role: role for role in view_roles},
        "motion_frames": (
            {exercise: i for i, exercise in enumerate(recipe["requirements"]["joint_tests"])}
            if full
            else {}
        ),
    }


@pytest.mark.parametrize("template_id", IDS)
def test_all_atlas_garment_rows_make_a_native_costume_brief(tmp_path, template_id):
    draft = construction_plan(template_id)
    assert [p["source_label"] for p in draft["slots"]] == get(template_id)["parts"]
    assert [p["mask_label"] for p in draft["slots"]] == list(range(1, len(draft["slots"]) + 1))
    assert not draft["geometry_generated"]
    fit = make_fit(template_id, tmp_path)
    brief, coverage = assemble(template_id, fit)
    assert "back" in coverage["missing_view_roles"]
    path = tmp_path / "brief.json"
    pin = write_brief(brief, path)
    spec, actual_pin, sizes = load(path)
    assert actual_pin == pin and sizes == {"front": [40, 17]}
    assert all(
        get(p.material.removeprefix("Astrally::"))["category"] == "material" for p in spec.parts[1:]
    )
    stages = {s["step"]: s for s in plan(spec, pin)["stages"]}
    assert "motion" in stages
    if template_id in {
        "plate_full",
        "samurai",
        "fantasy_knight",
        "sci_fi_full",
        "powered_exo",
        "light_armor",
    }:
        assert "plates" in stages and "layers" in stages
        assert all(p.binding == "rigid" for p in spec.parts if p.category == "plate")


def test_semantics_distinguish_wrap_and_stretch_and_fur():
    wrap = construction_plan("kimono")
    slot = next(s for s in wrap["slots"] if s["id"] == "overlap")
    assert slot["side"] == "left"
    assert "wearer-left" in wrap["requirements"]["checks"][0]
    suit = construction_plan("leotard")
    assert suit["requirements"]["ease_fraction_u"] == -0.1
    assert "measure two directions" in suit["requirements"]["checks"][0]
    coat = construction_plan("fur_coat")
    assert any("fur_trim groom" in c for c in coat["requirements"]["checks"])
    qipao = construction_plan("qipao")
    assert any("2 negative-space side slits" in c for c in qipao["requirements"]["checks"])


def test_negative_controls_no_silent_ownership_and_no_overwrite(tmp_path):
    fit = make_fit("plate_full", tmp_path)
    unbound = copy.deepcopy(fit)
    unbound["bindings"].pop("knees")
    with pytest.raises(ValueError, match="slot bindings differ"):
        assemble("plate_full", unbound)
    changed = copy.deepcopy(fit)
    changed["bindings"]["knees"]["binding"] = "fixed"
    with pytest.raises(ValueError, match="plate requires rigid"):
        assemble("plate_full", changed)
    changed = copy.deepcopy(fit)
    changed["bindings"]["knees"]["material_id"] = "kimono"
    with pytest.raises(ValueError, match="not a material template"):
        assemble("plate_full", changed)
    changed = copy.deepcopy(fit)
    changed["body"]["label"] = 1
    with pytest.raises(ValueError, match="body mask label conflicts"):
        assemble("plate_full", changed)
    brief, _ = assemble("plate_full", fit)
    path = tmp_path / "brief.json"
    image = tmp_path / "front-photo.png"
    original = image.read_bytes()
    image.write_bytes(b"spoofed")
    with pytest.raises(ValueError, match="Reference changed"):
        write_brief(brief, path)
    assert not path.exists()
    image.write_bytes(original)
    before = write_brief(brief, path)
    with pytest.raises(FileExistsError):
        write_brief(brief, path)
    assert sha256(path) == before


def test_full_coverage_rejects_mislabel_and_wrapped_collar(tmp_path):
    fit = make_fit("kimono", tmp_path)
    with pytest.raises(ValueError, match="incomplete declared coverage"):
        assemble("kimono", fit, strict_coverage=True)
    fit["view_roles"]["back"] = "front"
    with pytest.raises(ValueError, match="view roles reuse a view"):
        assemble("kimono", fit)
    full = make_fit("kimono", tmp_path, full=True)
    brief, coverage = assemble("kimono", full, strict_coverage=True)
    assert all(not missing for missing in coverage.values())
    assert brief.views[0].crossings[0].front == "overlap"
    full["views"][0]["crossings"].clear()
    with pytest.raises(ValueError, match="register a front crossing"):
        assemble("kimono", full, strict_coverage=True)


def test_installed_cli_accepts_the_generated_brief_when_requested(tmp_path):
    cli = os.environ.get("ASTRALLY_TEST_CLI")
    if not cli:
        pytest.skip("explicitly select installed CLI")
    fit = make_fit("kimono", tmp_path, full=True)
    fitting = tmp_path / "fitting.json"
    fitting.write_text(json.dumps(fit), encoding="utf-8")
    source = tmp_path / "brief.json"
    built = subprocess.run(
        [
            cli,
            "surface",
            "garment",
            "kimono",
            "--strict-coverage",
            "--fit",
            str(fitting),
            "-o",
            str(source),
        ],
        check=True,
        text=True,
        capture_output=True,
        cwd=HERE,
    )
    result = json.loads(built.stdout)
    assert result["reference_integrity_verified"] and not result["geometry_generated"]
    planned = subprocess.run(
        [cli, "costume", "plan", str(source)], check=True, text=True, capture_output=True, cwd=HERE
    )
    assert json.loads(planned.stdout)["pin"] == result["pin"]


def test_render_contract_material_handoff_in_blender(tmp_path):
    from astrally.blender_bridge.runner import resolve_blender

    cli = os.environ.get("ASTRALLY_TEST_CLI")
    if not cli or os.environ.get("RUN_BLENDER") != "1":
        pytest.skip("explicitly select installed CLI and Blender")
    fit = make_fit("kimono", tmp_path, full=True)
    brief, _ = assemble("kimono", fit, strict_coverage=True)
    manifest = tmp_path / "brief.json"
    write_brief(brief, manifest)
    scene = tmp_path / "unshaded.blend"
    objnames = [x for p in brief.parts[1:] for x in p.objects]
    script = tmp_path / "build.py"
    script.write_text(
        "import bpy\n"
        "bpy.ops.object.select_all(action='SELECT')\nbpy.ops.object.delete()\n"
        "mat=bpy.data.materials.new('Unregistered pigment')\n"
        f"names={objnames!r}\n"
        "for j, name in enumerate(names):\n"
        "  bpy.ops.mesh.primitive_plane_add(size=2,location=(j*3,0,0))\n"
        "  obj=bpy.context.object\n  obj.name=name\n"
        "  obj.data.materials.append(mat)\n"
        "  if j==0:\n"
        "    copy=obj.copy(); copy.name='UnregisteredTwin'; "
        "bpy.context.collection.objects.link(copy)\n"
        f"bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})\n"
    )
    blender = resolve_blender()
    subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "-t",
            "2",
            "--python-exit-code",
            "1",
            "--python",
            str(script),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    before = sha256(scene)
    out = tmp_path / "styled"
    p = subprocess.run(
        [cli, "surface", "garment-style", str(manifest), "--scene", str(scene), "-o", str(out)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    saved = json.loads(p.stdout)
    assert saved["reopened"] and not saved["geometry_generated"]
    assert len(saved["applied"]) == len(objnames) == 6
    assert saved["source_sha256"] == sha256(scene) == before
    styled = out / "costume-styled.blend"
    assert saved["styled_sha256"] == sha256(styled)
    proc = subprocess.run(
        [
            blender,
            "-b",
            str(styled),
            "--disable-autoexec",
            "-t",
            "2",
            "--python-exit-code",
            "1",
            "--python-expr",
            "import bpy; "
            "assert bpy.data.objects['UnregisteredTwin'].data.materials[0].name "
            "== 'Unregistered pigment'; "
            "assert bpy.data.objects['Object-lining'].data.materials[0]['finish'] == 'fabric'; "
            "assert bpy.data.objects['Object-body-panels'].data.materials[0].name "
            "== 'Astrally::silk_crepe'",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0


def test_parameter_overrides_are_measured_seed_adjustments_not_silent_structure_changes():
    initial = construction_plan("kimono")
    source = initial["based_on"]["parameters"]
    planned = construction_plan("kimono", parameters={**source, "collision_margin_mm": 2.5})
    assert planned["based_on"]["parameters"]["collision_margin_mm"] == 1.0
    assert planned["requirements"]["collision_seed_mm"] == 2.5
    assert planned["slots"] == initial["slots"]
    with pytest.raises(ValueError, match="structural change"):
        construction_plan("kimono", parameters={**source, "obi_anchor": False})
    with pytest.raises(ValueError, match="sign"):
        construction_plan("kimono", parameters={**source, "ease_fraction_u": -0.1})
