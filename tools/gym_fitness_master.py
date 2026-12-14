"""Build the Gym Fitness Ladies master from the local Blender Studio CC0 mesh bundle.

Run inside Blender with --factory-startup --disable-autoexec -P THIS_FILE -- SOURCE DEST.
The shipped .blend is self-contained. Rebuilds need their own revision and file hash.
"""

import hashlib
import math
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/astrally/scripts"))
from cycles_device import configure, script_args  # noqa: E402

SOURCE = "3c121505651140ceb4d69fd1d8923f7788ffadd81672f5be14845a5f2c75c137"


def smooth(a, b, x):
    t = max(0, min(1, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def load_meshes(path, scene):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCE:
        raise ValueError("Expected the pinned Human Base Meshes bundle")
    with bpy.data.libraries.load(str(path), link=False) as (_, data):
        data.collections = ["Body Female - Realistic"]
    collection = data.collections[0]
    if collection.asset_data.license != "CC0" or collection.asset_data.author != "Dan Ulrich":
        raise ValueError("Unexpected asset metadata")
    scene.collection.children.link(collection)
    bpy.context.view_layer.update()
    root = collection.objects["GEO-body_female_realistic"]
    meshes = []
    for obj in collection.objects:
        # Copy just the cage and UVs. Omit the scan's high-resolution displacement grids.
        src = obj.data
        mesh = bpy.data.meshes.new(obj.name)
        mesh.from_pydata([v.co[:] for v in src.vertices], [], [f.vertices[:] for f in src.polygons])
        for layer in src.uv_layers:
            uv = mesh.uv_layers.new(name=layer.name)
            for a, b in zip(uv.data, layer.data, strict=True):
                a.uv = b.uv
        mesh.transform(root.matrix_world.inverted() @ obj.matrix_world)
        part = bpy.data.objects.new("Anatomy" + obj.name.removeprefix(root.name), mesh)
        scene.collection.objects.link(part)
        meshes.append(part)
        for face in mesh.polygons:
            face.material_index = 0
            face.use_smooth = True
    bpy.data.collections.remove(collection)
    bpy.ops.outliner.orphans_purge(do_recursive=True)
    return meshes


def suit_surface(mesh):
    # Bridge small relief under the opaque compression garment on the low-res cage.
    links = [[] for v in mesh.vertices]
    for edge in mesh.edges:
        a, b = edge.vertices
        links[a].append(b)
        links[b].append(a)
    # Relax folded faces deep inside the two eye sockets, behind the separate eyes.
    socket = [
        v
        for v in mesh.vertices
        if abs(abs(v.co.x) - 0.031) < 0.010
        and abs(v.co.z - 1.535) < 0.011
        and v.co.y > -0.115
        and v.co.y < -0.098
    ]
    for _ in range(8):
        relaxed = [
            sum((mesh.vertices[i].co for i in links[v.index]), Vector()) / len(links[v.index])
            for v in socket
        ]
        for v, point in zip(socket, relaxed, strict=True):
            v.co = v.co.lerp(point, 0.55)
    for _ in range(8):
        coords = [v.co.copy() for v in mesh.vertices]
        for v in mesh.vertices:
            x, y, z = coords[v.index]
            # Ease the transition between sleeve and side panel around the axilla.
            seam = smooth(0.06, 0.012, abs(abs(x) - 0.148)) * smooth(0.07, 0.015, abs(z - 1.20))
            if seam:
                ring = links[v.index]
                center_point = sum((coords[i] for i in ring), Vector()) / len(ring)
                v.co = coords[v.index].lerp(center_point, 0.42 * seam)
            if abs(x) > 0.139:
                continue
            front = smooth(-0.06, -0.12, y) * smooth(1.05, 1.15, z) * smooth(1.30, 1.21, z)
            center = smooth(0.067, 0.014, abs(x)) * smooth(0.68, 0.77, z) * smooth(0.97, 0.86, z)
            weight = max(front, center) * smooth(0.139, 0.099, abs(x))
            if weight:
                neighbors = links[v.index]
                v.co.y += weight * (sum(coords[i].y for i in neighbors) / len(neighbors) - y) * 0.55
    mesh.update()


def muscle_offsets(co):
    """Bilateral, overlapping volume fields in metres in the neutral stance."""
    x, y, z = co
    x = abs(x)
    arm = smooth(0.15, 0.187, x)
    trunk = 1 - smooth(0.094, 0.177, x)
    leg = 1 - smooth(0.185, 0.23, x)

    def cap(h, width):
        return max(0, 1 - ((z - h) / width) ** 2) ** 2

    # Follow the oblique axis of the upper arm. Keep the inner armpit open.
    shoulder = smooth(0.055, 0.162, x) * cap(1.271, 0.101)
    lateral = x - (0.170 + 0.345 * (1.27 - z))
    biceps = arm * cap(1.143, 0.125)
    forearm = smooth(0.185, 0.217, x) * cap(0.973, 0.122)
    fore_y = y - (0.024 + 0.44 * (z - 1.01))
    yield (
        "Deltoids",
        (
            shoulder * (0.022 + 0.20 * (x - 0.17)),
            shoulder * 0.41 * (y - 0.014),
            shoulder * 0.013 * smooth(1.23, 1.33, z),
        ),
    )
    yield "Upper arms", (biceps * (0.010 + 0.33 * lateral), biceps * 0.53 * (y - 0.025), 0)
    yield (
        "Forearms",
        (forearm * 0.133 * (x - (0.261 + 0.53 * (1.01 - z))), forearm * 0.16 * fore_y, 0),
    )

    back = smooth(-0.05, 0.035, y)
    yield (
        "Upper back",
        (
            trunk * x * 0.128 * cap(1.19, 0.17),
            trunk * back * (0.017 * cap(1.235, 0.16) + 0.008 * cap(1.32, 0.082)),
            0,
        ),
    )
    yield (
        "Core",
        (
            trunk * x * 0.068 * cap(1.045, 0.162),
            trunk * cap(1.039, 0.15) * (0.011 * back - 0.004 * (1 - back)),
            0,
        ),
    )

    side = smooth(0.05, 0.155, x)
    yield (
        "Gluteals",
        (
            leg * side * 0.012 * cap(0.805, 0.15),
            leg * smooth(-0.02, 0.07, y) * 0.027 * cap(0.823, 0.128) * smooth(0.0, 0.058, x),
            0,
        ),
    )
    quad = leg * cap(0.662, 0.206)
    yield (
        "Quadriceps",
        (
            quad * (0.020 * side - 0.006 * (1 - side) * smooth(0.0, 0.04, x)),
            -quad * 0.026 * smooth(0.012, -0.076, y)
            - leg * 0.008 * cap(0.543, 0.081) * smooth(-0.01, -0.05, y),
            0,
        ),
    )
    yield "Hamstrings", (0, leg * 0.021 * cap(0.654, 0.19) * smooth(-0.002, 0.055, y), 0)
    calf = leg * cap(0.32, 0.174)
    yield (
        "Calves",
        (
            calf * 0.225 * (x - 0.121),
            calf * (0.016 * smooth(0.02, 0.08, y) - 0.003 * smooth(0.02, -0.01, y)),
            0,
        ),
    )


def sculpt(body):
    suit_surface(body.data)
    body.shape_key_add(name="Basis")
    keys = {}
    for name, _ in muscle_offsets((0, 0, 0)):
        key = body.shape_key_add(name=name, from_mix=False)
        key.value = 1.0
        key.slider_max = 1.3
        keys[name] = key
    for v in body.data.vertices:
        for name, (dx, dy, dz) in muscle_offsets(v.co):
            keys[name].data[v.index].co += Vector((dx if v.co.x >= 0 else -dx, dy, dz))


def weights(co):
    x, _, z = co
    side = ".L" if x > 0 else ".R"
    x = abs(x)
    arm = (
        smooth(0.125 + 0.18 * max(0, 1.2 - z), 0.18 + 0.18 * max(0, 1.2 - z), x)
        * smooth(0.61, 0.68, z)
        * smooth(1.38, 1.29, z)
    )
    leg = (1 - arm) * smooth(0.885, 0.743, z)
    torso = 1 - arm - leg
    head = smooth(1.362, 1.411, z)
    neck = smooth(1.294, 1.37, z) * smooth(0.121, 0.055, x)
    pelvic = smooth(1.02, 0.89, z)
    elbow = smooth(0.974, 1.09, z)
    wrist = smooth(0.806, 0.87, z)
    knee = smooth(0.408, 0.512, z)
    ankle = smooth(0.066, 0.14, z)
    return {
        "Head": torso * head,
        "Neck": torso * (1 - head) * neck,
        "Spine": torso * (1 - head) * (1 - neck) * (1 - pelvic),
        "Pelvis": torso * pelvic,
        "Arm" + side: arm * elbow,
        "Forearm" + side: arm * (1 - elbow) * wrist,
        "Hand" + side: arm * (1 - wrist),
        "Thigh" + side: leg * knee,
        "Calf" + side: leg * (1 - knee) * ankle,
        "Foot" + side: leg * (1 - knee) * (1 - ankle),
    }


def bind(scene, meshes):
    rig = bpy.data.objects.new("FitnessRig", bpy.data.armatures.new("FitnessRig"))
    scene.collection.objects.link(rig)
    rig["credit"] = "Body Female - Realistic by Dan Ulrich, Blender Studio Human Base Meshes, CC0"
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")

    def bone(name, start, end, parent=None):
        b = rig.data.edit_bones.new(name)
        b.head = start
        b.tail = end
        if parent:
            b.parent = rig.data.edit_bones[parent]

    bone("Pelvis", (0, 0, 0.8), (0, 0, 0.955))
    bone("Spine", (0, 0, 0.955), (0, 0, 1.321), "Pelvis")
    bone("Neck", (0, 0, 1.321), (0, -0.04, 1.413), "Spine")
    bone("Head", (0, -0.04, 1.413), (0, -0.04, 1.615), "Neck")
    for i, s in [(-1, ".R"), (1, ".L")]:
        bone("Arm" + s, (i * 0.164, 0.018, 1.289), (i * 0.252, 0.031, 1.033), "Spine")
        bone("Forearm" + s, (i * 0.252, 0.031, 1.033), (i * 0.354, -0.042, 0.837), "Arm" + s)
        bone("Hand" + s, (i * 0.354, -0.042, 0.837), (i * 0.406, -0.063, 0.701), "Forearm" + s)
        bone("Thigh" + s, (i * 0.09, 0, 0.815), (i * 0.108, 0.006, 0.462), "Pelvis")
        bone("Calf" + s, (i * 0.108, 0.006, 0.462), (i * 0.125, 0.036, 0.088), "Thigh" + s)
        bone("Foot" + s, (i * 0.125, 0.036, 0.088), (i * 0.151, -0.112, 0.033), "Calf" + s)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.data.display_type = "STICK"
    for ob in meshes:
        groups = {b.name: ob.vertex_groups.new(name=b.name) for b in rig.data.bones}
        for v in ob.data.vertices:
            influence = weights(v.co) if ob.name == "Anatomy" else {"Head": 1}
            if abs(sum(influence.values()) - 1) > 1e-6:
                raise ValueError("Unnormalized weights")
            for k, w in influence.items():
                if w > 0:
                    groups[k].add([v.index], w, "REPLACE")
        ob.parent = rig
        mod = ob.modifiers.new("Articulation", "ARMATURE")
        mod.object = rig
        mod.use_deform_preserve_volume = True
        sub = ob.modifiers.new("Finish", "SUBSURF")
        sub.levels = 1
        sub.render_levels = 2
    for frame, angle in [(1, 0), (13, 16), (25, 0)]:
        for i, s in [(-1, ".R"), (1, ".L")]:
            p = rig.pose.bones["Arm" + s]
            q = p.bone.matrix_local.to_quaternion()
            p.rotation_quaternion = (
                q.inverted() @ Quaternion((0, 1, 0), math.radians(-i * angle)) @ q
            )
            p.keyframe_insert("rotation_quaternion", frame=frame)
    scene.frame_end = 25
    scene.frame_set(1)
    rig.select_set(False)


def finish(obj):
    mat = bpy.data.materials.new("Training suit" if obj.name == "Anatomy" else "Eyes")
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    obj.data.materials.append(mat)
    tree = mat.node_tree
    shader = tree.nodes.get("Principled BSDF")
    navy = (0.027, 0.055, 0.115, 1)
    teal = (0.028, 0.29, 0.318, 1)
    gold = (0.98, 0.53, 0.18, 1)
    skin = (0.56, 0.315, 0.204, 1)
    mat.diffuse_color = navy
    if obj.name != "Anatomy":
        shader.inputs["Base Color"].default_value = (0.028, 0.06, 0.067, 1)
        return
    # Use rest-space attributes so panel lines stay on the same vertices during edits.
    mesh = obj.data
    pattern = mesh.attributes.new("Tailoring", "FLOAT_VECTOR", "POINT")
    for v in mesh.vertices:
        x, y, z = v.co
        x = abs(x)
        stripe = x - (
            0.088
            + 0.055 * smooth(1.02, 0.815, z)
            + 0.085 * smooth(0.84, 0.685, z)
            + 0.033 * smooth(1.04, 1.23, z)
        )
        sleeve = x - (0.105 * smooth(1.06, 0.845, z) + 0.148 - 0.104 * smooth(1.215, 1.373, z))
        cuff = z + 0.36 * (x - 0.353)
        hand = cuff if x > 0.255 else 1.0
        pattern.data[v.index].vector = (max(stripe, sleeve), z, hand)
    attr = tree.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = pattern.name
    sep = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(attr.outputs["Vector"], sep.inputs[0])
    stripe, z, hand = sep.outputs

    def paint(color, axis, threshold, fabric, operation="GREATER_THAN"):
        test = tree.nodes.new("ShaderNodeMath")
        test.operation = operation
        tree.links.new(axis, test.inputs[0])
        test.inputs[1].default_value = threshold
        mix = tree.nodes.new("ShaderNodeMixRGB")
        tree.links.new(test.outputs[0], mix.inputs[0])
        if isinstance(color, tuple):
            mix.inputs[1].default_value = color
        else:
            tree.links.new(color, mix.inputs[1])
        mix.inputs[2].default_value = fabric
        return mix.outputs[0]

    color = paint(navy, stripe, 0, teal)
    color = paint(color, stripe, 0.004, navy)
    color = paint(color, stripe, 0.012, teal)
    color = paint(color, z, 0.69, navy, "LESS_THAN")
    color = paint(color, z, 0.133, teal, "LESS_THAN")
    color = paint(color, z, 0.124, navy, "LESS_THAN")
    color = paint(color, z, 1.361, navy)
    color = paint(color, z, 1.373, gold)
    color = paint(color, z, 1.377, skin)
    color = paint(color, hand, 0.858, navy, "LESS_THAN")
    color = paint(color, hand, 0.844, gold, "LESS_THAN")
    color = paint(color, hand, 0.84, skin, "LESS_THAN")
    tree.links.new(color, shader.inputs["Base Color"])
    shader.inputs["Roughness"].default_value = 0.62
    attr.location = (-4900, 650)
    sep.location = (-4650, 650)
    for i, n in enumerate(n for n in tree.nodes if n.type == "MIX_RGB"):
        n.location = (-4000 + i * 300, 0)
        n.inputs[0].links[0].from_node.location = (-4210 + i * 300, 460)


def studio(scene):
    scene.world = bpy.data.worlds.new("Slate")
    scene.world.color = (0.095, 0.124, 0.155)
    configure(scene)
    scene.cycles.samples = 32
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1120
    scene.render.resolution_percentage = 100
    for i, (loc, power) in enumerate(
        [((-2, -3, 3.5), 320), ((2, -1, 2), 110), ((1, 2, 3), 260), ((-2, 2, 1.8), 135)]
    ):
        light = bpy.data.objects.new(f"Softbox {i}", bpy.data.lights.new("Softbox", "AREA"))
        scene.collection.objects.link(light)
        light.location = loc
        light.data.energy = power
        light.data.shape = "DISK"
        light.data.size = 2.15
        light.rotation_euler = (
            (Vector((0, 0, 1)) - light.location).to_track_quat("-Z", "Y").to_euler()
        )
    for i in range(8):
        name = f"Ortho {45 * i:03d}"
        cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        scene.collection.objects.link(cam)
        angle = i * math.pi / 4
        offset = Vector((4 * math.sin(angle), -4 * math.cos(angle), 0))
        cam.location = offset + Vector((0, 0, 0.82))
        cam.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()
        cam.data.type = "ORTHO"
        cam.data.sensor_fit = "VERTICAL"
        cam.data.ortho_scale = 1.8
        if i == 0:
            scene.camera = cam


def build(src, dest):
    if dest.exists() or dest.suffix != ".blend":
        raise ValueError("Choose a fresh .blend path")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    meshes = load_meshes(src, scene)
    body = scene.objects["Anatomy"]
    sculpt(body)
    bind(scene, meshes)
    for ob in meshes:
        finish(ob)
    studio(scene)
    bpy.context.view_layer.objects.active = body
    body.select_set(True)
    body.active_shape_key_index = 1
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            space = area.spaces.active
            space.overlay.show_overlays = False
            space.region_3d.view_perspective = "CAMERA"
            space.shading.type = "MATERIAL"
        if area.type == "PROPERTIES":
            area.spaces.active.context = "DATA"
    for library in list(bpy.data.libraries):
        if not library.users_id:
            bpy.data.libraries.remove(library)
    if bpy.data.libraries or bpy.data.texts:
        raise ValueError("Unexpected external library or script")
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True)


if __name__ == "__main__":
    build(*[Path(v).resolve() for v in script_args()])
