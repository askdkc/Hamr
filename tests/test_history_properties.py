"""Properties for the build and preset fixes listed in docs/TintAndInvariants.md."""

import json
import runpy
import sys
from copy import deepcopy
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Stub
from unittest.mock import Mock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from astrally.blender_bridge.e2e import create_e2e_config, generate_build_script
from astrally.core.constants import MB_LAB_BONE_MAP, VRM_25_BONE_NAMES
from astrally.core.errors import BuildError, SpecValidationError
from astrally.core.models import BodySpec
from astrally.core.pipeline import BuildPipeline
from astrally.core.presets import (
    CHARACTER_PRESETS,
    deep_merge,
    get_preset,
    resolve_preset,
    spec_to_dict,
    validate_preset,
)
from astrally.core.spec import Spec
from astrally.core.textures import hex_to_hsv
from astrally.core.validate import _is_valid_hex
from astrally.export import vrm
from astrally.scripts import build_avatar as avatar

presets = st.sampled_from(sorted(CHARACTER_PRESETS))
colors = st.integers(0, 0xFFFFFF).map(lambda n: f"#{n:06x}")
bones = st.sampled_from(VRM_25_BONE_NAMES)


@given(presets, colors, st.integers(100, 220), st.sampled_from(["hair", "face", "body"]))
def test_preset_roundtrip_and_mutation_isolation(name, color, height, key):
    original = deepcopy(CHARACTER_PRESETS[name])
    overrides = {"body": {"height_cm": height, "skin": {"base_hex": color}}}
    patch_copy = deepcopy(overrides)
    data = resolve_preset(name, overrides)
    raw = deepcopy(data)
    parsed = Spec.from_dict(data)
    assert data == raw and not validate_preset(parsed.character)
    assert parsed.character.body.skin.base_hex == color
    assert parsed.character.body.height_cm == height
    assert parsed.character.body.proportions == original["spec"]["body"]["proportions"]
    plain = spec_to_dict(parsed.character)
    assert Spec.from_dict(json.loads(json.dumps(plain))).to_dict() == plain
    data["body"]["skin"].clear()
    get_preset(name).spec[key].clear()
    parsed.character.body.proportions.clear()
    assert overrides == patch_copy and CHARACTER_PRESETS[name] == original
    assert get_preset(name).spec == original["spec"]


@given(presets, st.integers(100, 220), colors)
def test_nested_dataclasses_merge_as_plain_data(name, height, color):
    base = get_preset(name).spec
    body = BodySpec.from_dict(base["body"])
    body.height_cm = height
    patch_data = {"body": {"skin": {"base_hex": color}}}
    merged = deep_merge({"body": body}, patch_data)
    assert merged["body"]["height_cm"] == height
    assert merged["body"]["skin"]["base_hex"] == color
    merged["body"]["proportions"].clear()
    assert body.proportions == base["body"]["proportions"]


@given(
    presets,
    st.sampled_from(["body", "face", "hair"]),
    st.integers().filter(lambda x: x < 100 or x > 250),
)
def test_missing_sections_and_out_of_range_height(name, key, invalid):
    spec = resolve_preset(name, {"body": {"height_cm": invalid}})
    assert any("height_cm" in w for w in validate_preset(spec))
    del spec[key]
    assert any(f"Missing required key: {key}" in w for w in validate_preset(spec))


@given(colors, st.integers(1, 6), st.sampled_from(["+", "-", " ", "_", "０", "g", "\n"]))
def test_every_validated_color_can_be_converted(color, index, invalid):
    assert _is_valid_hex(color)
    assert all(0 <= x <= 1 for x in hex_to_hsv(color))
    bad = color[:index] + invalid + color[index + 1 :]
    assert not _is_valid_hex(bad)
    spec = resolve_preset("chibi_cute", {"hair": {"color": {"tips": bad}}})
    assert any("tips invalid hex" in error for error in validate_preset(spec))


@settings(max_examples=25)
@given(presets, st.text(min_size=1, max_size=25), colors)
def test_generated_script_compiles_and_embeds_only_spec(name, title, color):
    overrides = {"name": title, "hair": {"color": {"tips": color}}}
    with TemporaryDirectory() as work:
        config = create_e2e_config(name, output_dir=work, spec_overrides=overrides)
        script = generate_build_script(config)
        module = runpy.run_path(str(script))
    assert module["SPEC_DATA"] == resolve_preset(name, overrides)
    assert callable(module["main"])


