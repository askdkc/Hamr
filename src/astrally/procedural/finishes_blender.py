"""World-space light and object-local relief for procedural Cycles materials."""

import numpy as np


def atmosphere(scene, env):
    sun = scene.objects["Sun"].data
    sun.color = env.get("sun_color", [1, 1, 1])
    scene.view_settings.exposure = env.get("exposure", 0)
    contrast = env.get("contrast", "neutral")
    if contrast != "neutral":
        scene.view_settings.look = (
            "AgX - Medium High Contrast" if contrast == "medium" else "AgX - High Contrast"
        )
    if not env.get("horizon"):
        return
    tree = scene.world.node_tree
    coord = tree.nodes.new("ShaderNodeTexCoord")
    xyz = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(coord.outputs["Normal"], xyz.inputs[0])
    elevation = tree.nodes.new("ShaderNodeMath")
    elevation.operation = "ABSOLUTE"
    tree.links.new(xyz.outputs["Z"], elevation.inputs[0])
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*env["horizon"], 1)
    ramp.color_ramp.elements[1].color = (*env["sky"], 1)
    ramp.color_ramp.elements[1].position = 0.58
    tree.links.new(elevation.outputs[0], ramp.inputs[0])
    tree.links.new(ramp.outputs[0], tree.nodes["Background"].inputs["Color"])
    for i, n in enumerate((ramp, elevation, xyz, coord)):
        n.location = (-720 - i * 230, 260)


