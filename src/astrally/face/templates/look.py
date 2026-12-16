"""Editable Cycles normal ramp and head-space iris for the Studio reliefs."""

import bpy
import numpy as np
from mathutils import Vector


def rgb(hexcode):
    return (np.array(list(bytes.fromhex(hexcode))) / 255) ** 2.2


def link(tree, kind, x, y, *args):
    node = tree.nodes.new("ShaderNode" + kind)
    node.location = (x, y)
    for i, v in enumerate(args):
        if isinstance(v, bpy.types.NodeSocket):
            tree.links.new(v, node.inputs[i])
        elif v is not None:
            node.inputs[i].default_value = v
    return node


def surface(mat, base, shade=True, attribute=None):
    mat.use_nodes = True
    mat.diffuse_color = (*base, 1)
    tree = mat.node_tree
    tree.nodes.clear()
    col = (*base, 1)
    if attribute:
        att = link(tree, "VertexColor", -580, 240)
        att.layer_name = attribute
        col = att.outputs[0]
    if shade:
        normal = link(tree, "NewGeometry", -1080, 0).outputs["Normal"]
        dot = link(tree, "VectorMath", -870, 0, normal, (-0.37, -0.72, 0.56))
        dot.operation = "DOT_PRODUCT"
        dot.label = "Key direction"
        ramp = link(tree, "ValToRGB", -600, 0, dot.outputs["Value"])
        ramp.label = "Shadow edge"
        e = ramp.color_ramp.elements
        e[0].position = 0.00
        e[0].color = (0.91, 0.72, 0.71, 1)
        e[1].position = 0.086
        e[1].color = (1, 1, 1, 1)
        mix = link(tree, "MixRGB", -245, 250, 1, col, ramp.outputs[0])
        mix.blend_type = "MULTIPLY"
        col = mix.outputs[0]
    emit = link(tree, "Emission", 0, 200, col)
    link(tree, "OutputMaterial", 220, 200, emit.outputs[0])
    return emit


def drive(socket, root, ids, expr, index=None):
    f = (
        socket.driver_add("default_value", index)
        if index is not None
        else socket.driver_add("default_value")
    )
    controls(f.driver, root, ids, expr)


def controls(driver, root, ids, expr):
    for var, key in ids.items():
        v = driver.variables.new()
        v.name = var
        v.type = "SINGLE_PROP"
        v.targets[0].id = root
        v.targets[0].data_path = f'["{key}"]'
    driver.expression = expr


def pigment(tone):
    # A single packed material swatch, sampled in stable local space through the eyelid.
    n = 512
    y, x = np.mgrid[-2 : 2 : complex(n), -2 : 2 : complex(n)]
    r = np.hypot(x, y)
    theta = np.arctan2(y, x)

    def smooth(t):
        return np.clip(t, 0, 1)[..., None]

    def mix(c, b, t):
        return c + (b - c) * smooth(t)

    base = rgb(tone)
    c = mix(base * 0.14, base, 0.57 - 0.85 * y + 0.06 * np.cos(34 * theta + np.sin(8 * theta) * 4))
    c = mix(c, np.sqrt(base) * 1.27, np.exp(-(((r - 0.73) / 0.14) ** 2)) * (-y * 1.25 + 0.08))
    c = mix(c, rgb("21162b"), (y - 0.08) * 1.32)
    c = mix(c, rgb("231729"), (0.485 - r) * 24)
    c = mix(c, base * 0.55, np.exp(-(((y + 0.26) / 0.14) ** 2) - (x / 0.28) ** 2) * 0.83)
    c = mix(c, rgb("271a2a"), (r - 0.82) * 8)
    c = mix(c, mix(rgb("fffaf5"), rgb("c3bbce"), (y - 0.35) * 1.6), (r - 0.975) * 42)
    for cx, cy, rx, ry in [
        (-0.44, 0.41, 0.2, 0.165),
        (0.45, -0.27, 0.073, 0.09),
        (-0.66, 0.09, 0.05, 0.05),
    ]:
        c = mix(c, np.ones(3), (1 - np.hypot((x - cx) / rx, (y - cy) / ry)) * 16)
    im = bpy.data.images.new("Iris • " + tone, n, n, alpha=True)
    im.colorspace_settings.name = "sRGB"
    im.pixels.foreach_set(
        np.dstack([np.clip(c, 0, 1) ** (1 / 2.2), np.ones_like(x)]).astype("f").ravel()
    )
    im.pack()
    return im


