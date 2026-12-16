"""Blender worker for cloth panels. Input, dynamics and render geometry stay distinct."""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fibers import textile  # noqa: E402
from materials_blender import make_material  # noqa: E402


def write_attribute(data, name, values, kind="FLOAT", domain="POINT"):
    attr = data.attributes.new(name, kind, domain)
    attr.data.foreach_set(
        "vector" if kind == "FLOAT_VECTOR" else "value",
        np.ascontiguousarray(values, np.int32 if kind == "INT" else np.float32).ravel(),
    )


def uv_grid(shape, factor):
    h, w = shape[:2]
    return np.stack(
        np.meshgrid(
            np.linspace(0, 1, (w - 1) * factor + 1), np.linspace(0, 1, (h - 1) * factor + 1)
        ),
        axis=-1,
    )


def position(grid, uv, triangular):
    """Independent CPU reference for the fixed lower-left to upper-right diagonal."""
    extent = np.array([grid.shape[1] - 1, grid.shape[0] - 1])
    xy = uv * extent
    cell = np.minimum(xy.astype(int), extent - 1)
    i, j = cell[..., 0], cell[..., 1]
    a, b, c, d = grid[j, i], grid[j, i + 1], grid[j + 1, i + 1], grid[j + 1, i]
    u, v = (xy - cell)[..., 0:1], (xy - cell)[..., 1:2]
    diag = np.minimum(u, v) if triangular else u * v
    return a + (b - a) * u + (d - a) * v + (a - b + c - d) * diag


def object_for(name, data, visible=True):
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.hide_render = not visible
    obj.hide_set(not visible)
    return obj


def rest_attrs(data, uv, lift):
    write_attribute(
        data, "rest_uv", np.column_stack((uv.reshape(-1, 2), np.zeros(lift.size))), "FLOAT_VECTOR"
    )
    write_attribute(data, "lift_m", lift)


def mesh(name, xyz, uv, triangles=False, visible=False):
    h, w = xyz.shape[:2]
    a = np.arange(h * w).reshape(h, w)[:-1, :-1].ravel()
    b, c, d = a + 1, a + w + 1, a + w
    faces = np.array([a, b, c, d]).T
    if triangles:
        faces = np.concatenate((faces[:, :3], faces[:, (0, 2, 3)]))
    data = bpy.data.meshes.new(name)
    data.from_pydata(xyz.reshape(-1, 3).tolist(), [], faces.tolist())
    data.update()
    if data.validate() or any(p.area <= 1e-14 for p in data.polygons):
        raise ValueError("degenerate panel mesh")
    layer = data.uv_layers.new(name="Pattern")
    layer.uv.foreach_set(
        "vector", np.ascontiguousarray(uv.reshape(-1, 2)[faces], np.float32).ravel()
    )
    data.polygons.foreach_set("use_smooth", np.ones(len(faces), dtype=bool))
    rest_attrs(data, uv, np.zeros(h * w))
    return object_for(name, data, visible)


