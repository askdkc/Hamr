"""Select current Cycles devices for this Blender process only."""

import argparse
import os
import sys

import bpy


def script_args():
    """Read direct Blender invocations with the Cycles option before or after worker args."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--cycles-device", choices=("CPU", "METAL"))
    options, args = parser.parse_known_args(sys.argv[sys.argv.index("--") + 1 :])
    if options.cycles_device:
        os.environ["ASTRALLY_CYCLES_DEVICE"] = options.cycles_device.lower()
    return args


def metal_devices():
    addon = bpy.context.preferences.addons.get("cycles")
    if not addon:
        return []
    prefs = addon.preferences
    if not any(row[0] == "METAL" for row in prefs.get_device_types(bpy.context)):
        return []
    # Preferences can retain disconnected devices. Ask Cycles for the live list.
    return [
        d
        for d in prefs.get_devices_for_type("METAL")
        if d.type == "METAL" and getattr(d, "meets_driver_requirement", True)
    ]


def configure(scene, device="auto"):
    if device == "auto":
        device = os.environ.get("ASTRALLY_CYCLES_DEVICE", "auto")
    if device not in ("auto", "cpu", "metal"):
        raise ValueError(f"Unknown Cycles device {device!r}")
    scene.render.engine = "CYCLES"
    devices = [] if device == "cpu" else metal_devices()
    if devices:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "METAL"
        ids = {d.id for d in devices}
        for d in prefs.devices:
            d.use = d.type == "METAL" and d.id in ids
        if prefs.has_active_device():
            scene.cycles.device = "GPU"
            scene.cycles.denoising_use_gpu = True
            return "metal"
    if device == "metal":
        raise RuntimeError("No usable Cycles Metal GPU in this Blender process")
    scene.cycles.device = "CPU"
    scene.cycles.denoising_use_gpu = False
    return "cpu"


def require_metal(scene):
    """Configure a GPU-only worker and report just the enabled, live Metal devices."""
    configure(scene, "metal")
    prefs = bpy.context.preferences.addons["cycles"].preferences
    return [d.name for d in prefs.devices if d.use and d.type == "METAL"]
