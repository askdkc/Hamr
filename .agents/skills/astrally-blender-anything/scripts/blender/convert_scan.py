"""Turn a GLB, FBX, USD(Z), STL or OBJ scan into the PLY that scan.py reads. Runs in Blender.

    blender -b -P convert_scan.py -- scan.glb scan.ply

Blender's importers apply the file's own up axis and units, and the PLY comes out z up.
"""
import os, sys
import bpy

src, dst = (os.path.abspath(p) for p in sys.argv[sys.argv.index('--') + 1:][:2]); ext = os.path.splitext(src)[1].lower()
usd = ('.usd', '.usda', '.usdc', '.usdz')
load = bpy.ops.import_scene.gltf if ext in ('.glb', '.gltf') else bpy.ops.import_scene.fbx if ext == '.fbx' else bpy.ops.wm.obj_import if ext == '.obj' else bpy.ops.wm.stl_import if ext == '.stl' else bpy.ops.wm.usd_import if ext in usd else None
if not load: sys.exit(f'cannot import {ext}')
bpy.ops.wm.read_homefile(use_empty=True); load(filepath=src)
n = sum(len(o.data.polygons) for o in bpy.context.scene.objects if o.type == 'MESH')
if not n: sys.exit('no mesh in the file')
bpy.ops.wm.ply_export(filepath=dst, export_normals=False, export_uv=False, export_colors='NONE', export_triangulated_mesh=True)
print('wrote', dst, n, 'faces')
