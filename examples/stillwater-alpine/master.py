"""Render the camera-animated artist file directly, with the corrected subsurface timber lengths."""

from pathlib import Path

import bpy as b

s = b.context.scene
prefs = b.context.preferences.addons["cycles"].preferences
prefs.compute_device_type = "METAL"
prefs.refresh_devices()
for d in prefs.devices:
    d.use = d.type == "METAL"
assert any(d.use for d in prefs.devices)
s.cycles.device = "GPU"
s.render.use_persistent_data = True
s.render.resolution_x = 1440
s.render.resolution_y = 720
s.cycles.samples = 64
s.cycles.use_denoising = True
s.cycles.denoising_use_gpu = True
s.cycles.use_adaptive_sampling = False
out = Path("master")
out.mkdir(exist_ok=True)
for i in range(48):
    file = (out / f"{i:03}.png").resolve()
    if file.is_file():
        continue
    s.frame_set(i + 1)
    s.render.filepath = str(file)
    if b.ops.render.render(write_still=True) != {"FINISHED"}:
        raise RuntimeError(f"Failed to render frame {i + 1}")
