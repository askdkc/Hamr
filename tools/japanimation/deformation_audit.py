"""Read-only Blender audit of evaluated triangles against camera and skin rotations."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def rotation(matrix):
    left, _, right = np.linalg.svd(matrix)
    left[:, :, 2] *= np.linalg.det(left @ right)[:, None]
    return left @ right


def skin(scene, meta, rig, faces):
    bones = [bone for bone in rig.pose.bones if bone.bone.use_deform]
    names = {b.name: i for i, b in enumerate(bones)}
    vertices = []
    counts = []
    for name in meta["parts"]:
        obj = scene.objects[name]
        weights = np.zeros((len(obj.data.vertices), len(bones)))
        for v in obj.data.vertices:
            for g in v.groups:
                label = obj.vertex_groups[g.group].name
                if label in names:
                    weights[v.index, names[label]] = g.weight
        weights /= np.maximum(1e-12, weights.sum(axis=1, keepdims=True))
        counts.append(len(weights))
        vertices.append(weights)
    weights = np.vstack(vertices)[faces].mean(axis=1)
    # Compress repeated skin mixtures, keeping a separate camera-only fallback.
    unique, index = np.unique(weights, axis=0, return_inverse=True)
    return bones, unique, index.ravel(), counts


def matrices(scene, rig, bones, weights):
    view = np.diag([1.0, -1.0, -1.0]) @ np.array(scene.camera.matrix_world.inverted())[:3, :3]
    skeleton = np.array(rig.matrix_world)[:3, :3]
    transforms = np.array(
        [skeleton @ np.array(b.matrix @ b.bone.matrix_local.inverted())[:3, :3] for b in bones]
    )
    blend = (weights @ transforms.reshape(len(bones), 9)).reshape(-1, 3, 3)
    blend[weights.sum(axis=1) == 0] = np.eye(3)
    return rotation(view @ blend)


def audit(root, copy):
    meta = json.loads((root / "geometry.json").read_text())
    for file in (
        "animation.blend",
        "sleeve.L.mdd",
        "sleeve.R.mdd",
        "poses.npy",
        "topology.npz",
        "contacts.json",
    ):
        path = (copy if file.endswith((".blend", ".mdd")) else root) / file
        if hashlib.sha256(path.read_bytes()).hexdigest() != meta["hashes"][file]:
            raise ValueError(f"Changed input {path}")
    bpy.ops.wm.open_mainfile(
        filepath=str(copy / "animation.blend"), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    rig = scene.objects[meta["character"] + ".skeleton"]
    with np.load(root / "topology.npz") as topo:
        faces, owner = topo["faces"], topo["owner"]
    samples = np.load(root / "poses.npy", mmap_mode="r")
    bones, w, idx, counts = skin(scene, meta, rig, faces)
    if sum(counts) != samples.shape[1]:
        raise ValueError("Topology changed")
    rows = []
    issues = []
    previous = None
    fallback = w.sum(axis=1)[idx] == 0
    contacts = json.loads((root / "contacts.json").read_text())
    polys = faces.tolist()
    for i, pose in enumerate(samples):
        t = meta["start"] + i
        scene.frame_set(t)
        rot = matrices(scene, rig, bones, w)
        p = pose.astype(float)
        p[:, :2] /= meta["pixels_per_metre"]
        tri = p[faces]
        edge = np.roll(tri, -1, axis=1) - tri
        lengths = np.linalg.norm(edge, axis=2)
        n = np.cross(edge[:, 0], edge[:, 1])
        area = np.linalg.norm(n, axis=1)
        n /= np.maximum(area, 1.0e-12)[:, None]
        tree = BVHTree.FromPolygons(p.tolist(), polys, all_triangles=True)
        crossings = sum(a < b and set(polys[a]).isdisjoint(polys[b]) for a, b in tree.overlap(tree))
        row = dict(
            tick=t,
            degenerate=int((area < 1e-12).sum()),
            nonadjacent_overlap_pairs=crossings,
            sleeve_contact_m=max(x[i]["max_after_m"] for x in contacts),
        )
        if previous is not None:
            last, old, prior, old_area, old_lengths = previous
            expected = np.einsum("ijk,ik->ij", (rot @ last.transpose(0, 2, 1))[idx], old)
            raw = np.einsum("ij,ij->i", n, old)
            residual = np.einsum("ij,ij->i", n, expected)
            ratio = area / np.maximum(old_area, 1e-12)
            strain = np.max(abs(lengths / np.maximum(old_lengths, 1.0e-12) - 1), axis=1)
            row.update(
                raw=int((raw < 0).sum()),
                residual=int((residual < 0).sum()),
                max_strain=float(strain.max()),
                area_range=[float(ratio.min()), float(ratio.max())],
            )
            for k in np.flatnonzero((raw < 0) | (residual < 0)):
                gradient = edge[k, :2].T @ np.linalg.pinv(prior[k, :2].T)
                issues.append(
                    dict(
                        tick=t,
                        face=int(k),
                        part=meta["parts"][owner[k] - 1],
                        raw=bool(raw[k] < 0),
                        residual=bool(residual[k] < 0),
                        camera_only=bool(fallback[k]),
                        residual_deg=float(np.degrees(np.arccos(np.clip(residual[k], -1, 1)))),
                        area_ratio=float(ratio[k]),
                        strain=float(strain[k]),
                        stretches=np.linalg.svd(gradient, compute_uv=False)[:2].tolist(),
                    )
                )
        previous = rot, n, edge, area, lengths
        rows.append(row)
    return dict(
        hash=meta["hashes"]["animation.blend"],
        samples=len(faces) * (len(samples) - 1),
        camera_only_faces=int(fallback.sum()),
        rows=rows,
        issues=issues,
        counts={
            key: dict(Counter(v["part"] for v in issues if v[key])) for key in ("raw", "residual")
        },
    )


if __name__ == "__main__":
    root, copies, out = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    results = {}
    for name in ("akari", "nagi", "ritsu"):
        results[name] = audit(root / name, copies / name)
        print(name, results[name]["counts"], flush=True)
    with out.open("x") as file:
        json.dump(results, file, indent=2, allow_nan=False)