def finish(mesh, p):
    mat = mesh.materials[0]
    tree = mat.node_tree
    nodes = tree.nodes
    link = tree.links.new
    bsdf = nodes["Principled BSDF"]
    kind = p.get("surface")
    if p.get("colors"):
        rgb = np.asarray(p["colors"], dtype=np.float32)
        values = np.ones((len(rgb), 4), dtype=np.float32)
        values[:, :3] = rgb
        attr = mesh.color_attributes.new(name="pigment", type="FLOAT_COLOR", domain="POINT")
        attr.data.foreach_set("color", values.ravel())
        pigment = nodes.new("ShaderNodeVertexColor")
        pigment.layer_name = "pigment"
        pigment.location = (-630, 430)
        link(pigment.outputs["Color"], bsdf.inputs["Base Color"])
    if kind == "scales":
        cells = nodes.new("ShaderNodeTexVoronoi")
        cells.location = (-990, -230)
        cells.feature = "DISTANCE_TO_EDGE"
        cells.inputs["Scale"].default_value = 172
        coords = nodes.new("ShaderNodeTexCoord")
        coords.location = (-1230, -200)
        link(coords.outputs["Object"], cells.inputs["Vector"])
        relief = nodes.new("ShaderNodeBump")
        relief.inputs["Strength"].default_value = 0.32
        relief.inputs["Distance"].default_value = 0.00029
        relief.location = (-530, -170)
        link(cells.outputs["Distance"], relief.inputs["Height"])
        link(relief.outputs[0], bsdf.inputs["Normal"])
        bsdf.inputs["Coat Weight"].default_value = 0.29
        bsdf.inputs["Coat Roughness"].default_value = 0.22
        return
    if kind == "glazing":
        bsdf.inputs["IOR"].default_value = 1.46
        bsdf.inputs["Coat Weight"].default_value = 0.18
        return
    if kind == "glass":
        bsdf.inputs["IOR"].default_value = 1.51
        bsdf.inputs["Coat Weight"].default_value = 0.42
        bsdf.inputs["Coat Roughness"].default_value = 0.09
    if kind == "leaf":
        thin = nodes.new("ShaderNodeBsdfTranslucent")
        thin.inputs[0].default_value = (*p["color"], 1)
        thin.location = (-190, -620)
        mix = nodes.new("ShaderNodeMixShader")
        mix.location = (120, 130)
        mix.inputs[0].default_value = 0.36
        link(bsdf.outputs[0], mix.inputs[1])
        link(thin.outputs[0], mix.inputs[2])
        link(mix.outputs[0], nodes["Material Output"].inputs["Surface"])
    if kind not in ("limestone", "glass", "bark", "deck", "concrete", "enamel", "ballast", "water"):
        return
    # Low-frequency pigment and roughness vary separately from surface pores.
    scale, grain, depth = {
        "limestone": (1.4, 62, 0.008),
        "bark": (17, 89, 0.007),
        "glass": (4, 32, 0.0006),
        "deck": (1.6, 75, 0.0018),
        "concrete": (2.4, 45, 0.004),
        "enamel": (8, 140, 0.000018),
        "ballast": (7, 27, 0.031),
        "water": (0.7, 2.3, 0.01),
    }[kind]
    coord = nodes.new("ShaderNodeTexCoord")
    coord.location = (-1220, 0)
    coordinates = coord.outputs["Object"]
    if kind == "enamel":
        flow = nodes.new("ShaderNodeVectorMath")
        flow.operation = "MULTIPLY"
        flow.inputs[1].default_value = (1, 1, 0.061)
        link(coordinates, flow.inputs[0])
        coordinates = flow.outputs[0]
    if kind == "deck":
        coordinates = nodes.new("ShaderNodeNewGeometry").outputs["Position"]

    def noise(scale, y):
        n = nodes.new("ShaderNodeTexNoise")
        n.location = (-960, y)
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = 6
        n.inputs["Roughness"].default_value = 0.63
        link(coordinates, n.inputs["Vector"])
        return n.outputs["Fac"]

    patch = noise(scale, 380)
    if kind != "water":
        tint = nodes.new("ShaderNodeValToRGB")
        tint.location = (-670, 380)
        shade = tint.color_ramp
        base = np.asarray(p["color"])
        dark = {"deck": 0.55, "glass": 0.58, "enamel": 0.965, "bark": 0.35}.get(kind, 0.24)
        shade.elements[0].position = 0.33
        shade.elements[0].color = (*(base * dark), 1)
        shade.elements[1].position = 0.62
        shade.elements[1].color = (*(base * (1.02 if kind == "enamel" else 1.38)), 1)
        if kind == "limestone":
            shade.elements.new(0.39).color = (0.053, 0.074, 0.021, 1)
        link(patch, tint.inputs[0])
        pigment = tint.outputs[0]
        if kind == "glass":
            # Vary mineral colour per physical shard. Freshly exposed bevels show
            # a shorter path through coloured glass than either broad face.
            geometry = nodes.new("ShaderNodeNewGeometry")
            geometry.location = (-1580, 860)
            island = nodes.new("ShaderNodeMapRange")
            island.location = (-1250, 860)
            island.inputs["To Min"].default_value = 0.57
            island.inputs["To Max"].default_value = 1.26
            link(geometry.outputs["Random Per Island"], island.inputs[0])
            mineral = nodes.new("ShaderNodeVectorMath")
            mineral.operation = "SCALE"
            mineral.location = (-830, 880)
            link(pigment, mineral.inputs[0])
            link(island.outputs[0], mineral.inputs["Scale"])
            dot = nodes.new("ShaderNodeVectorMath")
            dot.operation = "DOT_PRODUCT"
            dot.inputs[1].default_value = (1, 0, 0)
            link(geometry.outputs["True Normal"], dot.inputs[0])
            edge = nodes.new("ShaderNodeMath")
            edge.operation = "ABSOLUTE"
            link(dot.outputs["Value"], edge.inputs[0])
            amount = nodes.new("ShaderNodeMapRange")
            amount.inputs["From Min"].default_value = 0.73
            amount.inputs["From Max"].default_value = 0.998
            link(edge.outputs[0], amount.inputs[0])
            blend = nodes.new("ShaderNodeMixRGB")
            blend.inputs[1].default_value = (0.89, 0.94, 0.99, 1)
            link(amount.outputs[0], blend.inputs[0])
            link(mineral.outputs[0], blend.inputs[2])
            pigment = blend.outputs[0]
            for i, n in enumerate((blend, amount, edge, dot)):
                n.location = (-430 - i * 240, 1300)
        link(pigment, bsdf.inputs["Base Color"])
    smooth = nodes.new("ShaderNodeMapRange")
    smooth.location = (-620, 60)
    wet = kind == "deck" and p["roughness"] < 0.15
    smooth.inputs["From Min"].default_value = 0.42
    smooth.inputs["From Max"].default_value = 0.55
    smooth.inputs["To Min"].default_value = max(0.032, p["roughness"] * 0.57)
    smooth.inputs["To Max"].default_value = 0.38 if wet else min(0.99, p["roughness"] * 1.26)
    link(patch, smooth.inputs["Value"])
    link(smooth.outputs[0], bsdf.inputs["Roughness"])
    if kind == "enamel":
        smooth.inputs["To Min"].default_value = p["roughness"] * 0.95
        smooth.inputs["To Max"].default_value = p["roughness"] * 1.08
        bsdf.inputs["Coat Weight"].default_value = 0.29
        bsdf.inputs["Coat Roughness"].default_value = 0.15
        return
    bump = nodes.new("ShaderNodeBump")
    bump.location = (-405, -240)
    bump.inputs["Strength"].default_value = 0.52
    bump.inputs["Distance"].default_value = depth
    link(noise(grain, -120), bump.inputs["Height"])
    link(bump.outputs[0], bsdf.inputs["Normal"])
