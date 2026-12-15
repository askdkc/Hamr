"""
Rig Forge — Bone mapping, rigging, and weight painting.

The skeleton beneath the skin. Every bone named, every joint placed.
Every vertex shall move smooth, every weight gradient true.
"""

from astrally.core.constants import VRM_25_BONE_NAMES
from astrally.export.vrm import MB_LAB_BONE_MAP, VRM_REQUIRED_BONES
from astrally.rigs.collision import (
    COLLIDER_REGIONS,
    CollisionMeshGenerator,
    CollisionMeshResult,
    compute_collider_radius,
    compute_collision_mesh_summary,
    generate_collider_list,
    validate_collision_config,
)
from astrally.rigs.poses import (
    POSE_PRESETS,
    VALID_BLEND_SHAPES,
    VALID_BONE_NAMES,
    BonePose,
    PosePreset,
    blend_poses,
    create_pose,
    get_pose,
    get_poses_by_category,
    list_categories,
    list_pose_names,
    pose_to_vrm,
    validate_pose,
)
from astrally.rigs.spring_bones import (
    BREAST_SPRING_PRESETS,
    CLOTHING_SPRING_PRESETS,
    DEFAULT_COLLIDERS,
    HAIR_SPRING_PRESETS,
    SpringBoneCollider,
    SpringBoneGroup,
    apply_spring_bones,
    configure_breast_spring,
    configure_clothing_spring,
    configure_hair_spring,
)
from astrally.rigs.spring_tuning import (
    SPRING_PRESETS,
    SpringBoneParams,
    blend_spring_params,
    create_spring_group,
    estimate_spring_energy,
    spring_group_to_vrm,
    spring_params_to_vrm,
    tune_spring_params,
    validate_spring_params,
)
from astrally.rigs.spring_tuning import SpringBoneGroup as SpringBoneParamsGroup
from astrally.rigs.stub_bones import (
    STUB_BONE_DEFS,
    StubBoneResult,
    compute_stub_position,
    create_missing_bones,
    detect_missing_bones,
    get_stub_bone_map,
)
from astrally.rigs.verify import (
    MB_LAB_NAMES_TO_VRM,
    VRM_BONE_HIERARCHY,
    RigReport,
    RigVerifier,
    check_hierarchy_graph,
    check_naming_conventions_pure,
    cmd_verify_rig,
    generate_rig_report,
    verify_bone_list,
)
from astrally.rigs.weights import (
    SMOOTH_REGIONS,
    WeightPaintEngine,
    WeightPaintReport,
    classify_deformation_quality,
    compute_quality_score,
    smooth_weight_map,
)

__all__ = [
    # Stub bones
    "MB_LAB_BONE_MAP",
    "VRM_REQUIRED_BONES",
    "VRM_25_BONE_NAMES",
    "STUB_BONE_DEFS",
    "StubBoneResult",
    "create_missing_bones",
    "detect_missing_bones",
    "compute_stub_position",
    "get_stub_bone_map",
    # Weight paint engine
    "SMOOTH_REGIONS",
    "WeightPaintEngine",
    "WeightPaintReport",
    "compute_quality_score",
    "classify_deformation_quality",
    "smooth_weight_map",
    # Rig verification
    "MB_LAB_NAMES_TO_VRM",
    "VRM_BONE_HIERARCHY",
    "RigReport",
    "RigVerifier",
    "verify_bone_list",
    "check_hierarchy_graph",
    "check_naming_conventions_pure",
    "generate_rig_report",
    "cmd_verify_rig",
    # Spring bones
    "SpringBoneGroup",
    "SpringBoneCollider",
    "HAIR_SPRING_PRESETS",
    "BREAST_SPRING_PRESETS",
    "CLOTHING_SPRING_PRESETS",
    "DEFAULT_COLLIDERS",
    "configure_hair_spring",
    "configure_breast_spring",
    "configure_clothing_spring",
    "apply_spring_bones",
    # Collision meshes
    "CollisionMeshResult",
    "COLLIDER_REGIONS",
    "CollisionMeshGenerator",
    "compute_collider_radius",
    "generate_collider_list",
    "compute_collision_mesh_summary",
    "validate_collision_config",
    # Spring tuning
    "SpringBoneParams",
    "SpringBoneParamsGroup",
    "SPRING_PRESETS",
    "validate_spring_params",
    "create_spring_group",
    "tune_spring_params",
    "blend_spring_params",
    "spring_params_to_vrm",
    "spring_group_to_vrm",
    "estimate_spring_energy",
    # Pose library
    "BonePose",
    "PosePreset",
    "POSE_PRESETS",
    "VALID_BONE_NAMES",
    "VALID_BLEND_SHAPES",
    "validate_pose",
    "create_pose",
    "blend_poses",
    "get_poses_by_category",
    "get_pose",
    "list_pose_names",
    "list_categories",
    "pose_to_vrm",
]
