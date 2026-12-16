"""Portable Cycles Metal fixture for calibrated material and coupled contact diagnostics."""

import hashlib
import json
import math
import resource
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fiber_blender import (
    attachment,
    bind,
    get_positions,
    mesh,
    object_for,
    rest_attrs,
    write_attribute,
)
from fiber_network_blender import Graph, silk_response
from garment_mesher_blender import metal
from groom_motion_blender import animated_offsets, transfer_group

from astrally.scripts.cycles_device import configure as configure_cycles  # noqa: E402
from astrally.scripts.cycles_device import script_args  # noqa: E402
from astrally.scripts.file_digest import file_sha256 as digest  # noqa: E402


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def check_artwork(root):
    # Blender has no dependency on Pydantic. Use the same canonical digest
    # as production.board.checked for this single-panel, cast-free fixture.
    lock = json.loads((root / "board.lock.json").read_bytes())
    board = lock["board"]
    encoded = json.dumps(board, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if (
        lock["digest"] != hashlib.sha256(encoded.encode()).hexdigest()
        or board["version"] != "astrally.image-board/2"
        or board["cast"] != {}
        or len(board["panels"]) != 1
        or board["panels"][0]["role"] != "shot"
        or board["panels"][0]["image"] != {"file": "key.png", "sha256": digest(root / "key.png")}
    ):
        raise ValueError("expected a locked, cast-free silk reference")


def animate(scene, obj, offsets):
    carrier = animated_offsets(scene, offsets.astype(np.float32))
    carrier.name = obj.name + " · deformation"
    count = int(np.prod(offsets.shape[1:-1]))
    write_attribute(obj.data, "guide_point", np.arange(count), "INT")
    obj.modifiers.new("Follow solver", "NODES").node_group = transfer_group(carrier)


def material(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes.clear()
    return m, Graph(m.node_tree)


def output(g, source):
    g.node("ShaderNodeOutputMaterial", 1340, source)


def silk(model, axis, job, extent):
    m, g = material("Two-colour silk · measured key")
    g.y = -1300
    uv = g.node("ShaderNodeUVMap", -4100)
    uv.uv_map = "Pattern"
    u, v, _ = g.node("ShaderNodeSeparateXYZ", -3900, uv.outputs[0]).outputs
    # A five-end satin draft. The artist has aligned the two optical axes to the chart.
    pitches = job["pitch_m"]
    cols = g.calc("MULTIPLY", -3650, u, extent[0] / pitches[1])
    nx = g.calc("FLOOR", -3430, cols)
    x = g.calc("COSINE", -3210, g.calc("MULTIPLY", -3440, cols, 2 * math.pi))
    g.y = -1750
    rows = g.calc("MULTIPLY", -3650, v, extent[1] / pitches[0])
    ny = g.calc("FLOOR", -3430, rows)
    y = g.calc("COSINE", -3210, g.calc("MULTIPLY", -3440, rows, 2 * math.pi))
    g.y = -2130
    index = g.calc("ADD", -3020, nx, g.calc("MULTIPLY", -3230, ny, 2))
    turn = g.calc("LESS_THAN", -2600, g.calc("MODULO", -2810, index, 5), 1)
    g.y = -1510
    shape = g.calc("MULTIPLY_ADD", -2360, turn, g.calc("SUBTRACT", -2600, y, x), x)
    g.y = -850
    noise = g.node("ShaderNodeTexNoise", -3210, uv.outputs[0])
    noise.inputs["Scale"].default_value = 410
    noise.inputs["Detail"].default_value = 2
    height = g.calc("MULTIPLY_ADD", -2080, noise.outputs["Fac"], 0.95, shape)
    bump = g.node("ShaderNodeBump", -1860)
    bump.inputs["Distance"].default_value = 0.000012
    bump.inputs["Strength"].default_value = 0.22
    g.tree.links.new(height, bump.inputs["Height"])
    g.y = 0
    rgb = silk_response(g.tree, model, axis, bump.outputs["Normal"], "Pattern")
    # Tint is an explicit art-direction control. The neural group returns unmodified f.
    dye = g.vec("MULTIPLY", 245, rgb, (0.173, 0.092, 0.152))
    colour = g.vec("ADD", 450, dye, (0.013, 0.0021, 0.014))
    g.y = -290
    gain = g.calc("MULTIPLY_ADD", 245, shape, -0.048, 0.96)
    g.y = 0
    shade = g.vec("SCALE", 670, colour, gain)
    bsdf = g.node("ShaderNodeBsdfDiffuse", 890, shade)
    bsdf.inputs["Roughness"].default_value = 0
    g.tree.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    output(g, bsdf.outputs[0])
    m["model_sha256"] = job["model_sha256"]
    m["axis"] = list(axis)
    return m


def trim_material():
    m, g = material("Couching · champagne metal film")
    n = g.node("ShaderNodeBsdfPrincipled", 920)
    n.inputs["Base Color"].default_value = (0.86, 0.46, 0.13, 1)
    n.inputs["Metallic"].default_value = 0.83
    n.inputs["Roughness"].default_value = 0.32
    output(g, n.outputs[0])
    return m


def ornaments(sim, extent, span):
    # Curve paths in pattern space, pinned to the same moving triangle domain.
    rng = np.random.default_rng(729)
    paths = []
    widths = []

    def base(x):
        return 378 - 0.09 * (x - 512) + 58 * np.sin(x / 172)

    def path(x, y, dz, r):
        paths.append(
            np.column_stack(
                ((x - 512) * span / 1024, (270 - y) * span / 1024, np.broadcast_to(dz, len(x)))
            )
        )
        widths.extend([r] * len(x))

    for dy in (0, 6, 54):
        x = np.linspace(-90, 1115, 4500)
        for k in (0, np.pi):
            phase = x * 1.43 + k
            path(
                x,
                base(x) + dy + 0.66 * np.sin(phase),
                0.000096 + 0.000043 * np.cos(phase),
                0.000048,
            )
    for i in range(-11, 158):
        t = np.linspace(0, 1, 11)
        x = i * 7 + 4.6 * t
        path(x, base(x) + 61, 0.000035 + 0.000065 * np.sin(np.pi * t), 0.000043)
    for i in range(-2, 25):
        start = i * 46
        for s in np.linspace(0.015, 0.985, 30):
            t = np.linspace(-1, 1, 10)
            u = start + 39 * s + 2.5 * t * np.sin(np.pi * s) + rng.normal(0, 0.13)
            ht = (13 + rng.normal(0, 0.35)) * np.sin(np.pi * s) ** 0.76
            y = base(u) + 37 - 16 * s + t * ht
            path(u, y, 0.000035 + (0.00012 + 0.000051 * np.sin(np.pi * s)) * (1 - t * t), 0.000046)
        for a in (1, -1):
            t = np.linspace(0, 1, 30)
            x = start + 39 * t + a * 2.5 * np.sin(np.pi * t)
            path(x, base(x) + 37 - 16 * t + a * 13 * np.sin(np.pi * t) ** 0.76, 0.00010, 0.000038)
    p = np.concatenate(paths)
    uv = p[:, :2] / extent + 0.5
    curves = bpy.data.hair_curves.new("Gold leaf · satin stitches")
    curves.add_curves([len(row) for row in paths])
    curves.position_data.foreach_set("vector", np.ascontiguousarray(p, np.float32).ravel())
    rest_attrs(curves, uv, p[:, 2])
    write_attribute(curves, "radius", np.asarray(widths))
    curves.materials.append(trim_material())
    obj = object_for(curves.name, curves)
    bind(obj, attachment(sim, "Embroidery attachment"))
    return obj


def hair(scene, data):
    m, g = material("Chestnut · physical hair")
    n = g.node("ShaderNodeBsdfHairPrincipled", 900)
    n.model = "CHIANG"
    n.parametrization = "MELANIN"
    n.inputs["Melanin Redness"].default_value = 0.71
    n.inputs["Roughness"].default_value = 0.235
    n.inputs["Radial Roughness"].default_value = 0.36
    pigment = g.node("ShaderNodeAttribute", 0)
    pigment.attribute_name = "pigment"
    g.tree.links.new(pigment.outputs["Fac"], n.inputs["Melanin"])
    output(g, n.outputs[0])
    h = data["hair"]
    count, points = h.shape[1:3]
    curves = bpy.data.hair_curves.new("Chestnut · dynamic strands")
    curves.add_curves([points] * count)
    curves.position_data.foreach_set("vector", h[0].ravel())
    write_attribute(curves, "radius", data["radius"])
    write_attribute(curves, "pigment", data["pigment"], domain="CURVE")
    write_attribute(curves, "strand_id", np.arange(count), "INT", "CURVE")
    curves.materials.append(m)
    obj = object_for(curves.name, curves)
    animate(scene, obj, h - h[0])
    return obj


def build(root, source, out):
    job = json.loads((source / "contact.json").read_bytes())
    fit = root / "fit/network.json"
    if job["stage_sha256"] != digest(source / "stage.npz") or digest(fit) != job["model_sha256"]:
        raise ValueError("changed solver input")
    data = dict(np.load(source / "stage.npz", allow_pickle=False))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    configure_cycles(scene)
    scene.cycles_curves.shape = "THICK"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.world = bpy.data.worlds.new("Cool studio")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.53, 0.61, 0.88, 1)
    bg.inputs["Strength"].default_value = 0.34
    scene.render.resolution_x = 2048
    scene.render.resolution_y = 1080
    scene.render.resolution_percentage = 100
    scene.frame_start = 1
    scene.frame_end = len(job["frames"])
    scene.render.fps = job["fps"]
    scene["technical_study"] = True
    scene["contact_sha256"] = digest(source / "contact.json")
    scene["art_sha256"] = digest(root / "key.png")
    scene["board_sha256"] = digest(root / "board.lock.json")
    scene["intent"] = "Follow loose tips as they catch the light over the embroidered leaf."
    scene["cues"] = [1, 21, 48]
    x, y = data["x"], data["y"]
    extent = np.array([np.ptp(x), np.ptp(y)])
    uv = np.stack((x, y), axis=-1) / extent + 0.5
    key = Vector((-0.64, 0.47, 1.0)).normalized()
    for label in ("body", "cloth"):
        h = data[label].copy()
        if label == "cloth":
            h += job["thickness_m"] / 2
        obj = mesh(
            label, np.stack([x, y, h[0]], axis=-1), uv, triangles=True, visible=label == "cloth"
        )
        offsets = np.zeros((*h.shape, 3), np.float32)
        offsets[..., 2] = h - h[0]
        animate(scene, obj, offsets)
    obj.data.materials.append(silk(json.loads(fit.read_bytes()), tuple(key), job, extent))
    ornaments(obj, extent, job["span_m"])
    hair_obj = hair(scene, data)
    bpy.ops.object.camera_add(location=(0, -0.013, 0.128))
    cam = scene.camera = bpy.context.object
    cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.type = "ORTHO"
    cam.data.clip_start = 0.001
    cam.data.ortho_scale = job["span_m"]
    key_data = bpy.data.lights.new("North window", "SUN")
    key_data.energy = 6.4
    key_data.angle = math.radians(11)
    key_data.color = (1.0, 0.81, 0.63)
    lamp = object_for(key_data.name, key_data)
    lamp.location = key * 0.16
    lamp.rotation_euler = (-key).to_track_quat("-Z", "Y").to_euler()
    light = bpy.data.lights.new("Amber reflection", "AREA")
    light.shape = "RECTANGLE"
    light.size = 0.048
    light.size_y = 0.012
    light.energy = 0.024
    light.color = (1, 0.79, 0.55)
    rim = object_for(light.name, light)
    rim.location = (0.052, 0.028, 0.020)
    rim.rotation_euler = (-rim.location).to_track_quat("-Z", "Y").to_euler()
    scene.cycles.samples = 32
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.012
    scene.cycles.adaptive_min_samples = 8
    scene.cycles.max_bounces = 7
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 5
    scene.cycles.transmission_bounces = 6
    scene.cycles.seed = 796
    scene.cycles.use_animated_seed = False
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.sample_clamp_indirect = 4
    scene.render.film_transparent = False
    scene.render.use_persistent_data = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.frame_set(1)
    name = hair_obj.name
    path = out / "study.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    samples = []
    for f in range(scene.frame_end):
        scene.frame_set(f + 1)
        graph = bpy.context.evaluated_depsgraph_get()
        got = get_positions(scene.objects[name].evaluated_get(graph).data)
        plate = get_positions(scene.objects["cloth"].evaluated_get(graph).data)
        error = float(abs(got - data["hair"][f].reshape(-1, 3)).max())
        deviation = float(
            abs(plate[:, 2] - data["cloth"][f].ravel() - job["thickness_m"] / 2).max()
        )
        if not max(error, deviation) < 1e-7:
            raise ValueError("contact cache drift after reopen")
        samples.append(dict(frame=f + 1, hair_error_m=error, cloth_error_m=deviation))
    save(
        out / "build.json",
        dict(
            reopened=True,
            frames=samples,
            scene_sha256=digest(path),
            model_sha256=digest(fit),
            board_sha256=scene["board_sha256"],
            technical_study=True,
        ),
    )


def passes(scene, out):
    scene.view_layers[0].cycles.denoising_store_passes = True
    tree = bpy.data.node_groups.new("Matched noisy plate", "CompositorNodeTree")
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    n = tree.nodes.new("CompositorNodeRLayers")
    tree.links.new(n.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs[0])
    f = tree.nodes.new("CompositorNodeOutputFile")
    f.directory = str(out)
    f.file_name = "raw_"
    f.format.media_type = "IMAGE"
    f.format.file_format = "PNG"
    f.format.color_mode = "RGB"
    f.file_output_items.clear()
    f.file_output_items.new("RGBA", "")
    tree.links.new(n.outputs["Noisy Image"], f.inputs[0])
    return f


def render(root, source, out, final):
    path = source / "study.blend"
    pin = digest(path)
    if pin != json.loads((source / "build.json").read_bytes())["scene_sha256"]:
        raise ValueError("study changed")
    if final:
        review = json.loads((source / "review.json").read_bytes())
        if (
            review["scene_sha256"] != pin
            or review["verdict"] != "pass"
            or review["reference_sha256"] != digest(root / "key.png")
            or not review["reviewer"].strip()
            or not review["observations"].strip()
        ):
            raise ValueError("need an independent pass on this revision")
        for f in (1, 21, 48):
            plate = f"clean_{f:04}.png"
            if digest(source / "preview" / plate) != review["stills"][plate]:
                raise ValueError("reviewed plate changed")
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    if scene["board_sha256"] != digest(root / "board.lock.json") or scene["art_sha256"] != digest(
        root / "key.png"
    ):
        raise ValueError("locked reference changed")
    devices = metal(scene)
    raw = passes(scene, out)
    if not final:
        scene.render.resolution_x, scene.render.resolution_y = 1366, 720
        scene.cycles.samples = 18
    run = dict(
        devices=devices,
        version=bpy.app.version_string,
        scene_sha256=pin,
        frames=[],
        width=scene.render.resolution_x,
        height=scene.render.resolution_y,
        fps=scene.render.fps,
        samples=scene.cycles.samples,
        agx=scene.view_settings.view_transform,
        seed=scene.cycles.seed,
    )
    for f in range(1, scene.frame_end + 1) if final else (1, 21, 48):
        scene.frame_set(f)
        file = out / f"clean_{f:04}.png"
        raw.file_name = f"raw_{f:04}"
        scene.render.filepath = str(file)
        start = time.perf_counter()
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError("Cycles render failed")
        elapsed = time.perf_counter() - start
        run["frames"].append(
            dict(
                frame=f,
                seconds=elapsed,
                peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                sha256=digest(file),
                raw_sha256=digest(out / f"raw_{f:04}.png"),
            )
        )
        save(out / "render.json", run)
        print("completed", f, elapsed, flush=True)


if __name__ == "__main__":
    mode, root, source, out = script_args()
    root, source, out = map(lambda x: Path(x).resolve(), (root, source, out))
    check_artwork(root)
    out.mkdir(exist_ok=False)
    if mode == "build":
        build(root, source, out)
    elif mode in {"preview", "final"}:
        render(root, source, out, mode == "final")
    else:
        raise ValueError("unexpected operation")