@given(
    st.sampled_from(["mb-lab", "mb_lab", "mblab", "MB-Lab", "other"]),
    st.sampled_from(["io_scene_vrm", "vrm_addon_for_blender", "vrm", "other"]),
    st.sampled_from(["", "bl_ext.user_default."]),
)
def test_addon_probe_roundtrips_real_module_names(mb, addon, prefix):
    modules = [Stub(__name__=prefix + name) for name in (mb, addon)]

    def run(source, **kwargs):
        modules_by_name = {
            "addon_utils": Stub(modules=lambda: modules),
            "astrally.scripts.cycles_device": Stub(metal_devices=lambda: []),
        }
        with patch.dict(sys.modules, modules_by_name), patch("builtins.print") as output:
            exec(source, {})
        return Stub(stdout="Blender startup\n" + output.call_args.args[0])

    with patch("astrally.core.pipeline.run_inline_script", run):
        report = BuildPipeline()._check_blender_addons()
    assert report == {
        "vrm_addon": addon != "other",
        "mblab_addon": mb != "other",
        "metal_devices": [],
    }


@given(st.lists(st.booleans(), min_size=2, max_size=2))
def test_cancelled_init_has_one_retry_and_never_finalizes_failure(outcomes):
    ops = Mock()
    ops.init_character.side_effect = [{"FINISHED" if ok else "CANCELLED"} for ok in outcomes]
    bpy = Stub(ops=Stub(mbast=ops), data=Stub(objects=[Stub(type="MESH", name="body")]))
    if any(outcomes):
        avatar._generate_mblab_base(bpy)
    else:
        with pytest.raises(BuildError, match="mblab_init"):
            avatar._generate_mblab_base(bpy)
    assert ops.init_character.call_count == (1 if outcomes[0] else 2)
    assert ops.finalize_character.call_count == int(any(outcomes))


def rig(group, nested, on_data, names):
    obj = Stub(type="ARMATURE", data=Stub(bones=[Stub(name=n) for n in names]))
    owner = obj.data if on_data else obj
    owner.vrm_addon_extension = Stub(vrm1=group) if nested else group
    return Stub(data=Stub(objects=[obj]))


Bone = Enum("Bone", {key: key for key in VRM_25_BONE_NAMES})


@given(
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.sets(bones),
    st.sets(st.sampled_from(["jaw", "leftEye", "rightEye"])),
)
def test_mapping_is_explicit_local_and_respects_missing_bones(
    turbo, nested, on_data, use_enum, present, stubs
):
    source = avatar.TURBOSQUID_BONE_MAP if turbo else MB_LAB_BONE_MAP
    assert set(source) == set(VRM_25_BONE_NAMES) and len(set(source.values())) == 25
    before = source.copy()
    created = {key: key for key in stubs}
    expected = {**before, **created}
    slots = {(Bone[k] if use_enum else k): Stub(node=Stub(bone_name=None)) for k in before}
    table = Stub(human_bone_name_to_human_bone=lambda: slots)
    bpy = rig(
        Stub(humanoid=Stub(human_bones=table)),
        nested,
        on_data,
        [expected[k] for k in present | stubs],
    )
    avatar._apply_vrm_humanoid(
        bpy, {"base_type": "turbosquid" if turbo else "mblab"}, Stub(created_bones=created)
    )
    assert not table.initial_automatic_bone_assignment and not table.filter_by_human_bone_hierarchy
    assert source == before
    for key, prop in slots.items():
        name = getattr(key, "value", key)
        assert prop.node.bone_name == (expected[name] if name in present | stubs else None)


@given(
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.sampled_from(["L_Eye", "eye.R", "LeftEye", "Eye_R", "head"]),
)
def test_bilateral_blink_and_lowercase_look_at(turbo, nested, on_data, eye):
    entries = []

    def add():
        entries.append(Stub(node=Stub()))
        return entries[-1]

    blink = Stub(morph_target_binds=Stub(add=add))
    group = Stub(expressions=Stub(preset=Stub(blink=blink)), look_at=Stub())
    bpy = rig(group, nested, on_data, [eye])
    bpy.data.objects[0].data.bones[0].head_local = (1, 0, 0)
    names = (
        ["Blink_L", "Blink_R"]
        if turbo
        else ["Expressions_eyeClosedL_max", "Expressions_eyeClosedR_max"]
    )
    shape_keys = Stub(key_blocks=[Stub(name=n) for n in names])
    bpy.data.objects.append(Stub(type="MESH", name="face", data=Stub(shape_keys=shape_keys)))
    avatar._apply_vrm_expressions(bpy, {"base_type": "turbosquid" if turbo else "mblab"})
    avatar._apply_vrm_look_at(bpy, {})
    assert [entry.index for entry in entries] == names
    assert all(entry.node.mesh_object_name == "face" and entry.weight == 1 for entry in entries)
    assert group.look_at.type == ("expression" if eye == "head" else "bone")


