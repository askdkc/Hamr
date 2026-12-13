import bpy as b

s = b.context.scene
assert len([o for o in s.objects if o.type == "CAMERA"]) == 4
assert not b.data.libraries
assert not [
    im for im in b.data.images if im.filepath and not im.packed_file and im.source != "GENERATED"
]
root = next(o for o in s.objects if o.type == "EMPTY" and not o.parent)
for i in range(1, 49):
    s.frame_set(i)
    pos = s.camera.location - root.location
    u = (i - 1) / 47
    u = u * u * (3 - 2 * u)
    target = [2.6 * u, -28 + 4.8 * u, 3.1 - 0.53 * u]
    assert max(abs(a - t) for a, t in zip(pos, target, strict=True)) < 0.0001, (pos, target)
    if i in (1, 48):
        print(i, pos)
print(
    "Verified 48 frame transforms, 4 cameras, mesh count",
    len(b.data.meshes),
    "triangles",
    sum(len(m.loop_triangles) for m in b.data.meshes),
)
