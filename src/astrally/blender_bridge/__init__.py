"""
Blender Bridge — Headless Blender subprocess bridge for Hamr.

Run inside Blender via ``--python``, or orchestrate from outside
via runner.py. The bridge never opens a GUI.
"""

from astrally.blender_bridge.compat import (
    MINIMUM_BLENDER,
    SUPPORTED_BLENDER_VERSIONS,
    BlenderCompatResult,
    BlenderVersion,
    check_blender_available,
    check_blender_compat,
    format_compat_report,
    get_blender_info,
    get_blender_version,
    meets_version,
    verify_addon_compatibility,
)
from astrally.blender_bridge.e2e import (
    E2E_TEST_SPECS,
    E2EBuildConfig,
    E2EBuildResult,
    create_e2e_config,
    estimate_build_stats,
    execute_blender_build,
    generate_build_script,
    simulate_build,
    stage_order,
    validate_e2e_config,
)
from astrally.blender_bridge.runner import (
    BlenderResult,
    run_blender_script,
    run_inline_script,
)

__all__ = [
    "BlenderResult",
    "run_blender_script",
    "run_inline_script",
    "BlenderVersion",
    "BlenderCompatResult",
    "MINIMUM_BLENDER",
    "SUPPORTED_BLENDER_VERSIONS",
    "check_blender_available",
    "get_blender_version",
    "check_blender_compat",
    "meets_version",
    "get_blender_info",
    "format_compat_report",
    "verify_addon_compatibility",
    "E2EBuildResult",
    "E2EBuildConfig",
    "E2E_TEST_SPECS",
    "create_e2e_config",
    "validate_e2e_config",
    "stage_order",
    "simulate_build",
    "generate_build_script",
    "estimate_build_stats",
    "execute_blender_build",
]
