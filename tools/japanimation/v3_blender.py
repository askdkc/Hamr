"""Upgrade a COPY of an Endroll master. Evaluate off-grid geometry after reopening."""

import hashlib
import json
import math
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector

VIEWS = ["front", "front_right", "right", "back_right", "back", "back_left", "left", "front_left"]
DIGITS = ["thumb", "index", "middle", "ring", "little"]
FIRST = {"action": 1200, "line": 2400, "run": 2880}
V = Vector


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def insert(owner, attr, frame):
    owner.keyframe_insert(data_path=attr, frame=frame)


def articulate(rig):
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    segments = {}
    for side in (".L", ".R"):
        for digit in DIGITS:
            name = digit + side
            first = bones[name]
            root = first.head.copy()
            vector = first.tail - root
            nodes = [first, bones.new(name + ".mid"), bones.new(name + ".tip")]
            for i, bone in enumerate(nodes):
                bone.head = root + i * vector / 3
                bone.tail = root + (i + 1) * vector / 3
                if i:
                    bone.parent = nodes[i - 1]
                    bone.use_connect = True
            segments[name] = (root, vector)
        upper = bones["upper" + side]
        collar = bones.new("clavicle" + side)
        collar.head = bones["spine"].tail
        collar.tail = upper.head
        collar.parent = bones["spine"]
        upper.parent = collar
        upper.use_connect = True
        fore = bones["forearm" + side]
        twist = bones.new("twist" + side)
        twist.head = fore.head
        twist.tail = fore.tail
        twist.parent = fore
    bpy.ops.object.mode_set(mode="OBJECT")
    for name, (root, direction) in segments.items():
        obj = bpy.data.objects[name]
        groups = [obj.vertex_groups[name]] + [
            obj.vertex_groups.new(name=name + suffix) for suffix in [".mid", ".tip"]
        ]
        for v in obj.data.vertices:
            u = (v.co - root).dot(direction) / direction.length_squared
            for j, group in enumerate(groups):
                w = max(0, 1 - abs(np.clip(u * 3 - 0.5, 0, 2) - j))
                group.add([v.index], float(w), "REPLACE")
    for side in (".L", ".R"):
        obj = bpy.data.objects["arm" + side]
        twist = obj.vertex_groups.new(name="twist" + side)
        fore = obj.vertex_groups["forearm" + side]
        bone = rig.data.bones["forearm" + side]
        for v in obj.data.vertices:
            for g in v.groups:
                if g.group == fore.index:
                    u = np.clip((v.co - bone.head_local).dot(bone.vector) / bone.length**2, 0, 1)
                    weight = g.weight
                    fore.add([v.index], float(weight * (1 - u)), "REPLACE")
                    twist.add([v.index], float(weight * u), "REPLACE")
                    break


