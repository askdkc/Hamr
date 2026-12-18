"""Render a scene from the solved phone cameras, in background Blender.

    blender -b room.blend -P render_views.py -- OUT_DIR --frames 4,13,67 --scale 0.5 --samples 96
    blender -b room.blend -P render_views.py -- RAW_DIR --scale 0.25 --samples 64 --raw    # for fit_look.py

--raw skips exposure and haze and writes linear light (.npy). Never saves the .blend.
"""
import argparse, os, sys
import bpy, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kit import scale_haze, use_gpu

p = argparse.ArgumentParser(); p.add_argument('out'); p.add_argument('--frames', default='all'); p.add_argument('--scale', type=float, default=.5); p.add_argument('--samples', type=int, default=96); p.add_argument('--raw', action='store_true')
a = p.parse_args(sys.argv[sys.argv.index('--') + 1:]); out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True); s = bpy.context.scene; print('device', use_gpu())
want = None if a.frames == 'all' else {int(f) for f in a.frames.split(',')}; s.cycles.samples = a.samples; s.render.resolution_percentage = round(a.scale * 100); s.animation_data_clear()
for m in s.timeline_markers: m.camera = None
for o in sorted((o for o in bpy.data.objects if o.type == 'CAMERA' and 'frame' in o.keys()), key=lambda o: o['frame']):
    f = o['frame']
    if want and f not in want: continue
    s.camera = o; s.render.resolution_x, s.render.resolution_y = o['res_x'], o['res_y']; path = f'{out}/r_{f:03d}'; s.render.filepath = path
    if a.raw:
        s.render.use_compositing = False; s.view_settings.exposure = 0; s.render.image_settings.file_format = 'OPEN_EXR'; bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(path + '.exr'); x = np.empty(len(im.pixels), 'f'); im.pixels.foreach_get(x); np.save(path + '.npy', x.reshape(im.size[1], im.size[0], -1)[::-1, :, :3]); bpy.data.images.remove(im); os.remove(path + '.exr')
    else:
        scale_haze(o['res_y'] * a.scale); s.view_settings.exposure = o.get('exposure', 0); s.render.image_settings.file_format = 'PNG'; bpy.ops.render.render(write_still=True)
    print('RENDERED', f, flush=True)
