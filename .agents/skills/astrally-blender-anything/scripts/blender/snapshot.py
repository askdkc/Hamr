"""Find out what the owner changed in a .blend before you rebuild over it.

    blender -b theirs.blend -P snapshot.py -- theirs.json
    blender -b mine.blend   -P snapshot.py -- mine.json
    python snapshot.py diff mine.json theirs.json

In a live Blender, exec this file and call snap(): it only reads.
"""
import hashlib, json, sys


def snap():
    import bpy, numpy as np
    def val(v):
        try: return round(v, 5) if isinstance(v, float) else v if isinstance(v, (int, str, bool)) or v is None else [round(float(x), 5) for x in v]
        except Exception: return type(v).__name__
    def tree(t): return {n.name: {'type': n.bl_idname, **{f'{i}:{s.name}': val(s.default_value) for i, s in enumerate(n.inputs) if hasattr(s, 'default_value') and not s.is_linked}} for n in t.nodes}
    def data(o):
        d = o.data
        if o.type == 'MESH': a = np.empty(len(d.vertices) * 3, 'f'); d.vertices.foreach_get('co', a); return [len(d.vertices), hashlib.md5(np.round(a, 4).tobytes()).hexdigest()[:10]]
        return [round(d.lens, 3)] if o.type == 'CAMERA' else [d.type, round(d.energy, 4), val(d.color)] if o.type == 'LIGHT' else None
    s = bpy.context.scene
    return {'objects': {o.name: {'matrix': [round(x, 4) for r in o.matrix_world for x in r], 'data': data(o), 'materials': [m.name for m in o.material_slots], 'hidden': [o.hide_render, o.hide_viewport], 'modifiers': [m.type for m in o.modifiers]} for o in bpy.data.objects},
            'materials': {m.name: tree(m.node_tree) for m in bpy.data.materials if m.node_tree},
            'scene': {'resolution': [s.render.resolution_x, s.render.resolution_y], 'samples': s.cycles.samples, 'view': s.view_settings.view_transform, 'look': s.view_settings.look, 'camera': s.camera and s.camera.name, 'frames': [s.frame_start, s.frame_end]}}


def diff(a, b):
    for k in ('objects', 'materials'):
        A, B = a[k], b[k]; ch = [x for x in A if x in B and A[x] != B[x]]; print(f'{k}: removed {sorted(set(A) - set(B))} added {sorted(set(B) - set(A))} changed {len(ch)}')
        for x in ch[:40]: print('  ', x, {q: (A[x].get(q), B[x].get(q)) for q in A[x].keys() | B[x].keys() if A[x].get(q) != B[x].get(q)})
    for q in a['scene']:
        if a['scene'][q] != b['scene'].get(q): print('scene', q, a['scene'][q], '->', b['scene'].get(q))


if __name__ == '__main__':
    if len(sys.argv) > 3 and sys.argv[1] == 'diff': diff(*(json.load(open(p)) for p in sys.argv[2:4]))
    elif '--' in sys.argv: json.dump(snap(), open(sys.argv[sys.argv.index('--') + 1], 'w'))