def attachment(target, label):
    """Reusable live UV surface attachment for meshes and native Curves."""
    tree = bpy.data.node_groups.new(label, "GeometryNodeTree")
    for side in ("INPUT", "OUTPUT"):
        tree.interface.new_socket(name="Geometry", in_out=side, socket_type="NodeSocketGeometry")
    link = tree.links.new

    def node(kind, x, y):
        instance = tree.nodes.new(kind)
        instance.location = (x, y)
        return instance

    def attr(key, x, y, kind="FLOAT_VECTOR"):
        field = node("GeometryNodeInputNamedAttribute", x, y)
        field.data_type = kind
        field.inputs["Name"].default_value = key
        return field.outputs["Attribute"]

    geometry = node("GeometryNodeObjectInfo", -920, 400)
    geometry.transform_space = "RELATIVE"
    geometry.inputs["Object"].default_value = target
    pattern = attr("Pattern", -920, 100)
    rest = attr("rest_uv", -920, -100)

    def sample(kind, y):
        lookup = node("GeometryNodeSampleUVSurface", -370, y)
        lookup.data_type = "FLOAT_VECTOR"
        link(geometry.outputs["Geometry"], lookup.inputs["Mesh"])
        link(node(kind, -620, y - 50).outputs[0], lookup.inputs["Value"])
        link(pattern, lookup.inputs["UV Map"])
        link(rest, lookup.inputs["Sample UV"])
        return lookup.outputs["Value"]

    pos = sample("GeometryNodeInputPosition", 300)
    normal = sample("GeometryNodeInputNormal", -50)
    unit = node("ShaderNodeVectorMath", -150, -80)
    unit.operation = "NORMALIZE"
    link(normal, unit.inputs[0])
    offset = node("ShaderNodeVectorMath", 50, -80)
    offset.operation = "SCALE"
    link(unit.outputs[0], offset.inputs[0])
    link(attr("lift_m", -150, -310, "FLOAT"), offset.inputs["Scale"])
    moved = node("GeometryNodeSetPosition", 300, 300)
    link(node("NodeGroupInput", 50, 420).outputs[0], moved.inputs["Geometry"])
    link(pos, moved.inputs["Position"])
    link(offset.outputs[0], moved.inputs["Offset"])
    link(moved.outputs[0], node("NodeGroupOutput", 530, 300).inputs[0])
    return tree


def bind(obj, group):
    obj.modifiers.new("Follow pattern UV", "NODES").node_group = group


