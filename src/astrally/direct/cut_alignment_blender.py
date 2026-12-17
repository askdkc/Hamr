"""Background Blender worker: one opaque geometry evaluation, many fixed cameras.

Use first-hit BVH rays at pixel centres (binary, no antialiasing). This is a
geometry ID pass, not the production beauty/compositor or a material simulation.
"""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def topology(mesh):
    digest = hashlib.sha256()
    # Connectivity in evaluated polygon order; the original cage is not indexed.
    digest.update(f"{len(mesh.vertices)}:".encode())
    for face in mesh.polygons:
        digest.update((",".join(map(str, face.vertices)) + ";").encode())
    return digest.hexdigest()


def _material_name(mesh, triangle):
    slot = triangle.material_index
    if slot < len(mesh.materials) and mesh.materials[slot] is not None:
        return mesh.materials[slot].name
    return None


def _object_geometry(obj, graph, bindings):
    require(not obj.particle_systems, f"Unsupported particle system: {obj.name}")
    require(
        all(
            m.show_render == m.show_viewport
            and m.type
            not in {
                "FLUID",
                "CLOTH",
                "SOFT_BODY",
                "DYNAMIC_PAINT",
                "MESH_SEQUENCE_CACHE",
                "OCEAN",
                "PARTICLE_SYSTEM",
                "EXPLODE",
            }
            for m in obj.modifiers
            if m.show_render or m.show_viewport
        ),
        f"Unsupported cache or differing render/viewport modifiers: {obj.name}",
    )
    obj = obj.evaluated_get(graph)
    mesh = obj.to_mesh()
    try:
        mesh.calc_loop_triangles()
        verts = [obj.matrix_world @ vertex.co for vertex in mesh.vertices]
        faces, labels = [], []
        for tri in mesh.loop_triangles:
            material = _material_name(mesh, tri)
            found = [i for i, mat in bindings if mat is None or material == mat]
            require(len(found) < 2, f"Ambiguous part bindings: {obj.name} / {material}")
            faces.append(tuple(tri.vertices))
            labels.append(found[0] if found else 0)
        require(
            all(i in labels for i, _ in bindings),
            f"No evaluated surface for a bound part/material on {obj.name}",
        )
        return verts, faces, labels
    finally:
        obj.to_mesh_clear()


def _geometry_layer(layer, graph, binding_map):
    require(
        not any(inst.is_instance for inst in graph.object_instances),
        "Geometry ID pass does not support evaluated instances",
    )
    verts, faces, labels, used = [], [], [], set()
    for obj in layer.objects:
        if obj.hide_render or not obj.visible_get(view_layer=layer):
            require(
                obj.hide_render
                or obj.type
                not in {
                    "MESH",
                    "CURVE",
                    "CURVES",
                    "SURFACE",
                    "META",
                    "VOLUME",
                    "POINTCLOUD",
                    "FONT",
                    "GPENCIL",
                    "GREASEPENCIL",
                },
                f"Render-visible geometry is disabled in the evaluated view layer: {obj.name}",
            )
            continue
        if obj.type != "MESH":
            require(
                obj.type in {"EMPTY", "ARMATURE", "CAMERA", "LIGHT", "LIGHT_PROBE"},
                f"Unsupported visible non-mesh geometry: {obj.name}",
            )
            continue
        require(not getattr(obj, "is_holdout", False), f"Unsupported holdout: {obj.name}")
        require(
            not hasattr(obj, "visible_camera") or obj.visible_camera,
            f"Unsupported camera-ray visibility: {obj.name}",
        )
        v, f, tags = _object_geometry(obj, graph, binding_map.get(obj.name, []))
        offset = len(verts)
        verts.extend(v)
        faces.extend(tuple(i + offset for i in tri) for tri in f)
        labels.extend(tags)
        used.add(obj.name)
    require(set(binding_map) <= used and faces, "Missing bound geometry or empty evaluated scene")
    return verts, faces, labels


def _landmarks(spec, layer, graph):
    points = {}
    for name, selector in spec.items():
        obj = layer.objects.get(selector["object"])
        require(obj is not None, f"Missing landmark object: {name}")
        obj = obj.evaluated_get(graph)
        if selector["bone"] is not None:
            bone = obj.pose.bones.get(selector["bone"]) if obj.type == "ARMATURE" else None
            require(bone is not None, f"Missing landmark bone: {name}")
            position = obj.matrix_world @ bone.head
        elif selector["vertex"] is not None:
            require(obj.type == "MESH", f"Expected a landmark mesh: {name}")
            mesh = obj.to_mesh()
            try:
                require(
                    topology(mesh) == selector["topology_sha256"],
                    f"Evaluated landmark topology pin mismatch: {name}",
                )
                index = selector["vertex"]
                require(index < len(mesh.vertices), f"Missing landmark vertex: {name}")
                position = obj.matrix_world @ mesh.vertices[index].co
            finally:
                obj.to_mesh_clear()
        else:
            require(obj.type == "EMPTY", f"Unqualified landmark must be an Empty: {name}")
            position = obj.matrix_world.translation.copy()
        points[name] = position
    return points


