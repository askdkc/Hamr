def waterline(s, fix=False):
    land = s.objects["Cove • scree and moss"]
    inv = land.matrix_world.inverted()
    support = [o for o in s.objects if o.name.startswith(("Pier foot", "Mooring"))]
    assert len(support) == 33
    gaps = []
    for o in support:
        vertices = [v for v in o.data.vertices if v.co.z < 0]
        p = o.matrix_world @ vertices[0].co
        loc = o.matrix_world.translation.copy()
        loc.z = 8
        hit, point, normal, face = land.ray_cast(inv @ loc, (0, 0, -1))
        assert hit
        bottom = (land.matrix_world @ point).z
        gap = p.z - bottom
        if gap > 0:
            gaps.append((o.name, round(gap, 3)))
        if fix and gap > -0.35:
            for v in vertices:
                v.co.z -= gap + 0.35
            o.data.update()
    print(len(support), "posts;", len(gaps), "above the bed", gaps)
    if not fix and gaps:
        raise ValueError(f"Unsupported dock posts: {gaps}")


if __name__ == "__main__":
    import bpy

    waterline(bpy.context.scene)
