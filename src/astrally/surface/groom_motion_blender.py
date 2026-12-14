"""Bake guide displacement into a portable shape-key mesh sampled by both curve layers."""

import json

import bpy
import numpy as np

from astrally.surface.groom_ir import guide_offsets


def animated_offsets(scene, offsets):
    mesh = bpy.data.meshes.new("Guide displacement in metres")
    mesh.vertices.add(offsets.shape[1] * offsets.shape[2])
    mesh.update()
    carrier = bpy.data.objects.new(mesh.name, mesh)
    scene.collection.objects.link(carrier)
    carrier.hide_render = True
    carrier.hide_set(True)
    carrier.shape_key_add(name="Rest", from_mix=False)
    for frame, sample in enumerate(offsets[1:], 2):
        key = carrier.shape_key_add(name=f"Guide delta {frame:03d}", from_mix=False)
        key.data.foreach_set("co", sample.ravel())
        for time in (frame - 1, frame, frame + 1):
            key.value = float(frame == time)
            key.keyframe_insert(data_path="value", frame=time)
    action = mesh.shape_keys.animation_data.action
    for layer in action.layers:
        for strip in layer.strips:
            for channelbag in strip.channelbags:
                for curve in channelbag.fcurves:
                    for point in curve.keyframe_points:
                        point.interpolation = "LINEAR"
    return carrier


def transfer_group(carrier):
    tree = bpy.data.node_groups.new("Follow guide displacement", "GeometryNodeTree")
    for side in ("INPUT", "OUTPUT"):
        tree.interface.new_socket(name="Geometry", in_out=side, socket_type="NodeSocketGeometry")

    def node(kind, x, y):
        item = tree.nodes.new(kind)
        item.location = (x, y)
        return item

    source = node("GeometryNodeObjectInfo", -700, 200)
    source.inputs["Object"].default_value = carrier
    index = node("GeometryNodeInputNamedAttribute", -700, -200)
    index.data_type = "INT"
    index.inputs["Name"].default_value = "guide_point"
    sample = node("GeometryNodeSampleIndex", -400, 140)
    sample.data_type = "FLOAT_VECTOR"
    sample.domain = "POINT"
    apply = node("GeometryNodeSetPosition", -100, 300)
    link = tree.links.new
    link(source.outputs["Geometry"], sample.inputs["Geometry"])
    link(node("GeometryNodeInputPosition", -700, -80).outputs[0], sample.inputs["Value"])
    link(index.outputs["Attribute"], sample.inputs["Index"])
    link(node("NodeGroupInput", -400, 350).outputs[0], apply.inputs["Geometry"])
    link(sample.outputs["Value"], apply.inputs["Offset"])
    link(apply.outputs[0], node("NodeGroupOutput", 150, 300).inputs[0])
    return tree


def bind(scene, packet, selected, options):
    control = options["motion"]
    offsets = guide_offsets(packet, options["sha256"], control)
    scene.frame_start, scene.frame_end = 1, len(offsets)
    scene.render.fps = control["fps"]
    scene["motion_sha256"] = control["offsets_sha256"]
    group = transfer_group(animated_offsets(scene, offsets))
    guides, points = packet.sim_guides.shape[:2]
    indices = np.arange(guides * points, dtype=np.int32).reshape(guides, points)
    for key, parents in (
        ("Simulation guides", np.arange(guides)),
        ("Render strands", packet.render_parent[selected]),
    ):
        obj = scene.objects[key]
        obj.hide_viewport = False
        obj.hide_set(key == "Simulation guides")
        attr = obj.data.attributes.new("guide_point", "INT", "POINT")
        attr.data.foreach_set("value", indices[parents].ravel())
        obj.modifiers.new(group.name, "NODES").node_group = group
    scene.frame_set(1)
    return offsets


def check(dest, packet, selected, offsets):
    """Check evaluated native curve positions independently of Blender's guide index field."""
    scene = bpy.context.scene
    points = packet.strands.shape[1]
    values = np.empty((len(selected), points, 3), np.float32)
    samples = []
    for frame in range(1, len(offsets) + 1):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        obj = scene.objects["Render strands"].evaluated_get(graph)
        obj.data.position_data.foreach_get("vector", values.ravel())
        error = root_error = 0.0
        for i in range(0, len(selected), 4096):
            ids = selected[i : i + 4096]
            base = packet.strands[ids, :, :3]
            expected = base + offsets[frame - 1, packet.render_parent[ids]]
            actual = values[i : i + len(ids)]
            error = max(error, float(abs(actual - expected).max()))
            root_error = max(root_error, float(abs(actual[:, 0] - base[:, 0]).max()))
            if not np.isfinite(actual).all() or error > 1e-6 or root_error > 1e-7:
                raise ValueError(f"lost guide motion at frame {frame}, position error {error}")
        samples.append(dict(frame=frame, max_axis_error_m=error, max_root_axis_error_m=root_error))
    report = dict(
        cache_sha256=scene["motion_sha256"],
        frames=scene.frame_end,
        fps=scene.render.fps,
        inspected=samples,
        strands=len(selected),
        guide_cache_bytes=offsets.nbytes,
    )
    (dest / "motion-check.json").write_text(json.dumps(report, indent=2) + "\n")