def thread_material(role, job):
    mat = bpy.data.materials.new("Thread / " + role)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    p = job["material"]["parameters"]
    if role.startswith("Stitch"):
        row = job["panel"]["stitches"][int(role.split()[1]) - 1]
        bsdf = nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = (*row["color_linear"], 1)
        bsdf.inputs["Metallic"].default_value = row["metallic"]
        bsdf.inputs["Roughness"].default_value = 0.29
    else:
        nodes.remove(nodes["Principled BSDF"])
        bsdf = nodes.new("ShaderNodeBsdfHairPrincipled")
        bsdf.model = "CHIANG"
        bsdf.parametrization = "COLOR"
        bsdf.inputs["Color"].default_value = (*p["base_color_linear"], 1)
        bsdf.inputs["Roughness"].default_value = max(0.08, p["roughness"])
        if p["ior"] is not None:
            bsdf.inputs["IOR"].default_value = p["ior"]
        links.new(bsdf.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mat


def add_threads(batch, sim_grid, job, group):
    data = bpy.data.hair_curves.new(batch.role)
    n, m = batch.lift_m.shape
    data.add_curves([m] * n)
    xyz = position(sim_grid, batch.uv, True)
    data.position_data.foreach_set("vector", np.ascontiguousarray(xyz, np.float32).ravel())
    write_attribute(data, "astrally_id_bits", batch.ids, "INT", "CURVE")
    write_attribute(data, "radius", batch.radius_m)
    write_attribute(data, "root_to_tip", batch.along)
    rest_attrs(data, batch.uv, batch.lift_m)
    data.materials.append(thread_material(batch.role, job))
    obj = object_for(batch.role, data)
    bind(obj, group)


def make_cloth(sim, uv, job):
    panel = job["panel"]
    edge = panel["pinned_edge"]
    pins = np.flatnonzero(uv.reshape(-1, 2)[:, "uv".index(edge[0])] == int(edge[1]))
    anchor = sim.vertex_groups.new(name="Seam pins")
    anchor.add(pins.tolist(), 1.0, "REPLACE")
    cloth = sim.modifiers.new("Guide triangles only", "CLOTH")
    cloth.settings.vertex_group_mass = anchor.name
    cloth.settings.quality = 12
    area = sum(poly.area for poly in sim.data.polygons)
    mass = area * job["properties"]["areal_density"] / len(sim.data.vertices)
    cloth.settings.mass = mass
    if not math.isclose(cloth.settings.mass, mass, rel_tol=1e-5):
        raise ValueError("particle mass outside solver range")
    controls = panel["solver"]
    for key in (
        "tension_stiffness",
        "compression_stiffness",
        "bending_stiffness",
        "shear_stiffness",
        "air_damping",
    ):
        setattr(cloth.settings, key, controls[key])
        if not math.isclose(getattr(cloth.settings, key), controls[key], rel_tol=1e-5):
            raise ValueError(f"unsupported Blender solver value for {key}")
    collision = cloth.collision_settings
    collision.use_self_collision = controls["self_collision"]
    collision.self_friction = controls["friction"]
    collision.distance_min = collision.self_distance_min = job["properties"]["thickness_mm"] * 0.001


def setup(job):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    scene.cycles_curves.shape = "THICK"
    scene.view_settings.view_transform = "AgX"
    scene["material_sha256"] = job["master"]["master_sha256"]
    scene["fiber_lod"] = job["lod"]
    panel = job["panel"]
    grid = np.array(panel["control_grid_m"])
    control = mesh("Input", grid, uv_grid(grid.shape, 1))
    sim_uv = uv_grid(grid.shape, panel["simulation_refine"])
    control.modifiers.new("Fixed pattern diagonal", "TRIANGULATE").quad_method = "FIXED"
    sim_grid = position(grid, sim_uv, True)
    sim = mesh("Simulation", sim_grid, sim_uv, triangles=True)
    bind(sim, attachment(control, "Input to solver"))
    make_cloth(sim, sim_uv, job)
    refine = 1 if job["lod"] == "far" else panel["render_refine"]
    uv = uv_grid(sim_grid.shape, refine)
    render = mesh("Render", position(sim_grid, uv, True), uv, visible=True)
    group = attachment(sim, "Simulation to surface and fibres")
    bind(render, group)
    render.data.materials.append(make_material(job["material"])[0])
    solid = render.modifiers.new("Inward hem thickness", "SOLIDIFY")
    solid.offset = -1
    solid.thickness = job["properties"]["thickness_mm"] * 0.001
    for batch in textile(job):
        add_threads(batch, sim_grid, job, group)
    # Frame the authored panel in its local basis, including imported vertical panels.
    u = Vector((grid[:, -1] - grid[:, 0]).mean(axis=0)).normalized()
    v = Vector((grid[-1] - grid[0]).mean(axis=0)).normalized()
    normal = u.cross(v).normalized()
    if normal.length < 0.99:
        raise ValueError("ambiguous panel orientation")
    center = Vector(grid.mean(axis=(0, 1)))
    width = max(panel["span_mm"]) * 0.001
    camera = bpy.data.cameras.new("Panel camera")
    camera.type = "ORTHO"
    camera.ortho_scale = width * 2.0
    camera.clip_start = width * 0.001
    scene.camera = object_for(camera.name, camera)
    scene.camera.location = center + width * (normal * 2 + v * -0.9)
    scene.camera.rotation_euler = (
        (center - scene.camera.location).to_track_quat("-Z", "Y").to_euler()
    )
    scene["inspection_center"] = list(center)
    scene.world = bpy.data.worlds.new("Studio environment")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.18
    for name, direction, energy in (
        ("Front", normal + 0.3 * v, 17),
        ("Side", -u + 0.35 * normal, 32),
        ("Back", v - 0.45 * normal, 45),
    ):
        light = bpy.data.lights.new(name, "AREA")
        light.energy = energy * width**2
        light.size = width * 0.8
        lamp = object_for(name, light)
        lamp.location = center + width * direction
        lamp.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    production_settings(scene, job["samples"])


def production_settings(scene, samples):
    scene.render.resolution_x, scene.render.resolution_y = 3840, 2160
    scene.render.resolution_percentage = 100
    cycles = scene.cycles
    cycles.samples = samples
    cycles.max_bounces = cycles.transparent_max_bounces = 16
    cycles.glossy_bounces = cycles.diffuse_bounces = 8
    cycles.transmission_bounces = 12
    cycles.use_adaptive_sampling = True
    cycles.adaptive_threshold = 0.005
    cycles.use_denoising = False


def get_positions(data):
    points = data.vertices if isinstance(data, bpy.types.Mesh) else data.position_data
    xyz = np.empty((len(points), 3), np.float32)
    points.foreach_get("co" if isinstance(data, bpy.types.Mesh) else "vector", xyz.ravel())
    return xyz


def observe(job):
    scene = bpy.context.scene
    objs = scene.objects
    control, sim, render = (objs[k] for k in ("Input", "Simulation", "Render"))
    if (
        [m.type for m in sim.modifiers] != ["NODES", "CLOTH"]
        or [m.type for m in render.modifiers] != ["NODES", "SOLIDIFY"]
        or control.modifiers[0].type != "TRIANGULATE"
        or scene["material_sha256"] != job["master"]["master_sha256"]
    ):
        raise ValueError("unexpected saved mesh roles or material")
    grid = np.array(job["panel"]["control_grid_m"])
    shape = uv_grid(grid.shape, job["panel"]["simulation_refine"]).shape[:2]
    observed = []
    batches = textile(job)
    for frame in range(1, 5):
        scene.frame_set(frame)
        deps = bpy.context.evaluated_depsgraph_get()
        solver_mesh = sim.evaluated_get(deps).data
        solver = get_positions(solver_mesh).reshape(*shape, 3)
        normals = np.empty_like(solver)
        solver_mesh.vertices.foreach_get("normal", normals.ravel())
        if frame == 1:
            rest = solver.copy()
            if not np.allclose(
                rest, get_positions(sim.data).reshape(rest.shape), rtol=0, atol=2e-6
            ):
                raise ValueError("input did not drive the expected rest shape")
        refine = 1 if job["lod"] == "far" else job["panel"]["render_refine"]
        uv = uv_grid(shape, refine)
        expected = position(solver, uv, True).reshape(-1, 3)
        actual = get_positions(render.evaluated_get(deps).data)
        if len(actual) != 2 * len(expected):
            raise ValueError("missing solidified shell")
        error = np.linalg.norm(actual[: len(expected)] - expected, axis=1).max()
        for batch in batches:
            obj = objs[batch.role]
            data = obj.evaluated_get(deps).data
            xyz = get_positions(data).reshape(*batch.lift_m.shape, 3)
            if not np.all(np.isfinite(xyz)):
                raise ValueError("invalid fibre coordinates")
            direction = position(normals, batch.uv, True)
            direction /= np.maximum(np.linalg.norm(direction, axis=-1, keepdims=True), 1e-12)
            target = position(solver, batch.uv, True) + direction * batch.lift_m[..., None]
            error = max(error, np.linalg.norm(xyz - target, axis=-1).max())
        delta = np.linalg.norm(solver - rest, axis=-1)
        if not np.isfinite(delta).all() or not error <= 3e-6:
            raise ValueError(f"attachment failed at frame {frame}, error {error} m")
        observed.append(
            dict(
                frame=frame, max_offset_error_m=float(error), max_displacement_m=float(delta.max())
            )
        )
    return dict(
        blender=bpy.app.version_string,
        reopened=True,
        frames=observed,
        meshes={o.name: len(o.data.vertices) for o in (control, sim, render)},
        solver_mass_kg_per_vertex=sim.modifiers[-1].settings.mass,
        curves={b.role: len(b.ids) for b in batches},
        curve_points=sum(b.lift_m.size for b in batches),
    )


def main(root):
    job = json.loads((root / "job.json").read_bytes())
    setup(job)
    target = str(root / "panel.blend")
    bpy.ops.wm.save_as_mainfile(filepath=target, compress=True)
    bpy.ops.wm.open_mainfile(filepath=target, load_ui=False, use_scripts=False)
    report = observe(job)
    (root / "observed.json").write_text(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
