"""
Export Forge — VRM 1.0 and GLB headless export.

The final quench. The blade leaves the forge and enters the world.
"""

from astrally.export.animation_clips import (
    MB_LAB_TO_VRM,
    PRESET_CLIPS,
    AnimationClip,
    AnimationKeyframe,
    clip_to_gltf_animation,
    create_clip,
    create_keyframe,
    get_preset_clips,
    keyframes_to_dict,
    validate_clip,
)
from astrally.export.first_person import (
    FP_AUTO,
    FP_BOTH,
    FP_FIRST_PERSON_ONLY,
    FP_THIRD_PERSON_ONLY,
    VALID_FP_ANNOTATIONS,
    FirstPersonConfig,
    classify_mesh_for_fp,
    configure_first_person,
    configure_first_person_pure,
)
from astrally.export.glb import export_glb
from astrally.export.vrm import (
    MB_LAB_BONE_MAP,
    VRM_REQUIRED_BONES,
    export_vrm,
    setup_vrm_expressions,
    setup_vrm_humanoid,
    setup_vrm_look_at,
    setup_vrm_metadata,
)
from astrally.export.vrm_validator import (
    VRMValidationResult,
    VRMValidator,
    extract_json_chunk,
    is_valid_vrm_binary,
    parse_vrm_bytes,
)

__all__ = [
    # VRM export
    "MB_LAB_BONE_MAP",
    "VRM_REQUIRED_BONES",
    "setup_vrm_humanoid",
    "setup_vrm_metadata",
    "setup_vrm_expressions",
    "setup_vrm_look_at",
    "export_vrm",
    # GLB export
    "export_glb",
    # First-person annotations
    "FirstPersonConfig",
    "FP_AUTO",
    "FP_BOTH",
    "FP_THIRD_PERSON_ONLY",
    "FP_FIRST_PERSON_ONLY",
    "VALID_FP_ANNOTATIONS",
    "classify_mesh_for_fp",
    "configure_first_person_pure",
    "configure_first_person",
    # VRM validator
    "VRMValidationResult",
    "VRMValidator",
    "parse_vrm_bytes",
    "extract_json_chunk",
    "is_valid_vrm_binary",
    # Animation clips
    "AnimationKeyframe",
    "AnimationClip",
    "PRESET_CLIPS",
    "create_keyframe",
    "create_clip",
    "validate_clip",
    "keyframes_to_dict",
    "get_preset_clips",
    "clip_to_gltf_animation",
    "MB_LAB_TO_VRM",
]
