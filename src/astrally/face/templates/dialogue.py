"""Anime dialogue. Retarget Studio's 3D lip loops to an articulated cheek surface."""

import bpy
import numpy as np
from sculpt import EXPRESSION, VOWELS, key, paint


def view_driver(key, root, camera, side):
    driver = key.driver_add("value").driver
    # Dot of the head's local X and camera backward axes. Normalise both
    # because the head and camera may be mounted on differently scaled rigs.
    for target, axis, letters in [(root, 0, "abc"), (camera, 2, "uvw")]:
        for i, letter in enumerate(letters):
            var = driver.variables.new()
            var.type = "SINGLE_PROP"
            var.name = letter
            var.targets[0].id = target
            var.targets[0].data_path = f"matrix_world[{axis}][{i}]"
    strength = driver.variables.new()
    strength.type = "SINGLE_PROP"
    strength.name = "weight"
    strength.targets[0].id = root
    strength.targets[0].data_path = '["Dialogue"]'
    # Smooth half cosine from 20 to 90 degrees. No discontinuity at the centre.
    dot = "(a*u+b*v+c*w)/sqrt(max(.000001,(a*a+b*b+c*c)*(u*u+v*v+w*w)))"
    driver.expression = f"weight*.5*(1-cos(pi*min(1,max(0,({side}*{dot}-.34)/.66))))"


def seam_indices(head):
    coords = np.array([v.co[:] for v in head.data.vertices])

    def ordered(half):
        return [
            int(np.argmin(((coords - coords[i] * [-1, 1, 1]) ** 2).sum(axis=1)))
            for i in half[:0:-1]
        ] + half

    return ordered([767, 230, 289, 231, 233, 310, 232, 238]), ordered(
        [768, 237, 288, 235, 236, 302, 234, 238]
    )


def install(root, camera):
    root["Dialogue"] = 1.0
    root.id_properties_ui("Dialogue").update(default=1.0, min=0.0, max=1.0)
    head = bpy.data.objects["Studio Head"]
    lip = bpy.data.objects["Lip seam"]
    lip.hide_render = lip.hide_viewport = True
    upper, lower = seam_indices(head)
    ks = head.data.shape_keys.key_blocks
    # Generate an editable continuous mouth strip with a separate tapered ink border.
    m = bpy.data.meshes.new("Dialogue • lip loops")
    ob = bpy.data.objects.new("Dialogue • cheek", m)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = root
    layers = [-0.01, 0, 0.17, 0.48, 0.69, 0.90, 1, 1.01]
    n = len(upper)
    t = np.linspace(0, 1, n)

    def points(mode):
        target = ks[mode]
        a = np.array([target.data[i].co[:] for i in upper])
        b = np.array([target.data[i].co[:] for i in lower])
        output = []
        for j, v in enumerate(layers):
            pos = b + (a - b) * v
            pos[:, 1] = -1.25
            thick = 0.006 * np.sin(t * np.pi) ** 0.5
            if j == 0:
                pos[:, 2] -= thick * 0.78
            if j == len(layers) - 1:
                pos[:, 2] += thick
            output.append(pos)
        return np.vstack(output)

    faces = [(j, j + 1, j + n + 1, j + n) for j in range(n * (len(layers) - 1)) if (j + 1) % n]
    basis = points("Basis")
    m.from_pydata(basis.tolist(), [], faces)
    m.update()
    for tone in ["752d40", "dc787d", "b75260", "67283e", "591c34", "fff1da", "70293a"]:
        m.materials.append(paint("Dialogue ink", tone))
    for f in m.polygons:
        f.material_index = f.index // (n - 1)
    for mode in [*VOWELS, *EXPRESSION, "ID.MouthWidth", "ID.Length"]:
        if mode in VOWELS + ["Surprise"]:
            variables = dict(zip("aiueoh", [*VOWELS, "Surprise"], strict=True))
            var = next(k for k, b in variables.items() if b == mode)
            key(ob, mode, points(mode), root, variables, var + "/max(1,a+i+u+e+o+h)")
        else:
            key(ob, mode, points(mode), root)
    # Keep the anatomical seam closed. The jaw still follows the vowels.
    base = np.array([item.co[:] for item in ks[0].data])
    for mode in [*VOWELS, *EXPRESSION]:
        p = np.array([item.co[:] for item in ks[mode].data])
        weight = np.clip((-base[:, 2] - 0.688) / 0.16, 0, 1)
        ks[mode].data.foreach_set("co", (base + (p - base) * weight[:, None]).astype("f").ravel())
    for i in [1, 2]:
        head.data.materials[i] = head.data.materials[0]
    ids = np.flatnonzero(
        (abs(base[:, 2] - basis[7, 2]) < 0.12) & (abs(base[:, 0]) < 0.31) & (base[:, 1] < -0.59)
    )
    head.vertex_groups["Outline"].add(ids.tolist(), 0.023, "REPLACE")
    flush = head.data.color_attributes["Flush"]
    for idx in ids:
        flush.data[int(idx)].color = (*np.array([1, 0.89, 0.809]) ** 2.2, 1)
    for side, label in [(1, "L"), (-1, "R")]:
        target = ob.shape_key_add(name="Cheek." + label, from_mix=False)
        p = basis.copy()
        p[:, 2] += 0.04 * side * p[:, 0]
        p[:, 0] = p[:, 0] * 0.54 + side * 0.431
        target.data.foreach_set("co", p.astype("f").ravel())
        view_driver(target, root, camera, side)
        # Rotate vowel-width deltas too. Otherwise narrow vowels collapse in profile.
        for mode in [*VOWELS, "Surprise", "ID.MouthWidth"]:
            corrective = ob.shape_key_add(name=mode + "." + label, from_mix=False)
            q = np.array([pt.co[:] for pt in m.shape_keys.key_blocks[mode].data]) - basis
            p = basis.copy()
            p[:, 0] += -0.46 * q[:, 0] + 0.59 * side * q[:, 2]
            p[:, 2] += 0.04 * side * q[:, 0]
            corrective.data.foreach_set("co", p.astype("f").ravel())
            driver = corrective.driver_add("value").driver
            for name, channel in [("angle", target), ("amount", m.shape_keys.key_blocks[mode])]:
                v = driver.variables.new()
                v.type = "SINGLE_PROP"
                v.name = name
                v.targets[0].id_type = "KEY"
                v.targets[0].id = m.shape_keys
                v.targets[0].data_path = channel.path_from_id("value")
            driver.expression = "angle*amount"
    sub = ob.modifiers.new("Lip edge", "SUBSURF")
    sub.levels = sub.render_levels = 2
    wrap = ob.modifiers.new("Conform to cheek", "SHRINKWRAP")
    wrap.target = head
    wrap.wrap_method = "PROJECT"
    wrap.use_project_x = wrap.use_project_z = False
    wrap.use_project_y = True
    wrap.use_positive_direction = True
    wrap.use_negative_direction = False
    wrap.offset = 0.009
    root.update_tag()
    bpy.context.view_layer.update()
    return ob