def _camera(scene, obj, canvas):
    lens = obj.data
    require(lens.type in {"PERSP", "ORTHO"}, f"Unsupported camera projection: {obj.name}")
    require(not lens.dof.use_dof, f"Disable depth-of-field for the alignment camera: {obj.name}")
    require(
        all(abs(v - 1.0) < 1e-5 for v in obj.matrix_world.to_scale()),
        f"Normalize scaled camera first: {obj.name}",
    )
    transform = obj.matrix_world.normalized()
    corners = list(lens.view_frame(scene=scene))
    lo = [min(v[i] for v in corners) for i in range(2)]
    hi = [max(v[i] for v in corners) for i in range(2)]
    meta = dict(
        name=obj.name,
        projection=lens.type,
        canvas=canvas,
        clip=[lens.clip_start, lens.clip_end],
        lens=lens.lens,
        ortho_scale=lens.ortho_scale,
        shift=[lens.shift_x, lens.shift_y],
        sensor=[lens.sensor_width, lens.sensor_height],
        sensor_fit=lens.sensor_fit,
        matrix_world=[list(row) for row in transform],
        forward=list((transform.to_3x3() @ Vector((0, 0, -1))).normalized()),
        center=list(transform.translation),
        view_frame=[list(point) for point in corners],
    )
    return transform, lo, hi, corners[0].z, meta


def _project(scene, camera, position, dimensions):
    projected = world_to_camera_view(scene, camera, position)
    return dict(
        xy=[projected.x * dimensions[0], (1.0 - projected.y) * dimensions[1]],
        in_frame=(
            camera.data.clip_start <= projected.z <= camera.data.clip_end
            and 0 <= projected.x < 1
            and 0 < projected.y <= 1
        ),
        depth=projected.z,
    )


def _ray_grid(camera, canvas, projection):
    transform, lo, hi, plane_z, meta = projection
    width, height = canvas
    near, far = meta["clip"]
    rotation = transform.to_3x3()
    axis = rotation @ Vector((0, 0, -1))
    persp = camera.data.type == "PERSP"

    def ray(x, y):
        fx = lo[0] + (hi[0] - lo[0]) * x / width
        fy = hi[1] - (hi[1] - lo[1]) * y / height
        if not persp:
            return transform @ Vector((fx, fy, -near)), axis, far - near
        vector = Vector((fx, fy, plane_z))
        start = transform @ (vector * (-near / plane_z))
        return start, (rotation @ vector).normalized(), (far - near) * vector.length / -plane_z

    return ray


def _visibility(sample, ray, scene_bvh, tags, camera, canvas):
    if not sample["in_frame"]:
        return None
    x, y = sample["xy"]
    # On an exact triangle edge, sample the nearest quarter-pixel only if the
    # exact ray misses all geometry. Never look past an exact occluding hit.
    for dx, dy in ((0, 0), (-0.25, 0), (0.25, 0), (0, -0.25), (0, 0.25)):
        if not (0 <= x + dx < canvas[0] and 0 <= y + dy < canvas[1]):
            continue
        point, _, index, _ = scene_bvh.ray_cast(*ray(x + dx, y + dy))
        if index is not None:
            depth = (point - Vector(camera["center"])).dot(Vector(camera["forward"]))
            return dict(part_id=tags[index], offset_px=[dx, dy], depth_bu=depth)
    return None


