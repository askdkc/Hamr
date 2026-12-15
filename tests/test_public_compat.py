"""Existing keyword arguments and public re-exports remain usable."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from astrally import face, materials
from astrally.core import build
from astrally.core.pipeline import BuildPipeline, PipelineResult
from astrally.export import vrm
from astrally.materials import mtoon


def test_builder_format_alias(tmp_path, monkeypatch):
    spec = tmp_path / "sample.yaml"
    result = PipelineResult(success=True, spec_path=spec, output_path=tmp_path / "sample.glb")
    run = Mock(return_value=result)
    monkeypatch.setattr(BuildPipeline, "build", run)
    for options in ({"format": "glb"}, {"output_format": "glb"}):
        assert build(spec, tmp_path, **options) == result.output_path
        run.assert_called_with(spec, tmp_path, "glb", None, True)
    with pytest.raises(TypeError):
        build(spec, tmp_path, format="blend", output_format="glb")


def test_vrm_license_alias(monkeypatch):
    armature = Mock()
    armature.vrm_addon_extension.vrm1.meta = meta = SimpleNamespace()
    bpy = Mock()
    bpy.data.objects.get.return_value = armature
    monkeypatch.setattr(vrm, "BLENDER_AVAILABLE", True)
    monkeypatch.setattr(vrm, "bpy", bpy)
    assert vrm.setup_vrm_metadata("Rig", license="Original")
    assert meta.license == "Original"
    assert vrm.setup_vrm_metadata("Rig", license_name="Updated")
    assert meta.license == "Updated"


def test_public_expression_and_material_exports():
    assert face.ExpressionBinder is face.expressions.ExpressionBinder
    assert mtoon.mtoon_config_to_glTF_material is mtoon.mtoon_config_to_gltf_material
    assert materials.mtoon_config_to_glTF_material is mtoon.mtoon_config_to_gltf_material