def skin_material():
    # Portable two-tone skin for surfaces without reliable projected pigment.
    mat = bpy.data.materials.new("Inferred skin")
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    add = tree.nodes.new
    link = tree.links.new
    geometry = add("ShaderNodeNewGeometry")
    dot = add("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = (0.32, -0.47, 0.82)
    link(geometry.outputs["Normal"], dot.inputs[0])
    ramp = add("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    for i, (pos, rgb) in enumerate(
        [(0.0, (0.71, 0.31, 0.19)), (0.13, (0.96, 0.58, 0.38)), (0.84, (1.0, 0.78, 0.56))]
    ):
        elem = ramp.color_ramp.elements[i] if i < 2 else ramp.color_ramp.elements.new(pos)
        elem.position = pos
        elem.color = (*rgb, 1.0)
    link(dot.outputs["Value"], ramp.inputs[0])
    emission = add("ShaderNodeEmission")
    link(ramp.outputs[0], emission.inputs[0])
    link(emission.outputs[0], add("ShaderNodeOutputMaterial").inputs[0])
    return mat


def fit_skin(objects):
    mat = skin_material()
    for name, obj in objects.items():
        stem = name.split(".")[0]
        if stem in [*DIGITS, "palm", "arm", "neck"]:
            obj.data.materials[0] = mat
        if stem == "torso" and "tail0" in objects:
            tree = obj.data.materials[0].node_tree
            emission = next(n for n in tree.nodes if n.type == "EMISSION")
            color = emission.inputs[0].links[0].from_socket
            rgb = tree.nodes.new("ShaderNodeSeparateColor")
            tree.links.new(color, rgb.inputs[0])
            skin = tree.nodes.new("ShaderNodeMath")
            skin.operation = "GREATER_THAN"
            tree.links.new(rgb.outputs[0], skin.inputs[0])
            skin.inputs[1].default_value = 0.57
            shade = tree.nodes.new("ShaderNodeMixRGB")
            tree.links.new(skin.outputs[0], shade.inputs[0])
            tree.links.new(color, shade.inputs[1])
            shade.inputs[2].default_value = (0.68, 0.34, 0.05, 1.0)
            tree.links.new(shade.outputs[0], emission.inputs[0])
        if stem in DIGITS:
            # Preserve the original Basis. Increase finger pad volume when flexed.
            def pads(p):
                center = p.mean(axis=0)
                return (p - center) * [0.28, 0.25, 0]

            shape(obj, "Finger pads", pads)
        if stem == "neck":

            def tuck(p):
                d = np.zeros_like(p)
                d[:, 0] = -0.18 * p[:, 0]
                d[:, 1] = 0.024 * np.clip((p[:, 2] - p[:, 2].min()) / 0.06, 0, 1)
                return d

            shape(obj, "Throat clearance", tuck).value = 1.0
        if stem == "head":

            def jaw(p):
                h = np.ptp(p[:, 2])
                weight = np.clip(1 - (p[:, 2] - p[:, 2].min()) / (0.23 * h), 0, 1)
                delta = np.zeros_like(p)
                delta[:, 2] = weight * (
                    -0.012 + 0.012 * ((p[:, 0] / 0.08) ** 2 + (p[:, 1] / 0.12) ** 2)
                )
                return delta

            shape(obj, "Chin plane", jaw).value = 1.0


def cloth_offsets(scene, objects, frames):
    """Post-skin contact projection on the two concentric sleeve shells."""
    counts = []
    for side in (".L", ".R"):
        sleeve = objects["sleeve" + side]
        arm = objects["arm" + side]
        # Endroll loft topology is paired in reverse order at the lining.
        n = len(sleeve.data.vertices) // 2
        if n % 20 or len(arm.data.vertices) % 20:
            raise ValueError("Unknown sleeve ring topology")
        offsets = []
        active = []
        for t in frames:
            scene.frame_set(t)
            deps = bpy.context.evaluated_depsgraph_get()

            def points(obj, deps=deps):
                mesh = obj.evaluated_get(deps).data
                p = np.empty(len(mesh.vertices) * 3, np.float32)
                mesh.vertices.foreach_get("co", p)
                return p.reshape(-1, 3)

            body = points(arm).reshape(-1, 20, 3)
            centers = body.mean(axis=1)
            radii = np.linalg.norm(body - centers[:, None], axis=2).mean(axis=1)
            band = points(sleeve)
            lining = band[n:].reshape(-1, 20, 3)[::-1].reshape(-1, 3)
            axis = np.diff(centers, axis=0)
            # A lining vertex can sit exactly on the capsule axis. Retain
            # its circumferential direction from the corresponding arm ring.
            phase = np.arange(n) % 20
            ring = np.minimum(np.arange(n) // 20, len(body) - 1)
            outward = body[ring, phase] - centers[ring]
            outward /= np.maximum(np.linalg.norm(outward, axis=1, keepdims=True), 1e-12)
            z = np.arange(n)

            def constraint(q, centers=centers, axis=axis, radii=radii, z=z):
                pos = q[:, None] - centers[None, :-1]
                u = np.clip(
                    (pos * axis).sum(axis=2) / np.maximum((axis**2).sum(axis=1), 1e-12), 0, 1
                )
                radial = pos - axis * u[:, :, None]
                length = np.linalg.norm(radial, axis=2)
                need = radii[None, :-1] + np.diff(radii)[None, :] * u + 0.001 - length
                idx = need.argmax(axis=1)
                d = length[z, idx]
                return radial[z, idx], d, np.maximum(need[z, idx], 0)

            q = lining.astype(float)
            for iteration in range(24):
                radial, d, gap = constraint(q)
                if iteration == 0:
                    penetration = gap.copy()
                if gap.max() < 1.0e-7:
                    break
                direction = radial / np.maximum(d[:, None], 1e-9)
                singular = (d < 1.0e-5) | (np.einsum("ij,ij->i", direction, outward) < -0.25)
                direction[singular] = outward[singular]
                q += direction * gap[:, None]
            move = q - lining
            remaining = constraint(q.astype(np.float32))[2]
            patched = band.copy()
            patched[:n] += move
            patched[n:] += move.reshape(-1, 20, 3)[::-1].reshape(-1, 3)
            offsets.append(patched)
            active.append(
                dict(
                    tick=t,
                    vertices=int((penetration > 0).sum()),
                    max_before_m=float(penetration.max()),
                    max_after_m=float(remaining.max()),
                )
            )
        # Absolute point cache is applied after the editable rig. Rebuild when reposing.
        import struct

        path = Path(bpy.data.filepath).parent / (sleeve.name + ".mdd")
        with path.open("xb") as stream:
            stream.write(struct.pack(">2i", len(frames), 2 * n))
            stream.write((np.arange(len(frames)) / 120).astype(">f4").tobytes())
            stream.write(np.asarray(offsets, dtype=">f4").tobytes())
        mod = sleeve.modifiers.new("Fitted sleeve contact", "MESH_CACHE")
        mod.cache_format = "MDD"
        mod.filepath = "//" + path.name
        mod.frame_start = frames[0]
        mod.forward_axis = "POS_Y"
        mod.up_axis = "POS_Z"
        scene.frame_set(frames[len(frames) // 2])
        actual = points(sleeve, bpy.context.evaluated_depsgraph_get())
        if not np.allclose(actual, offsets[len(frames) // 2], atol=1.0e-5):
            raise ValueError("Sleeve cache axes or timing mismatch")
        counts.append(active)
    return counts


def shape(obj, name, delta):
    base = np.array([v.co[:] for v in obj.data.vertices])
    key = obj.shape_key_add(name=name, from_mix=False)
    key.data.foreach_set("co", (base + delta(base)).astype(np.float32).ravel())
    return key


def correctives(objects):
    keys = {}
    for side, sign in [(".L", 1), (".R", -1)]:
        palm = objects["palm" + side]

        def cup(p):
            delta = np.zeros_like(p)
            span = np.ptp(p[:, 0])
            delta[:, 1] = -0.007 * (1 - ((p[:, 0] - p[:, 0].mean()) / span * 1.8) ** 2)
            return delta

        keys[palm.name] = shape(palm, "Cup", cup)
        for stem in ["sleeve", "arm"]:
            obj = objects[stem + side]

            def raise_cap(p, sign=sign):
                ratio = np.exp(-(((p[:, 2] - p[:, 2].max()) / 0.065) ** 2))
                return np.outer(ratio, [0.009 * sign, 0, 0.018])

            keys[obj.name] = shape(obj, "Shoulder lift", raise_cap)
    # Keep eyelid and lash corrections local to separate halves of the head.
    head = objects["head"]
    lid = head.data.shape_keys.key_blocks["lid"]
    delta = np.array([k.co[:] for k in lid.data]) - np.array([v.co[:] for v in head.data.vertices])
    for label, sign in [("L", 1), ("R", -1)]:
        for kind in ("lid", "lash"):

            def move(p, sign=sign, kind=kind):
                w = np.clip(0.5 + sign * p[:, 0] / 0.02, 0, 1)
                if kind == "lash":
                    return np.outer(w * abs(delta[:, 2]), [0, -0.32, 0.45])
                return w[:, None] * delta

            keys[kind + label] = shape(head, kind + "." + label, move)
    return keys


def track_rotation(bone, q, t):
    bone.rotation_mode = "QUATERNION"
    if bone.rotation_quaternion.dot(q) < 0:
        q.negate()
    bone.rotation_quaternion = q
    insert(bone, "rotation_quaternion", t)


def point_at(bone, direction, t):
    # Target axis in armature coordinates, preserving the parent's twist.
    parent = bone.parent
    base = parent.matrix @ parent.bone.matrix_local.inverted() @ bone.bone.matrix_local
    local = base.to_quaternion().inverted() @ direction.normalized()
    track_rotation(bone, V((0, 1, 0)).rotation_difference(local), t)
    bpy.context.view_layer.update()


def pose(scene, rig, objects, keys, cam, shot, t, first, frame):
    scene.frame_set(t)
    u = (t - FIRST.get(shot, 0)) / 60
    stress = shot == "orbit"
    phase = 2 * math.pi * u
    ease = math.sin(phase / 2) ** 2
    base = {"action": -45, "line": 45, "run": 90, "orbit": 0}[shot]

    def delta(j):
        return np.array(frame[j][:2]) - first[j][:2]

    if stress:
        yaw = math.radians(360 * u)
        tilt = 0.56 * math.sin(phase)
        nod = 0.23 * math.sin(2 * phase)
        sway = 0.8 * math.sin(phase)
        shift = np.zeros(2)
    else:
        face = "eye" if shot == "run" else "eye_l"
        shift = delta(face)
        yaw = math.radians(base)
        tilt = float((shift[0] - delta("chin")[0]) * 0.003)
        nod = float((shift[1] - delta("chin")[1]) * 0.004)
        sway = float((delta("tip_a")[0] - delta("crown")[0]) * 0.006)
    bones = rig.pose.bones
    track_rotation(bones["head"], Quaternion((1, 0, 0), nod) @ Quaternion((0, 1, 0), tilt), t)
    track_rotation(bones["hair.root"], Quaternion((0, 0, 1), sway), t)
    track_rotation(bones["hair.tip"], Quaternion((1, 0, 0), sway * 0.85), t)
    track_rotation(
        bones["spine"],
        Quaternion((0, 0, 1), 0.13 * math.sin(phase) if stress else 0.001 * float(shift[0])),
        t,
    )
    # Soft, periodic partition of unity. Split out head-local azimuth.
    for obj in objects.values():
        head = obj.name in ["head", "hair", "neck"] or obj.name.startswith("tail")
        angle = yaw + (tilt if head else 0)
        pos = (angle * 4 / math.pi) % 8
        j = int(pos)
        f = pos - j
        f = f * f * (3 - 2 * f)
        for k, name in enumerate(VIEWS):
            key = obj.data.shape_keys.key_blocks[name]
            key.value = 1 - f if k == j else f if k == (j + 1) % 8 else 0.0
            insert(key, "value", t)
    for side, sign in [(".R", 1), (".L", -1)]:
        bend = ease if stress else (1 if shot == "run" else 0.08)
        lift = 0.95 * ease if stress else 0.26 if shot == "run" else 0
        track_rotation(bones["clavicle" + side], Quaternion((1, 0, 0), lift * 0.16), t)
        track_rotation(
            bones["twist" + side],
            Quaternion((0, 1, 0), sign * (1.2 if stress else 0.15) * math.sin(phase)),
            t,
        )
        if stress:
            for stem, axis, value in [
                ("thigh", (1, 0, 0), -1),
                ("shin", (1, 0, 0), 2.15),
                ("upper", (1, 0, 0), -1.22),
                ("forearm", (1, 0, 0), -2.13),
                ("palm", (0, 1, 0), sign * 1.32),
            ]:
                track_rotation(bones[stem + side], Quaternion(axis, value * ease), t)
        elif shot == "run":
            bpy.context.view_layer.update()
            names = ["shoulder", "elbow", "wrist", "fist"]
            for n, stem in enumerate(["upper", "forearm", "palm"]):
                a, b = [np.array(frame[j][:2]) for j in names[n : n + 2]]
                dx, dy = b - a
                direction = V(
                    (-0.16 * sign * float(np.linalg.norm(b - a)), float(-dx * sign), float(-dy))
                )
                point_at(bones[stem + side], direction, t)
        for digit in DIGITS:
            pad = objects[digit + side].data.shape_keys.key_blocks["Finger pads"]
            pad.value = bend
            insert(pad, "value", t)
            for j, suffix in enumerate(["", ".mid", ".tip"]):
                amount = (0.69 if digit == "thumb" else 1.0) * [0.8, 1.12, 0.68][j]
                track_rotation(
                    bones[digit + side + suffix], Quaternion((1, 0, 0), amount * bend), t
                )
        for stem, value in [("palm", bend), ("arm", lift), ("sleeve", lift)]:
            key = keys[stem + side]
            key.value = value
            insert(key, "value", t)
        for kind, value in [("lid", 0.82), ("lash", 0.42)]:
            key = keys[kind + side[-1]]
            key.value = value * (ease if stress else 0.3 * (1 + math.sin(phase + sign * 0.1)))
            insert(key, "value", t)
    jaw = objects["head"].data.shape_keys.key_blocks["jaw"]
    jaw.value = ease if stress else float(np.clip(0.2 + np.linalg.norm(shift) / 72, 0, 1))
    insert(jaw, "value", t)
    axis = V((-math.sin(yaw), -math.cos(yaw), 0))
    right = V((math.cos(yaw), -math.sin(yaw), 0))
    width = {"action": 0.44, "line": 0.416, "run": 0.74, "orbit": 1.98}[shot]
    center = {"action": (455, 298), "line": (470, 322), "run": (518, 251), "orbit": (416, 416)}[
        shot
    ]
    focus = V((0, 0, 0.825 if stress else 1.492 if shot == "run" else 1.514))
    focus -= right * ((center[0] + shift[0] - 416) * width / 832)
    focus.z += (center[1] + shift[1] - 416) * width / 832
    cam.location = focus + axis * 4
    cam.rotation_mode = "QUATERNION"
    q = (-axis).to_track_quat("-Z", "Y")
    if q.dot(cam.rotation_quaternion) < 0:
        q.negate()
    cam.rotation_quaternion = q
    cam.data.ortho_scale = width
    insert(cam, "location", t)
    insert(cam, "rotation_quaternion", t)
    if stress:
        scene.view_settings.exposure = 1.8 * math.sin(phase)
        insert(scene.view_settings, "exposure", t)


def bake(scene, objects, folder, frames, render):
    topology = None
    times = dict(evaluation_s=0.0, cycles_s=0.0, serialization_s=0.0)
    for idx, t in enumerate(frames):
        start = time.perf_counter()
        scene.frame_set(t)
        deps = bpy.context.evaluated_depsgraph_get()
        verts = []
        triangles = []
        owners = []
        offset = 0
        for i, obj in enumerate(objects.values(), 1):
            evaluated = obj.evaluated_get(deps)
            mesh = evaluated.data
            p = np.empty(len(mesh.vertices) * 3, np.float32)
            mesh.vertices.foreach_get("co", p)
            matrix = np.array(evaluated.matrix_world)
            verts.append(p.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3])
            if idx == 0:
                tri = np.empty(len(mesh.loop_triangles) * 3, np.int32)
                mesh.loop_triangles.foreach_get("vertices", tri)
                triangles.append(tri.reshape(-1, 3) + offset)
                owners.extend([i] * (len(tri) // 3))
            offset += len(mesh.vertices)
        if idx == 0:
            topology = np.vstack(triangles)
            np.savez(folder / "topology.npz", faces=topology, owner=np.array(owners, np.int32))
            stream = np.lib.format.open_memmap(
                folder / "poses.npy", mode="w+", dtype=np.float32, shape=(len(frames), offset, 3)
            )
        cam = scene.camera
        view = np.array(cam.matrix_world.inverted())
        xyz = np.vstack(verts) @ view[:3, :3].T + view[:3, 3]
        xyz *= np.array([832 / cam.data.ortho_scale, -832 / cam.data.ortho_scale, -1])
        xyz[:, :2] += 416
        times["evaluation_s"] += time.perf_counter() - start
        begin = time.perf_counter()
        stream[idx] = xyz
        times["serialization_s"] += time.perf_counter() - begin
        if render:
            begin = time.perf_counter()
            scene.render.filepath = str(folder / "direct" / f"{t:06}.png")
            bpy.ops.render.render(write_still=True)
            times["cycles_s"] += time.perf_counter() - begin
    stream.flush()
    return times


def main(root, world, actor, shot, out):
    folder = out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    src = root / "models" / (actor + ".blend")
    pin = digest(src)
    if pin != json.loads(src.with_suffix(".json").read_text())["sha256"]:
        raise ValueError("Changed Blender master")
    bpy.ops.wm.open_mainfile(filepath=str(src.resolve()), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    scene.timeline_markers.clear()
    scene.render.fps = 120
    scene.render.resolution_x = scene.render.resolution_y = 832
    scene.render.resolution_percentage = 100
    scene.cycles.samples = 3
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    rig = bpy.data.objects[actor + ".skeleton"]
    objects = {
        o.name: o for o in sorted(scene.objects, key=lambda obj: obj.name) if o.type == "MESH"
    }
    for obj in objects.values():
        obj.data.shape_keys.animation_data_clear()
    articulate(rig)
    fit_skin(objects)
    keys = correctives(objects)
    cam = scene.camera
    cam.animation_data_clear()
    if shot == "orbit":
        rows = {t: {} for t in range(61)}
        world_pin = None
    else:
        path = world / "report.json"
        world_pin = digest(path)
        master = json.loads((root / "rigs" / (shot + ".json")).read_text())
        report = json.loads(path.read_text())
        if world_pin != master["world_sha256"] or master["character"] != actor:
            raise ValueError("World mismatch")
        for kind in ["state", "screen"]:
            if (
                digest(world / f"{actor}-{kind}.npy")
                != report["characters"][actor]["surface"][kind + "_sha256"]
            ):
                raise ValueError("World state changed")
        rows = {f["tick_120"]: f["characters"][actor]["joints"] for f in report["frames"]}
    scene.frame_start = min(rows)
    scene.frame_end = max(rows)
    for t, row in rows.items():
        pose(scene, rig, objects, keys, cam, shot, t, rows[min(rows)], row)
    scene.frame_set(FIRST.get(shot, 0))
    filepath = folder / "animation.blend"
    scene.render.use_persistent_data = True
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "editable.blend"))
    contacts = cloth_offsets(scene, objects, list(rows))
    (folder / "contacts.json").write_text(json.dumps(contacts))
    scene.frame_set(FIRST.get(shot, 0))
    bpy.ops.wm.save_as_mainfile(filepath=str(filepath))
    bpy.ops.wm.open_mainfile(filepath=str(filepath), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    rig = bpy.data.objects[actor + ".skeleton"]
    objects = {name: bpy.data.objects[name] for name in objects}
    (folder / "direct").mkdir()
    timings = bake(scene, objects, folder, list(rows), True)
    if digest(src) != pin:
        raise ValueError("Source changed")
    meta = dict(
        character=actor,
        shot=shot,
        start=min(rows),
        stop=max(rows) + 1,
        world_sha256=world_pin,
        model_sha256=pin,
        parts=list(objects),
        bones=len(rig.data.bones),
        pixels_per_metre=832 / scene.camera.data.ortho_scale,
        timings=timings,
        hashes={
            p: digest(folder / p)
            for p in [
                "animation.blend",
                "poses.npy",
                "topology.npz",
                "sleeve.L.mdd",
                "sleeve.R.mdd",
                "contacts.json",
                "editable.blend",
            ]
        },
        review="pending",
    )
    (folder / "geometry.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main(
        *[
            Path(x) if i in (0, 1, 4) else x
            for i, x in enumerate(sys.argv[sys.argv.index("--") + 1 :])
        ]
    )
