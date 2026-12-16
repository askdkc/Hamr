"""Build, save and reopen an editable Endroll fitting study in Blender's Python."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

VIEWS = ["front", "front_right", "right", "back_right", "back", "back_left", "left", "front_left"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def loft(part):
    rows = part["sections"]
    count = 40 if part["name"] in ("torso", "head", "hair") else 20
    angles = np.arange(count) * math.tau / count
    points = []
    faces = []
    rings = rows.copy()
    if part["lining"]:
        rings.extend([[y, x, d, rx - 2, rd - 2] for y, x, d, rx, rd in reversed(rows)])
    for y, x, d, rx, rd in rings:
        points.extend(
            zip(
                x + rx * np.cos(angles),
                -d - rd * np.sin(angles),
                np.full(count, 620 - y),
                strict=True,
            )
        )
    n = len(points)
    for i in range(n if part["lining"] else n - count):
        j = i + 1 if (i + 1) % count else i + 1 - count
        faces.append([i, j, (j + count) % n, (i + count) % n])
    if not part["lining"]:
        faces.extend([list(reversed(range(count))), list(range(n - count, n))])
    return np.array(points), faces


def build_rig(data, scale):
    def pos(p):
        x, d, y = p
        return Vector((x, -d, 620 - y)) * scale

    bpy.ops.object.armature_add()
    rig = bpy.context.object
    rig.name = data["character"] + ".skeleton"
    rig.show_in_front = False
    rig.data.display_type = "STICK"
    bpy.ops.object.mode_set(mode="EDIT")
    edit = rig.data.edit_bones
    edit.remove(edit[0])
    for name, b in data["bones"].items():
        link = edit.new(name)
        link.head = pos(b["head"])
        link.tail = pos(b["tail"])
    for name, b in data["bones"].items():
        if b["parent"]:
            joint = edit[name]
            joint.parent = edit[b["parent"]]
            joint.use_connect = (joint.head - joint.parent.tail).length < 1e-6
    master = edit.new("stage")
    master.head = (0, 0, 0)
    master.tail = (0, 0, 0.08)
    master.use_deform = False
    edit["root"].parent = master
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def bind(obj, points, part, data, rig):
    names = part["weights"]
    distance = []
    for name in names:
        bone = data["bones"][name]
        a, b = [np.array([x, -d, 620 - y]) for x, d, y in [bone["head"], bone["tail"]]]
        vec = b - a
        t = np.clip((points - a) @ vec / (vec @ vec), 0, 1)
        distance.append(np.linalg.norm(points - a - t[:, None] * vec, axis=1))
    dist = np.array(distance)
    weights = np.exp(-(dist - dist.min(axis=0)) / 6)
    weights[weights < 0.004] = 0
    weights /= weights.sum(axis=0)
    for name, values in zip(names, weights, strict=True):
        group = obj.vertex_groups.new(name=name)
        for i in np.nonzero(values)[0]:
            group.add([int(i)], float(values[i]), "REPLACE")
    obj.parent = rig
    skin = obj.modifiers.new("Dual quaternion", "ARMATURE")
    skin.object = rig
    skin.use_deform_preserve_volume = True


def material(part, images):
    # Select one registered UV set for the whole body at a time. Independent
    # choices per triangle would splice different facial expressions together.
    mat = bpy.data.materials.new("ink." + part["name"])
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    add = tree.nodes.new
    link = tree.links.new
    incoming = add("ShaderNodeNewGeometry").outputs["Incoming"]
    base = add("ShaderNodeRGB").outputs[0]
    base.default_value = tuple((v / 255) ** 2.2 for v in bytes.fromhex(part["color"])) + (1.0,)
    # The UV choice belongs to a face, not to the image plane. If this
    # view used to occlude the polygon, use an adjacent view that saw it.
    # Reserve the base swatch for faces with no observation at all.
    horizontal = add("ShaderNodeVectorMath")
    horizontal.operation = "MULTIPLY"
    horizontal.inputs[1].default_value = (1, 1, 0)
    link(incoming, horizontal.inputs[0])
    unit = add("ShaderNodeVectorMath")
    unit.operation = "NORMALIZE"
    link(horizontal.outputs[0], unit.inputs[0])
    incoming = unit.outputs[0]
    choice = add("ShaderNodeValue").outputs[0]
    choice.default_value = -1
    for k, view in enumerate(VIEWS):
        angle = k * math.pi / 4
        dot = add("ShaderNodeVectorMath")
        dot.operation = "DOT_PRODUCT"
        link(incoming, dot.inputs[0])
        dot.inputs[1].default_value = (-math.sin(angle), -math.cos(angle), 0)
        choose = add("ShaderNodeMath")
        choose.operation = "GREATER_THAN"
        link(dot.outputs["Value"], choose.inputs[0])
        choose.inputs[1].default_value = math.cos(math.pi / 8) - 0.00001
        attr = add("ShaderNodeAttribute")
        attr.attribute_name = "source_" + view
        switch = add("ShaderNodeMixRGB")
        link(choose.outputs[0], switch.inputs[0])
        link(choice, switch.inputs[1])
        link(attr.outputs["Fac"], switch.inputs[2])
        choice = switch.outputs[0]
        for j, node in enumerate([dot, choose, attr, switch]):
            node.location = (-1200 + j * 240, -k * 390)
    result = base
    for k, view in enumerate(VIEWS):
        uv = add("ShaderNodeUVMap")
        uv.uv_map = view
        tex = add("ShaderNodeTexImage")
        tex.image = images[k]
        tex.extension = "EXTEND"
        link(uv.outputs[0], tex.inputs[0])
        choose = add("ShaderNodeMath")
        choose.operation = "COMPARE"
        link(choice, choose.inputs[0])
        choose.inputs[1].default_value = k + 1
        choose.inputs[2].default_value = 0.01
        valid = add("ShaderNodeMath")
        valid.operation = "MULTIPLY"
        link(choose.outputs[0], valid.inputs[0])
        link(tex.outputs["Alpha"], valid.inputs[1])
        mix = add("ShaderNodeMixRGB")
        link(valid.outputs[0], mix.inputs[0])
        link(result, mix.inputs[1])
        link(tex.outputs["Color"], mix.inputs[2])
        result = mix.outputs[0]
        for j, node in enumerate([uv, tex, choose, valid, mix]):
            node.location = (j * 240, -k * 395)
    emission = add("ShaderNodeEmission")
    emission.location = (1470, -1100)
    out = add("ShaderNodeOutputMaterial")
    out.location = (1700, -1100)
    link(result, emission.inputs[0])
    link(emission.outputs[0], out.inputs[0])
    return mat


def projection(points, k):
    theta = k * math.pi / 4
    c, s = math.cos(theta), math.sin(theta)
    return (
        points[:, 0] * c - points[:, 1] * s + 180,
        np.array([-s, -c, 0.0]),
        np.array([c, -s, 0.0]),
    )


def intervals(row, gap):
    occupied = np.flatnonzero(row)
    if not len(occupied):
        return []
    return np.array(
        [
            (part[0], part[-1] + 1)
            for part in np.split(occupied, np.where(np.diff(occupied) > gap)[0] + 1)
            if len(part) > 1
        ]
    )


def corrections(points, masks, geometry):
    """Match contiguous runs on each scan line with a smooth monotone map.

    Fill between successive rings before matching. A hip ring and a hand
    ring rarely share a sampled height, but overlap in the same scan line.
    """
    y = np.clip(np.rint(680 - points[:, 2]).astype(int), 0, 739)
    for k, mask in enumerate(masks):
        x, _, right = projection(points, k)
        raster = np.zeros_like(mask)
        start = 0
        for verts, polys in geometry:
            count = polys[0][3]
            rings = len(verts) // count
            rows = y[start : start + len(verts) : count]
            if rows[-1] == rows[0]:
                rings //= 2
                rows = rows[:rings]
            samples = x[start : start + rings * count].reshape(rings, count)
            start += len(verts)
            scan = np.arange(rows.min(), rows.max() + 1)
            lo = np.interp(scan, rows, samples.min(axis=1))
            hi = np.interp(scan, rows, samples.max(axis=1))
            for line, a, b in zip(scan, lo, hi, strict=True):
                raster[line, round(a) : round(b)] = True
        field = np.zeros((740, 360))
        for line in np.flatnonzero(raster.any(axis=1) & mask.any(axis=1)):
            a = intervals(raster[line], 3)
            b = intervals(mask[line], 6)
            if not len(a) or not len(b):
                continue
            if len(a) == len(b):
                old = a.ravel()
                new = b.ravel()
            else:
                old = a.ravel()[[0, -1]]
                new = b.ravel()[[0, -1]]
            if 255 < line < 450 and len(a) != len(b) and len(b) == 1:
                # Keep the exposed arm on the outermost border, preserve the
                # location of the middle run of clothing in the overlap.
                old = a.ravel()
                new = old.copy()
                new[0], new[-1] = b[0]
                new = np.maximum.accumulate(new - 0.2 * old) + 0.2 * old
            # Reject correspondences from a disappearing hand to the hip.
            # Respect contour orientation at gaps and keep a monotone map.
            if 340 < line < 450 and len(a) != len(b) and len(b) > 1:
                old = a.ravel()
                # Project the truncated hand only where both figures still
                # have a hand interval. A narrow island isn't a trouser edge.
                matches = np.asarray(
                    [b[np.argmin(np.abs(b[:, i % 2] - edge)), i % 2] for i, edge in enumerate(old)]
                )
                new = np.where(abs(matches - old) < 12, matches, old)
                new = np.maximum.accumulate(new - 0.2 * old) + 0.2 * old
            field[line] = np.interp(np.arange(360), old, np.clip(new - old, -26, 26))
        # Positive convolution of monotone maps preserves their order.
        smooth = np.pad(field, ((6, 6), (0, 0)), mode="edge")
        field = sum(smooth[i : i + 740] for i in range(13)) / 13
        left = np.clip(x.astype(int), 0, 358)
        change = field[y, left] + (x - left) * (field[y, left + 1] - field[y, left])
        yield points + change[:, None] * right


def chain_alignment(points, registered, geometry, parts, mask, skin, k):
    """Track torso and arms as distinct chains through overlap and occlusion.

    Fit the entire linked chain, including all five fingers, by one positive
    affine transformation per height. Retain the depth of every vertex,
    interpolating the displacement across hidden parts of each contour.
    """
    x, _, right = projection(points, k)
    y = np.rint(680 - points[:, 2]).astype(int)
    previous = (registered - points) @ right
    cols = np.arange(740)
    ids = {}
    spans = {}
    i = 0
    for part, (p, faces) in zip(parts, geometry, strict=True):
        n = len(p)
        name = part["name"]
        ids[name] = np.arange(i, i + n)
        count = faces[0][3]
        rows = y[i : i + n : count][: len(part["sections"])]
        rings = x[i : i + n].reshape(-1, count)[: len(rows)]
        lo = np.interp(cols, rows, rings.min(axis=1), left=np.inf, right=np.inf)
        hi = np.interp(cols, rows, rings.max(axis=1), left=-np.inf, right=-np.inf)
        spans[name] = np.stack([lo, hi], axis=1)
        i += n

    def envelope(names):
        arr = np.stack([spans[n] for n in names])
        return np.column_stack([arr[:, :, 0].min(axis=0), arr[:, :, 1].max(axis=0)])

    def smooth(arr, radius):
        kernel = np.hanning(2 * radius + 1)
        return np.convolve(arr, kernel / kernel.sum(), "same")

    def apply(names, before, after, start, end, radius=7):
        idx = np.concatenate([ids[n] for n in names])
        t = y[idx]
        active = (cols >= start) & (cols <= end) & np.isfinite(after).all(axis=1)
        active &= np.isfinite(before).all(axis=1)
        if not active.any():
            return
        src, dst = before[active], after[active]
        ratio = np.clip(
            np.diff(dst, axis=1)[:, 0] / np.maximum(np.diff(src, axis=1)[:, 0], 1), 0.62, 1.46
        )
        pivot = src.mean(axis=1)
        shift = dst.mean(axis=1) - pivot

        def profile(signal):
            return smooth(np.interp(cols, cols[active], signal), radius)[t]

        change = profile(shift) + (x[idx] - profile(pivot)) * (profile(ratio) - 1)
        weight = np.clip((t - start + 22) / 22, 0, 1) * np.clip((end + 14 - t) / 14, 0, 1)
        previous[idx] += (change - previous[idx]) * weight

    # Bound the first flared sleeve ring to the shoulder profile instead
    # of allowing a single isolated ring to create a horizontal ridge.
    edge = np.argmax(mask, axis=1), 360 - np.argmax(mask[:, ::-1], axis=1)
    for name in ("sleeve.L", "sleeve.R", "arm.L", "arm.R", "torso"):
        idx = ids[name]
        if not name.startswith("sleeve"):
            idx = idx[y[idx] < 235]
        t = y[idx]
        u = previous[idx] + x[idx]
        # A profile neck can project wholly to one side of the midline.
        # Scaling around the canvas centre in that case reverses the ring.
        lo, hi = edge[0][t], edge[1][t]
        outside = (lo >= 180) | (hi <= 180)
        squeeze = np.clip(
            np.minimum((180 - lo) / np.maximum(180 - u, 1), (hi - 180) / np.maximum(u - 180, 1)),
            0,
            1,
        )
        adjusted = 180 + (u - 180) * squeeze
        adjusted[outside] = np.clip(u[outside], lo[outside], hi[outside])
        previous[idx] += (adjusted - u) * 0.92
    if "tail0" in ids:
        head = ["head", "hair", "tail0", "tail1", "tail2", "neck"]
        outline = np.full((740, 2), np.nan)
        # Find the dominant opaque mass under each ring. A distant thin
        # strand must not drive the volume of the entire skull.
        for line in range(63, 181):
            score = np.r_[0, np.cumsum(np.where(mask[line], 1, -1.17))]
            lo = np.minimum.accumulate(score)
            b = np.argmax(score - lo)
            if b:
                a = np.argmin(score[:b])
                if b - a >= 15:
                    outline[line] = a, b
        apply(head, envelope(head), outline, 65, 160, 4)
    if "tail0" in ids and k not in (0, 4):
        neck = ["neck", "torso"]
        tail = ["tail0", "tail1", "tail2"]
        split = np.full((740, 2, 2), np.nan)
        orient = 1 if k < 4 else -1
        for line in range(160, 211):
            runs = intervals(mask[line, ::orient], 4)
            runs = np.array([r for r in runs if r[1] - r[0] >= 10])
            if len(runs) >= 2 and runs[0, 1] < 166 and runs[1, 0] < 190 and runs[1, 1] > 172:
                for j, r in enumerate(runs[:2]):
                    split[line, j] = r if orient == 1 else 360 - r[::-1]
        good = np.flatnonzero(np.isfinite(split[:, 0, 0]))
        if len(good) > 5:
            for j, names in enumerate([tail, neck]):
                apply(names, envelope(names), split[:, j], good.min(), good.max(), 7)
    if "tail0" in ids:
        for name in ["tail0", "tail1", "tail2", "neck", "torso", "head", "hair"]:
            idx = ids[name]
            t = y[idx]
            u = x[idx] + previous[idx]
            desired = np.stack([edge[0][t], edge[1][t]], axis=1).astype(float)
            broad = np.isfinite(outline[t, 0]) & (t < 159)
            desired[broad] = outline[t[broad]]
            clipped = np.clip(u, desired[:, 0], desired[:, 1])
            previous[idx] += (clipped - u) * 0.96
    # At the collar, the isolated neck and a loose lock can overlap in
    # height. Use the neck component for the collar instead of their hull.
    if k in (1, 2, 3, 5, 6, 7):
        for name in ("neck", "torso"):
            idx = ids[name]
            t = y[idx]
            for line in np.unique(t[(t > 142) & (t < 211)]):
                spans_here = intervals(mask[line], 2)
                if not len(spans_here):
                    continue
                candidates = [r for r in spans_here if r[1] - r[0] > 9]
                if not candidates:
                    continue
                target = min(candidates, key=lambda r: abs(np.mean(r) - 180))
                ring = idx[t == line]
                u = x[ring] + previous[ring]
                lo, hi = target
                length = max(1, np.ptp(u))
                if length > (hi - lo):
                    remap = lo + (u - u.min()) * (hi - lo) / length
                else:
                    remap = u + np.clip(0, lo - u.min(), hi - u.max())
                previous[ring] += remap - u
    if k in (2, 6):
        return points + previous[:, None] * right
    torso = ["torso", "leg.L", "leg.R"]
    body = envelope(torso)
    target = np.full_like(body, np.nan)
    start = int(y[ids["sleeve.L"]].max()) + 4
    end = int(y[ids["middle.L"]].max())
    for sign in [-1, 1]:
        suffix = ".L" if sign * math.cos(k * math.pi / 4) > 0 else ".R"
        arm = [n + suffix for n in ("arm", "palm", "index", "middle", "ring", "little", "thumb")]
        old = envelope(arm)
        dest = np.full_like(old, np.nan)
        for line in range(start, end + 22):
            side = slice(180, None) if sign > 0 else slice(179, None, -1)
            runs = intervals(mask[line, side], 4)
            if not len(runs):
                continue
            fence = runs[0, 1]
            near = np.flatnonzero(skin[line, side])
            near = near[near > 14]
            width = old[line, 1] - old[line, 0]
            if len(runs) > 1 and fence > 20:
                lo, hi = runs[1, 0], runs[-1, 1]
                if hi - lo >= 7:
                    dest[line] = 180 + sign * np.array([lo, hi])[::sign]
            elif len(near) > 2 and line <= end:
                lo, hi = near[0] - 1, near[-1] + 2
                if hi > fence - 5:
                    hi = fence
                    lo = min(lo, hi - width * 0.85)
                    fence = min(fence, max(lo + 6, (hi + lo) * 0.5))
                else:
                    lo = min(lo, hi - width * 0.85)
                dest[line] = 180 + sign * np.array([lo, hi])[::sign]
            elif line < end - 16:
                hi = fence
                lo = hi - width
                dest[line] = 180 + sign * np.array([lo, hi])[::sign]
                fence = hi - width * 0.3
            target[line, int(sign > 0)] = 180 + sign * fence
        apply(arm, old, dest, start, end)
    apply(torso, body, target, start, end + 20, 10)
    # Separate lower legs as soon as a stable opening is visible. Both
    # chains may still overlap in projection at the same scanline.
    legs = [["leg" + s, "shoe" + s] for s in (".L", ".R")]
    legs.sort(key=lambda names: x[ids[names[0]]].mean())
    splits = np.full((740, 2, 2), np.nan)
    for line in range(end + 30, 680):
        runs = intervals(mask[line], 3)
        if len(runs) < 2:
            continue
        gap = runs[1:, 0] - runs[:-1, 1]
        center = (runs[1:, 0] + runs[:-1, 1]) / 2
        j = np.argmax(gap - np.abs(center - 180) * 0.35)
        if (
            abs(center[j] - 180) > 38
            or min(runs[j, 1] - runs[0, 0], runs[-1, 1] - runs[j + 1, 0]) < 14
        ):
            continue
        splits[line] = [[runs[0, 0], runs[j, 1]], [runs[j + 1, 0], runs[-1, 1]]]
    runs = intervals(np.isfinite(splits[:, 0, 0]), 6)
    for a, b in runs:
        if b - a >= 23 and not (k in (3, 5) and b > 610):
            for j, names in enumerate(legs):
                apply(names, envelope(names), splits[:, j], a, b - 1, 5)

    aligned = points + previous[:, None] * right
    for sign in [-1, 1]:
        suffix = ".L" if sign * math.cos(k * math.pi / 4) > 0 else ".R"
        active = (
            np.flatnonzero(skin[end - 6 : end + 18, 180:].sum(axis=1) > 1)
            if sign > 0
            else np.flatnonzero(skin[end - 6 : end + 18, :180].sum(axis=1) > 1)
        )
        if len(active):
            amount = np.clip(active[-1] - 4, 0, 13)
            for n in ("palm", "index", "middle", "ring", "little", "thumb"):
                idx = ids[n + suffix]
                aligned[idx, 2] -= amount * np.clip((y[idx] - end + 40) / 40, 0, 1)
    return aligned


def fit(folder, out):
    data = json.loads((folder / "sections.json").read_text())
    if digest(folder / "views.json") != data["views_sha256"]:
        raise ValueError("Changed view registration")
    views = json.loads((folder / "views.json").read_text())
    name = data["character"]
    scale = data["normalised_height_m"] / 620
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene["review"] = "unapproved multiview fitting study"
    scene["source_sha256"] = views["source_sha256"]
    scene["sections_sha256"] = digest(folder / "sections.json")
    rig = build_rig(data, scale)
    mats = []
    masks = []
    skins = []
    for view in VIEWS:
        path = folder / (view + ".png")
        if digest(path) != views["registration"][view]["sha256"]:
            raise ValueError("Changed art")
        image = bpy.data.images.load(str(path))
        image.pack()
        mats.append(image)
        rgba = np.empty(740 * 360 * 4, np.float32)
        image.pixels.foreach_get(rgba)
        masks.append(rgba.reshape(740, 360, 4)[::-1, :, 3] > 0.5)
        r, g, b, _ = rgba.reshape(740, 360, 4)[::-1].transpose(2, 0, 1)
        skins.append(masks[-1] & (r > 0.47) & (g > 0.20) & (b > 0.135) & (r > b + 0.15))
    geometry = [loft(part) for part in data["parts"]]
    points = np.vstack([p for p, _ in geometry])
    faces = []
    offset = 0
    for pts, polys in geometry:
        faces.extend([[i + offset for i in poly] for poly in polys])
        offset += len(pts)
    fitpoints = list(corrections(points, masks, geometry))
    fitpoints = [
        chain_alignment(points, p, geometry, data["parts"], masks[k], skins[k], k)
        for k, p in enumerate(fitpoints)
    ]
    trees = [BVHTree.FromPolygons(p.tolist(), faces) for p in fitpoints]
    start = 0
    stats = {}
    face_index = 0
    for part, (pts, polys) in zip(data["parts"], geometry, strict=True):
        mesh = bpy.data.meshes.new(part["name"])
        mesh.from_pydata((pts * scale).tolist(), [], polys)
        mesh.update()
        obj = bpy.data.objects.new(part["name"], mesh)
        scene.collection.objects.link(obj)
        mesh.materials.append(material(part, mats))
        observed = mesh.attributes.new("view_bits", "INT", "FACE")
        obj.shape_key_add(name="Basis")
        coords = []
        dirs = []
        for k, arr in enumerate(fitpoints):
            current = arr[start : start + len(pts)]
            x, axis, _ = projection(current, k)
            coords.append(np.column_stack((x, 680 - current[:, 2])))
            dirs.append(axis)
            key = obj.shape_key_add(name=VIEWS[k])
            key.data.foreach_set("co", (current * scale).astype(np.float32).ravel())
            for frame in [k, k + 1, k + 2]:
                key.value = float(frame == k + 1)
                key.keyframe_insert(data_path="value", frame=frame)
        if obj.name == "head":
            y = 620 - pts[:, 2]
            for label, level in [("jaw", data["chin_y"] - 13), ("lid", data["eye_y"])]:
                key = obj.shape_key_add(name=label)
                moved = pts.copy()
                moved[:, 2] -= (
                    np.exp(-(((y - level) / 8) ** 2)) * np.clip(-pts[:, 1] / 30, 0, 1) * 4
                )
                key.data.foreach_set("co", (moved * scale).astype(np.float32).ravel())
        unobserved = []
        for k, view in enumerate(VIEWS):
            uv = mesh.uv_layers.new(name=view)
            values = coords[k][[loop.vertex_index for loop in mesh.loops]] / [360, -740] + [0, 1]
            uv.data.foreach_set("uv", values.astype(np.float32).ravel())
        observed = mesh.attributes["view_bits"]
        for poly in mesh.polygons:
            idx = list(poly.vertices)
            bits = 0
            for k in np.nonzero(np.array(dirs) @ np.asarray(poly.normal) > 0.04)[0]:
                patch = fitpoints[k][np.array(idx) + start]
                center = patch.mean(axis=0)
                # Also sample near the corners where a cuff, strap or the
                # edge of a lock may be only partly visible.
                for point in [center, *((patch - center) * 0.87 + center)]:
                    u = int(-point[0] * dirs[k][1] + point[1] * dirs[k][0] + 180)
                    v = int(680 - point[2])
                    if not (0 <= u < 360 and 0 <= v < 740 and masks[k][v, u]):
                        continue
                    hit = trees[k].ray_cast(Vector(point + dirs[k] * 400), Vector(-dirs[k]))
                    if hit[0] is not None and (hit[2] == face_index or hit[3] >= 397):
                        bits |= 1 << int(k)
                        break
            observed.data[poly.index].value = bits
            if not bits:
                unobserved.append(poly.index)
            face_index += 1
        bits = np.array([v.value for v in observed.data], dtype=np.int32)
        for k, view in enumerate(VIEWS):
            mapping = mesh.attributes.new("source_" + view, "FLOAT", "FACE")
            indices = np.zeros(len(bits), dtype=np.float32)
            for offset in (4, 3, -3, 2, -2, 1, -1, 0):
                index = (k + offset) % 8
                indices[(bits & (1 << index)) != 0] = index + 1
            mapping.data.foreach_set("value", indices)
        start += len(pts)
        obj["unobserved_faces"] = len(unobserved)
        stats[obj.name] = dict(faces=len(polys), inferred=unobserved)
        bind(obj, pts, part, data, rig)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.render.resolution_x = 360
    scene.render.resolution_y = 740
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.75, 0.75, 0.75)
    scene.frame_start = 1
    scene.frame_end = 8
    for k, view in enumerate(VIEWS):
        _, axis, _ = projection(points, k)
        bpy.ops.object.camera_add(location=Vector(axis * 4) + Vector((0, 0, 310 * scale)))
        cam = bpy.context.object
        cam.name = "view." + view
        cam.rotation_euler = Vector(-axis).to_track_quat("-Z", "Y").to_euler()
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = 740 * scale
        scene.timeline_markers.new(view, frame=k + 1).camera = cam
    scene.frame_set(1)
    scene.camera = bpy.data.objects["view.front"]
    dest = out / (name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=str(dest))
    bpy.ops.wm.open_mainfile(filepath=str(dest))
    scene = bpy.context.scene
    rig = bpy.data.objects[name + ".skeleton"]
    scene.frame_set(1)
    # Check an actual edit after reopening. Do not save the test pose.
    wrist = rig.pose.bones["palm.L"]
    palm = bpy.data.objects["palm.L"]

    def evaluated_points():
        bpy.context.view_layer.update()
        dep = bpy.context.evaluated_depsgraph_get()
        return np.array([v.co[:] for v in palm.evaluated_get(dep).data.vertices])

    original = evaluated_points()
    wrist.rotation_mode = "XYZ"
    wrist.rotation_euler[0] = math.radians(34)
    bent = evaluated_points()
    wrist.rotation_euler[0] = 0
    if (
        not np.allclose(evaluated_points(), original, atol=1e-6)
        or np.max(abs(bent - original)) < 0.001
    ):
        raise ValueError("Wrist edit did not propagate and restore")
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        invalid = sum(not e.is_manifold or not e.is_contiguous for e in bm.edges)
        unbound = sum(abs(sum(g.weight for g in v.groups) - 1) > 1e-5 for v in obj.data.vertices)
        stats[obj.name].update(
            bad_edges=invalid, unbound=unbound, volume=bm.calc_volume(signed=True)
        )
        if invalid or unbound or bm.calc_volume(signed=True) <= 0:
            raise ValueError(obj.name + " topology or binding failure")
        bm.free()
    (out / (name + ".json")).write_text(
        json.dumps(
            dict(
                sha256=digest(dest),
                parts=stats,
                bones=len(rig.data.bones),
                wrist_edit_m=float(np.max(abs(bent - original))),
                review="pending",
            )
        )
    )
    for k, view in enumerate(VIEWS):
        scene.frame_set(k + 1)
        scene.camera = bpy.data.objects["view." + view]
        scene.render.filepath = str(out / (name + "-" + view + ".png"))
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    root, output, actor = sys.argv[sys.argv.index("--") + 1 :]
    dest = Path(output).resolve()
    dest.mkdir(exist_ok=True)
    if (dest / (actor + ".blend")).exists():
        raise FileExistsError("Use a fresh output")
    fit(Path(root).resolve() / actor, dest)
