"""Pin approved shot pigment onto the existing animated facial surface in bind space."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(folder, original, preview):
    meta = json.loads((folder / "geometry.json").read_text())
    shot = meta["shot"]
    start = {"action": 1200, "line": 2400, "run": 2880}[shot]
    guide = original / "cels" / shot / "character.json"
    ref = next(
        k
        for k in json.loads(guide.read_text())["ideals"]
        if k["frame"] == {"action": 240, "line": 477, "run": 576}[shot]
    )
    source = guide.parent / ref["path"]
    if (
        digest(source) != ref["sha256"]
        or digest(folder / "animation.blend") != meta["hashes"]["animation.blend"]
    ):
        raise ValueError("Changed original")
    bpy.ops.wm.open_mainfile(
        filepath=str(folder / "animation.blend"), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    scene.frame_set(ref["frame"] * 5)
    image = bpy.data.images.load(str(source))
    image.pack()
    image.alpha_mode = "STRAIGHT"
    deps = bpy.context.evaluated_depsgraph_get()
    cam = scene.camera
    matrix = np.array(cam.matrix_world.inverted())
    surface = bpy.data.materials.new("Drawing." + shot)
    surface.use_nodes = True
    tree = surface.node_tree
    tree.nodes.clear()
    add = tree.nodes.new
    link = tree.links.new
    texture = add("ShaderNodeTexImage")
    texture.image = image
    texture.extension = "EXTEND"
    uv = add("ShaderNodeUVMap")
    uv.uv_map = "Shot"
    link(uv.outputs[0], texture.inputs[0])
    out = add("ShaderNodeOutputMaterial")
    ink = add("ShaderNodeEmission")
    mix = add("ShaderNodeMixRGB")
    mix.inputs[1].default_value = (
        (0.16, 0.054, 0.024, 1.0) if shot == "run" else (0.045, 0.035, 0.043, 1.0)
    )
    link(texture.outputs[1], mix.inputs[0])
    link(texture.outputs[0], mix.inputs[2])
    link(mix.outputs[0], ink.inputs[0])
    link(ink.outputs[0], out.inputs[0])
    # Preserve the neckline on the actual throat and collar polygons.
    names = ["hair", "head", "tail0", "tail1", "tail2", "neck", "torso"]
    if shot != "run":
        names += ["sleeve.L", "sleeve.R"]
    for n in names:
        obj = bpy.data.objects.get(n)
        if obj is None:
            continue
        evaluated = obj.evaluated_get(deps)
        coords = np.array([v.co[:] for v in evaluated.data.vertices])
        mx = matrix @ np.array(evaluated.matrix_world)
        xy = (coords @ mx[:2, :3].T + mx[:2, 3]) * [
            832 / cam.data.ortho_scale,
            -832 / cam.data.ortho_scale,
        ] + 416
        # Manual shot registration on the rest mesh, fixed through all poses.
        factor, origin, target = {
            "action": ([1.075, 1.045], [380, 383], [391, 346]),
            "line": ([1.04, 1.09], [504, 385], [553, 461]),
            "run": ([1.02, 1.00], [566, 312], [606, 285]),
        }[shot]
        if shot == "action":
            factor, origin, target = [0.98, 0.94], [380, 383], [390, 366]
        if shot == "line":
            factor, origin, target = [0.99, 0.99], [504, 385], [530, 451]
        if shot == "run":
            factor, origin, target = [1.0, 0.88], [566, 312], [585, 283]
            if n.startswith("tail"):
                factor, origin, target = [1.25, 0.86], [300, 250], [201, 198]
            if n in ("neck", "torso"):
                factor, origin, target = [0.84, 0.83], [504, 446], [438, 405]
        if n in ("torso", "sleeve.L", "sleeve.R") and shot != "run":
            factor, origin, target = [0.80, 0.65], [416, 660], [418, 668]
        xy = (xy - origin) * factor + target
        data = obj.data
        layer = data.uv_layers[0]
        layer.name = "Shot"
        values = xy[[loop.vertex_index for loop in data.loops]] / [832, -832] + [0, 1]
        layer.data.foreach_set("uv", values.astype(np.float32).ravel())
        if n in ("torso", "neck", "sleeve.L", "sleeve.R"):
            cloth = surface.copy()
            inner = next(node for node in cloth.node_tree.nodes if node.type == "MIX_RGB")
            inner.inputs[1].default_value = (
                (0.74, 0.32, 0.12, 1) if shot == "run" else (0.22, 0.33, 0.51, 1)
            )
            data.materials[0] = cloth
        else:
            data.materials[0] = surface
    scene["approved_pigment_sha256"] = ref["sha256"]
    scene.frame_set(start)
    path = folder / ("look-two.blend" if preview else "shot.blend")
    if path.exists():
        raise FileExistsError(path)
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    positions = np.load(folder / "poses.npy", mmap_mode="r")
    frames = [start + 15] if preview else range(start, start + 60)
    for t in frames:
        scene.frame_set(t)
        deps = bpy.context.evaluated_depsgraph_get()
        cam = scene.camera
        view = np.array(cam.matrix_world.inverted())
        vertices = []
        for name in meta["parts"]:
            obj = bpy.data.objects[name].evaluated_get(deps)
            raw = np.empty(len(obj.data.vertices) * 3, np.float32)
            obj.data.vertices.foreach_get("co", raw)
            transform = np.array(obj.matrix_world)
            vertices.append(raw.reshape(-1, 3) @ transform[:3, :3].T + transform[:3, 3])
        projected = (np.vstack(vertices) @ view[:3, :3].T + view[:3, 3]) * [
            832 / cam.data.ortho_scale,
            -832 / cam.data.ortho_scale,
            -1,
        ]
        projected[:, :2] += 416
        if not np.allclose(projected, positions[t - meta["start"]], rtol=0, atol=0.0002):
            raise ValueError("Appearance revision changed motion")
        scene.render.filepath = str(folder / ("preview2" if preview else "shot") / f"{t:06}.png")
        bpy.ops.render.render(write_still=True)
    if not preview:
        (folder / "look.json").write_text(
            json.dumps(
                dict(
                    model=digest(path),
                    source=ref,
                    geometry_sha256=digest(folder / "geometry.json"),
                    review="pending",
                )
            )
        )


if __name__ == "__main__":
    root, art, mode = sys.argv[sys.argv.index("--") + 1 :]
    main(Path(root).resolve(), Path(art).resolve(), mode == "preview")
