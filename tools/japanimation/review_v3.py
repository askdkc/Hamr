"""Reopen continuous takes. Keep pose, legacy, blind and held-out evidence separate."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.backends import save
from astrally.direct.fields import Mesh
from astrally.movie.project import read_json, sha256


def overlap(a, b):
    union = (a | b).sum()
    return None if union == 0 else float((a & b).sum() / union)


def landmark_errors(row, ref):
    # Only compare points with equivalent semantics, never assign a nearest
    # arbitrary vertex to a missing finger, fringe or jaw landmark.
    strokes = {"/".join(k.split("/")[1:]): np.array(v) for k, v in row["curves"].items()}

    def center(name):
        p = strokes[name + "/boundary"]
        return (p.min(axis=0) + p.max(axis=0)) / 2

    found = {}
    for name, suffix in (("left", "_l"), ("right", "_r"), ("visible", "")):
        if "iris" + suffix + "/boundary" in strokes:
            found["eye_" + name + "_center"] = center("iris" + suffix)
    if "hand/boundary" in strokes:
        found["fist_front_center"] = center("hand")
    p = strokes["mouth/guide_mouth"]
    for i, axis in enumerate(("left", "upper", "right", "lower")):
        k = i % 2
        extreme = (np.min if i < 2 else np.max)(p[:, k])
        found["mouth_" + axis] = p[np.abs(p[:, k] - extreme) < 1.5].mean(axis=0)
    return {k: float(np.linalg.norm(v - ref[k])) for k, v in found.items() if k in ref}


def inspect(folder, geometry, shot, rate, baseline, held):
    report = read_json(folder / "report.json")
    parts = report["parts"]
    if (
        report["geometry"] != geometry.meta
        or sha256(folder / "strokes.json") != report["graph_sha256"]
    ):
        raise ValueError("Stage or drawing graph changed")
    graph = read_json(folder / "strokes.json")
    previous = None
    measurements = []
    times = []
    for i, row in enumerate(report["frames"]):
        frame = row["frame"]
        t = row["tick_120"]
        if frame * 120 != rate * t or t != report["frames"][0]["tick_120"] + i * (120 // rate):
            raise ValueError("Presentation timestamp mismatch")
        paths = [
            folder / "frames" / f"frame-{frame:06d}.png",
            folder / "passes" / f"frame-{frame:06d}.npz",
            folder / "appearance" / f"frame-{frame:06d}.npz",
        ]
        for path, key in zip(paths, ["sha256", "passes_sha256", "appearance_sha256"], strict=True):
            if sha256(path) != row[key]:
                raise ValueError(f"Changed frame {frame} or geometry")
        rgba = cv2.imread(str(paths[0]), -1)
        gray = cv2.cvtColor(rgba, cv2.COLOR_BGRA2GRAY)
        with np.load(paths[2]) as data:
            rgb = data["base"].astype(np.int16) + data["shadow"] + data["highlight"] + data["line"]
            if not np.array_equal(rgb, rgba[:, :, 2::-1]) or not np.array_equal(
                data["alpha"], rgba[:, :, 3]
            ):
                raise ValueError("Ink or paint separation lost data")
        with np.load(paths[1]) as data:
            labels = data["art_id"]
            surface = data["surface_id"]
            visible = data["visible"]
            ids = data["part_id"]
            depth = data["depth_m"]
            uv = data["bary_uv"]
            backward = data["backward_px"]
            invalid = data["disocclusion"]
            if (
                int(data["tick_120"]) != t
                or not np.isfinite(data["forward_px"]).all()
                or not np.isfinite(backward).all()
                or not np.isfinite(uv).all()
                or not np.isfinite(data["normal"]).all()
                or not np.isfinite(depth).all()
                or (depth[visible] <= 0).any()
                or not np.array_equal(visible, surface > 0)
                or not np.array_equal(geometry.owner[surface[visible] - 1], ids[visible])
                or uv[visible].min() < -1.0e-4
                or uv[visible].sum(axis=1).max() > 1.0001
            ):
                raise ValueError("Geometry buffer mismatch")
        active = {key for key, index in parts.items() if np.any(labels == index)}
        missing = set(row["material"]) - active
        metric = dict(
            frame=frame,
            tick=t,
            missing=sorted(missing),
            unexpected=sorted(active - set(row["material"])),
            approved_tick=row["approved_tick"],
            min_area2=row["minimum_area2"],
            stroke_error_px=row["errors_px"],
            geometry_visible=int(visible.sum()),
            newly_visible=int(invalid.sum()),
            visible_art=sorted(active),
            component_iou={},
            hair_ids=sorted(n for n in active if n.startswith(("hair", "curl", "tail", "fringe"))),
        )
        if t == held["tick"]:
            metric["unapproved_landmark_error_px"] = landmark_errors(row, held["landmarks"])
        if previous is not None:
            prior, old, material, prior_ids = previous
            y, x = np.nonzero(visible & ~invalid)
            pos = np.stack([x, y], axis=1).astype(np.float32) + backward[y, x]
            predicted = cv2.remap(
                prior,
                (np.indices(gray.shape, np.float32)[::-1].transpose(1, 2, 0) + backward),
                None,
                cv2.INTER_LINEAR,
            )
            error = cv2.absdiff(gray, predicted)
            valid = visible & ~invalid & (labels > 0)
            metric.update(
                coverage=float(valid.sum() / max(1, (labels > 0).sum())),
                motion_compensated_mae=float(error[valid].mean()) if valid.any() else None,
                changed_components=[n for n, v in row["material"].items() if material.get(n) != v],
                delta_rgb=float(abs(rgba.astype(float) - old).mean()),
            )
            if len(pos):
                xy = np.rint(pos).astype(int)
                prior_labels = prior_ids[
                    xy[:, 1].clip(0, gray.shape[0] - 1), xy[:, 0].clip(0, gray.shape[1] - 1)
                ]
                for name, index in parts.items():
                    metric["component_iou"][name] = overlap(
                        labels[y, x] == index, prior_labels == index
                    )
        if t % 5 == 0:
            ideal = baseline / "takes" / shot / "frames" / f"frame-{t // 5:06d}.png"
            source = cv2.imread(str(ideal), -1)
            metric["reference_mask_iou"] = overlap(rgba[:, :, 3] > 127, source[:, :, 3] > 127)
            if row["approved_tick"]:
                active_px = source[:, :, 3] > 0
                if not np.array_equal(source[:, :, 3], rgba[:, :, 3]) or not np.array_equal(
                    source[active_px], rgba[active_px]
                ):
                    raise ValueError("Changed approved drawing")
        previous = gray, rgba, row["material"], labels
        measurements.append(metric)
        times.append(
            [row[k] for k in ["curve_s", "deform_s", "fields_s", "raster_s", "serialization_s"]]
        )
    if len(measurements) != rate // 2:
        raise ValueError("Incomplete regression interval")
    return dict(
        frames=measurements,
        mean_ms=dict(
            zip(
                ["curve", "deform", "fields", "raster", "storage"],
                (np.mean(times, axis=0) * 1000).tolist(),
                strict=True,
            )
        ),
        elapsed_s=report["elapsed_s"],
        surface_sha256=geometry.meta["hashes"]["poses.npy"],
        graph_curves=len(graph["curves"]),
    )


def stress(geometry, folder):
    """All samples including orientations between the eight fitted guides."""
    m = geometry
    contacts = json.loads((folder / "contacts.json").read_text())
    samples = []
    prior = None
    for t in range(m.start, m.stop):
        p = m.at(t).astype(float)
        p[:, :2] /= m.meta["pixels_per_metre"]
        edges = np.diff(p[m.faces], axis=1)
        normals = np.cross(edges[:, 0], edges[:, 1])
        length = np.linalg.norm(normals, axis=1)
        dots = None if prior is None else np.einsum("ij,ij->i", normals, prior)
        measures = dict(
            tick=t,
            degenerate=int((length < 1e-12).sum()),
            normal_reversals=0 if dots is None else int((dots < 0).sum()),
            max_penetration_m=max(s[t - m.start]["max_after_m"] for s in contacts),
            distinct_digits=sum(
                n.split(".")[0] in {"index", "middle", "ring", "little", "thumb"} for n in m.parts
            ),
        )
        if m.meta["shot"] == "orbit":
            measures["angle"] = t * 6
            measures["intermediate"] = t * 6 % 45 != 0
        samples.append(measures)
        prior = normals
    return samples


def main(args):
    held = read_json(args.holdout / "manifest.json")
    result = dict(approval="pending", tests={}, geometry={})
    for ref in held["references"]:
        shot = ref["shot"]
        folder = args.geometry / shot
        mesh = Mesh(folder)
        for kind in ["landmarks", "drawing"]:
            if sha256(args.holdout / ref[kind]["path"]) != ref[kind]["sha256"]:
                raise ValueError("Changed hold-out file")
        pose = read_json(args.holdout / ref["landmarks"]["path"])
        result["geometry"][shot] = stress(mesh, folder)
        hashes = []
        for rate in [60, 120]:
            take = args.takes / f"v3{rate}-{shot}"
            hashes.append([r["sha256"] for r in read_json(take / "report.json")["frames"]])
            metrics = inspect(take, mesh, shot, rate, args.original, pose)
            result["tests"][shot + str(rate)] = metrics
            print(shot, rate, len(metrics["frames"]), metrics["elapsed_s"], flush=True)
        if hashes[0] != hashes[1][::2]:
            raise ValueError("Different pigment at shared times")
    for actor in ["nagi", "ritsu", "akari"]:
        folder = args.geometry / actor
        result["geometry"][actor] = stress(Mesh(folder), folder)
    save(args.out, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ["original", "geometry", "takes", "holdout", "out"]:
        parser.add_argument(name, type=Path)
    main(parser.parse_args())