def iris(mat, root, side, centre, height, rx, ry, im):
    emit = surface(mat, rgb("ffffff"), False)
    tree = mat.node_tree
    coords = link(tree, "TexCoord", -1290, 200)
    coords.object = root
    xyz = link(tree, "SeparateXYZ", -1060, 200, coords.outputs["Object"])
    pair = link(tree, "CombineXYZ", -860, 200, xyz.outputs[0], xyz.outputs[2])
    offset = link(tree, "VectorMath", -660, 200, pair.outputs[0])
    offset.operation = "SUBTRACT"
    drive(
        offset.inputs[1],
        root,
        dict(g="GazeX", d="ID.Spacing"),
        f"{side * centre}+g*.076+d*{side * 0.022}",
        0,
    )
    drive(offset.inputs[1], root, dict(g="GazeY"), f"{height}+g*.054", 1)
    scale = link(tree, "VectorMath", -450, 200, offset.outputs[0])
    scale.operation = "DIVIDE"
    scale.inputs[1].default_value = (4 * rx, 4 * ry, 1)
    for i, v in enumerate((rx, ry)):
        drive(scale.inputs[1], root, dict(d="ID.Iris"), f"{4 * v}*(1+.09*d)", i)
    uv = link(tree, "VectorMath", -230, 200, scale.outputs[0], (0.5, 0.5, 0))
    tex = link(tree, "TexImage", 0, 240, uv.outputs[0])
    tex.image = im
    tex.extension = "EXTEND"
    emit.location = (320, 200)
    tree.nodes.get("Material Output").location = (530, 200)
    tree.links.new(tex.outputs[0], emit.inputs[0])


def camera(scene, yaw=0, pitch=0, lens=85, width=3.14, z=0.018):
    a, b = np.radians([yaw, pitch])
    aim = Vector((0, 0, z))
    ob = scene.camera
    ob.data.lens = lens
    d = width * lens / 36 + 0.48
    ob.location = aim + Vector((np.sin(a) * np.cos(b), -np.cos(a) * np.cos(b), np.sin(b))) * d
    ob.rotation_euler = (aim - ob.location).to_track_quat("-Z", "Y").to_euler()


def studio(scene):
    scene.render.engine = "CYCLES"
    scene.render.fps = 120
    scene.frame_start, scene.frame_end = 1, 240
    scene.render.image_settings.file_format = "PNG"
    scene.render.resolution_x = scene.render.resolution_y = 960
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.use_persistent_data = True
    scene.cycles.samples = 6
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 1
    scene.view_settings.look = "None"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.exposure = 0
    scene.world = bpy.data.worlds.new("Paper")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes.get("Background").inputs[0].default_value = (*rgb("e8eff4"), 1)
    cam = bpy.data.cameras.new("85 mm")
    scene.camera = bpy.data.objects.new("Portrait • evaluation", cam)
    scene.collection.objects.link(scene.camera)
    camera(scene)


def contour(ob, width):
    """Inverted hull, back faces only. Remains editable after the cage and its keys."""
    ink = bpy.data.materials.get("Contour")
    if not ink:
        ink = bpy.data.materials.new("Contour")
        emit = surface(ink, rgb("6a393f"), False)
        tree = ink.node_tree
        geo = link(tree, "NewGeometry", -240, -50)
        clear = link(tree, "BsdfTransparent", 0, -100)
        mask = link(
            tree, "MixShader", 260, 0, geo.outputs["Backfacing"], emit.outputs[0], clear.outputs[0]
        )
        out = tree.nodes.get("Material Output")
        out.location = (530, 0)
        tree.links.new(mask.outputs[0], out.inputs[0])
    ob.data.materials.append(ink)
    mod = ob.modifiers.new("Contour", "SOLIDIFY")
    mod.offset = -1
    mod.use_flip_normals = True
    mod.thickness = -width
    mod.material_offset = len(ob.data.materials) - 1
    mod.use_rim = False