def _capture(scene, graph, layer, spec, vertices, faces, tags, points, out):
    all_surfaces = BVHTree.FromPolygons(vertices, faces, all_triangles=True)
    ids = {key: i for i, key in enumerate(sorted(spec["bindings"]), 1)}
    width, height = spec["canvas"]
    result = {}
    for name, view in spec["views"].items():
        obj = layer.objects.get(view["camera"])
        require(obj is not None and obj.type == "CAMERA", f"Missing scene camera: {view['camera']}")
        obj = obj.evaluated_get(graph)
        projection = _camera(scene, obj, spec["canvas"])
        ray = _ray_grid(obj, spec["canvas"], projection)
        labels = np.zeros((height, width), dtype=np.uint16)
        isolated_parts = {
            part
            for part, expected in view["parts"].items()
            if expected["visibility"] in {"hidden", "partial"}
        }
        for order in view["order"].values():
            isolated_parts.update((order["front"], order["back"]))
        isolated = {}
        for part in sorted(isolated_parts):
            selected = [face for face, tag in zip(faces, tags, strict=True) if tag == ids[part]]
            bvh = BVHTree.FromPolygons(vertices, selected, all_triangles=True)
            isolated[part] = (bvh, np.zeros((height, width), dtype=np.bool_))
        for y in range(height):
            for x in range(width):
                camera_ray = ray(x + 0.5, y + 0.5)
                index = all_surfaces.ray_cast(*camera_ray)[2]
                if index is not None:
                    labels[y, x] = tags[index]
                for bvh, mask in isolated.values():
                    mask[y, x] = bvh.ray_cast(*camera_ray)[2] is not None
        used = {key for part in view["parts"].values() for key in part["landmarks"]}
        projections = {}
        for key in sorted(used):
            sample = _project(scene, obj, points[key], spec["canvas"])
            sample["kind"] = "bone" if spec["landmarks"][key]["bone"] is not None else "surface"
            sample["first_hit"] = _visibility(
                sample,
                ray,
                all_surfaces,
                tags,
                projection[-1],
                spec["canvas"],
            )
            projections[key] = sample
        path = out / f"{name}.npz"
        with path.open("xb") as stream:
            np.savez_compressed(
                stream,
                labels=labels,
                **{f"isolated_{p}": a for p, (_, a) in isolated.items()},
            )
        result[name] = dict(
            camera=projection[-1],
            mask_sha256=sha(path),
            landmarks=projections,
        )
    return result


def _preflight(scene, spec):
    render = scene.render
    require(
        not any((bpy.data.libraries, bpy.data.cache_files, bpy.data.volumes)),
        "External linked .blend/cache/volume dependencies are not supported",
    )
    require(
        not render.use_border and not render.use_multiview and not render.use_motion_blur,
        "Alignment requires full-frame mono capture without motion blur",
    )
    compositor = getattr(scene, "compositing_node_group", None)
    if not hasattr(scene, "compositing_node_group"):
        compositor = getattr(scene, "node_tree", None) if scene.use_nodes else None
    require(compositor is None, "Disable compositing for geometry alignment")
    require(
        render.pixel_aspect_x == render.pixel_aspect_y and render.resolution_percentage == 100,
        "Alignment requires 100% render scale and square pixels",
    )
    require([render.resolution_x, render.resolution_y] == spec["canvas"], "Camera canvas mismatch")
    require(abs(render.fps / render.fps_base - spec["fps"]) < 1e-8, "Blender/edit clock mismatch")
    require(scene.frame_start <= spec["frame"] <= scene.frame_end, "Frame outside saved scene")


def run(request):
    spec = json.loads(request.read_text())
    scene = bpy.data.scenes.get(spec["scene"])
    require(scene is not None, f"Missing saved scene: {spec['scene']}")
    bpy.context.window.scene = scene
    layer = scene.view_layers.get(spec["view_layer"])
    require(layer is not None, f"Missing view layer: {spec['view_layer']}")
    bpy.context.window.view_layer = layer
    _preflight(scene, spec)
    scene.frame_set(spec["frame"], subframe=spec["subframe"])
    production = next(view for view in spec["views"].values() if view["role"] == "production")
    require(
        scene.camera is not None and scene.camera.name == production["camera"],
        "Production view must name the scene's active camera at the checked frame",
    )
    graph = bpy.context.evaluated_depsgraph_get()
    binding_map = {}
    for i, name in enumerate(sorted(spec["bindings"]), 1):
        for binding in spec["bindings"][name]:
            binding_map.setdefault(binding["object"], []).append((i, binding["material"]))
    verts, faces, tags = _geometry_layer(layer, graph, binding_map)
    points = _landmarks(spec["landmarks"], layer, graph)
    pose = hashlib.sha256(np.asarray(verts, dtype="<f8").tobytes())
    pose.update(np.asarray(faces, dtype="<u8").tobytes())
    pose.update(np.asarray(tags, dtype="<u2").tobytes())
    pose.update(json.dumps({k: list(p) for k, p in points.items()}).encode())
    views = _capture(scene, graph, layer, spec, verts, faces, tags, points, request.parent)
    with (request.parent / "capture.json").open("x") as stream:
        json.dump(
            dict(
                scene=scene.name,
                view_layer=layer.name,
                frame=scene.frame_current,
                subframe=scene.frame_subframe,
                fps=spec["fps"],
                canvas=spec["canvas"],
                source_sha256=sha(Path(bpy.data.filepath)),
                pose_sha256=pose.hexdigest(),
                backend="blender_evaluated_opaque_mesh_bvh_pixel_center",
                blender=bpy.app.version_string,
                views=views,
            ),
            stream,
            allow_nan=False,
        )


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