@given(st.sampled_from(["FINISHED", "CANCELLED", "RUNNING_MODAL"]), st.text(max_size=20))
def test_headless_export_status(status, name):
    operator = Mock(return_value={status})
    group = Stub()
    arm = Stub(vrm_addon_extension=Stub(vrm1=group))
    bpy = Stub(data=Stub(objects={name: arm}), ops=Stub(export_scene=Stub(vrm=operator)))
    with TemporaryDirectory() as folder, patch.multiple(vrm, bpy=bpy, BLENDER_AVAILABLE=True):
        path = Path(folder) / "model.vrm"
        assert vrm.export_vrm(name, path) == (status == "FINISHED")
        operator.assert_called_once_with(
            "EXEC_DEFAULT", filepath=str(path), armature_object_name=name, ignore_warning=True
        )
        assert group.allow_non_humanoid_rig


@given(st.booleans(), st.booleans(), st.booleans())
def test_version_tracks_package_in_every_cli_mode(quiet, json_mode, no_color):
    from contextlib import redirect_stdout
    from io import StringIO

    import astrally
    from astrally.cli import cmd_version

    args = Stub(quiet=quiet, json=json_mode, no_color=no_color)
    with redirect_stdout(StringIO()) as stream:
        assert cmd_version(args) == 0
    output = stream.getvalue()
    if no_color or json_mode:
        assert "\x1b" not in output
    if json_mode:
        assert json.loads(output)["version"] == astrally.get_version()
        if quiet:
            assert len(output.splitlines()) == 1
    elif quiet:
        assert not output
    else:
        assert astrally.get_version() in output


@given(
    st.sampled_from(["glb", "vrm1", "blend"]),
    st.binary(max_size=256),
    st.sampled_from(["cancelled", "missing", "invalid"]),
)
def test_staging_never_replaces_previous_work_on_failure(fmt, existing, failure):
    from astrally.blender_bridge.runner import BlenderResult

    def build(script, *, script_args, **kwargs):
        target = Path(script_args[script_args.index("--output") + 1])
        assert target.parent != previous.parent
        if failure != "missing":
            target.write_bytes(b"partial")
        return BlenderResult(int(failure == "cancelled"), "", "", 0)

    spec = Spec.from_dict({"name": "Test"})
    with TemporaryDirectory() as work, patch("astrally.core.pipeline.run_blender_script", build):
        previous = Path(work) / ("test.vrm" if fmt == "vrm1" else f"test.{fmt}")
        previous.write_bytes(existing)
        result = BuildPipeline().build(spec, work, format=fmt, base_mesh="builtin")
        assert result.blender_result is not None and not result.success and result.errors
        assert list(Path(work).iterdir()) == [previous]
        assert previous.read_bytes() == existing


@given(
    colors, st.binary(min_size=1, max_size=256), st.floats(0, 1), st.sampled_from(["glb", "vrm"])
)
def test_variant_preserves_alpha_binary_chunk_and_source(color, geometry, alpha, suffix):
    import struct

    from astrally.export.variants import linear_rgb, variants
    from astrally.export.vrm_validator import parse_vrm_bytes

    pbr = {"baseColorFactor": [0, 0, 0, alpha]}
    model = {"materials": [{"name": "Hair", "pbrMetallicRoughness": pbr}]}
    payload = json.dumps(model).encode()
    payload += b" " * (-len(payload) % 4)
    geometry += b"\0" * (-len(geometry) % 4)
    tail = struct.pack("<I4s", len(geometry), b"BIN\0") + geometry
    header = struct.pack(
        "<4sIII4s", b"glTF", 2, 20 + len(payload) + len(tail), len(payload), b"JSON"
    )
    original = header + payload + tail
    with TemporaryDirectory() as work:
        source = Path(work) / f"base.{suffix}"
        source.write_bytes(original)
        out = source.parent / "variants"
        with pytest.raises(ValueError, match="Duplicate"):
            variants(source, "Hair", [color, color[1:].upper()], out)
        assert not out.exists()
        [path] = variants(source, "Hair", [color], out)
        raw = path.read_bytes()
        assert source.read_bytes() == original
        assert raw[20 + struct.unpack_from("<I", raw, 12)[0] :] == tail
        pbr["baseColorFactor"] = [*linear_rgb(color), alpha]
        assert parse_vrm_bytes(raw) == model


@given(presets, st.integers(-1, 14))
def test_shell_layer_warnings_agree_with_build_validation(name, layers):
    data = resolve_preset(name, {"hair": {"shell_layers": layers}})
    if 2 <= layers <= 10:
        assert not validate_preset(data)
        assert Spec.from_dict(data).character.hair.shell_layers == layers
    else:
        assert any("shell_layers" in warning for warning in validate_preset(data))
        with pytest.raises(SpecValidationError):
            Spec.from_dict(data)
