"""Matched Cycles CPU / Metal stills. This does not export to Astrally Direct."""

import json
import sys
from pathlib import Path

import bpy


def compare(out, files):
    out.mkdir(parents=True, exist_ok=False)
    for src in files:
        bpy.ops.wm.open_mainfile(filepath=str(src.resolve()), load_ui=False, use_scripts=False)
        settings = bpy.context.preferences.addons["cycles"].preferences
        settings.compute_device_type = "METAL"
        devices = settings.get_devices_for_type("METAL")
        for d in devices:
            d.use = d.type == "METAL"
        gpu = [d.name for d in devices if d.type == "METAL" and d.use]
        if not gpu:
            raise ValueError("No Metal device")
        s = bpy.context.scene
        s.render.use_persistent_data = False
        s.render.resolution_x = s.render.resolution_y = 384
        s.cycles.samples = 6
        s.cycles.use_adaptive_sampling = False
        for frame in (1, 19, 58, 94, 142, 205):
            s.frame_set(frame)
            for backend in ("CPU", "GPU"):
                s.cycles.device = backend
                s.render.filepath = str(out / f"{src.stem}-{frame}-{backend}.png")
                bpy.ops.render.render(write_still=True)
        (out / (src.stem + ".json")).write_text(
            json.dumps({"device": gpu, "samples": 6, "blender": bpy.app.version_string}) + "\n"
        )


if __name__ == "__main__":
    dest, *paths = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    compare(dest.resolve(), paths)
