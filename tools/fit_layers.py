"""Opt-in neutral body + wardrobe proxy diagnostic for one locked, upright actor.

Run with LOCK CAMERAS NEW_DIR. Requires a matching go.json and pinned quality
plan. All directional and detail cameras use the same dressed world mesh.
The body study removes only the independent clothing component. This is a
visual hull and color estimate. It cannot establish anatomy or cloth clearance.
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from astrally.harness.runner import Go, _mesh
from astrally.movie.project import fingerprint, read_json, sha256
from astrally.production import fit, preflight, quality, reconstruct, turnaround, volume
from astrally.production.board import TURNAROUND, TurnaroundBoard, checked, write_once
from astrally.production.overlay import _still


def inputs(lock, cameras):
    state = checked(lock)
    board = state.board
    go = Go.model_validate(read_json(lock.with_name("go.json")))
    if go.user.strip().casefold() == "astra":
        raise ValueError("Astra cannot grant user approval")
    if go.board_sha256 != state.digest:
        raise ValueError("GO belongs to a different board")
    if not isinstance(board, TurnaroundBoard) or len(board.cast) != 1 or not board.quality:
        raise ValueError("Expected one actor on a locked v3 board with a quality plan")
    actor, sheets = next(iter(board.cast.items()))
    plan_file = board.quality.resolve(lock.parent)
    plan = quality.Plan.model_validate(read_json(plan_file))
    if plan.cameras_sha256 != sha256(cameras):
        raise ValueError("Expected the unmodified registered cameras")
    setup = reconstruct.Setup.model_validate(read_json(cameras))
    panels = reconstruct._validate(board, setup)
    subject = setup.subjects[actor]
    views = subject.views
    directions = [getattr(sheets, d) for d in TURNAROUND]
    if views[sheets.front] != views[sheets.body_base]:
        raise ValueError("Body study and dressed front require identical cameras")
    if set(views) != set(sheets.model_dump().values()) or subject.seed:
        raise ValueError("Expected exact cast camera coverage without a seed")
    for key, view in views.items():
        if (
            view.elevation
            or view.background
            or view.crop != (key not in directions + [sheets.body_base])
        ):
            raise ValueError("Expected upright alpha plates and registered detail crops")
    art = {k: _still(panels[k].image.resolve(lock.parent)) for k in views}
    if art[sheets.front].size != art[sheets.body_base].size:
        raise ValueError("Base and dressed front require equal dimensions")
    masks = {k: volume.foreground(views[k], art[k]) for k in directions + [sheets.body_base]}
    exposed = {
        k: quality.read_mask(plan.panels[k].body, plan_file.parent, art[k].size) for k in directions
    }
    return state, actor, sheets, subject, directions, art, masks, exposed


def erode(field):
    """Conservative inner boundary for a removable one-cell shell."""
    core = field.copy()
    for axis in range(3):
        core = np.minimum(core, np.minimum(np.roll(core, 1, axis), np.roll(core, -1, axis)))
    return core


def resolve_diagonals(field):
    """Fill edge-only contacts to avoid four incident faces on one surface-net edge."""
    for _ in range(12):
        count = 0
        for axis in range(3):
            plane = np.moveaxis(field, axis, 0)
            a, b, c, d = (
                plane[:, i : plane.shape[1] - 1 + i, j : plane.shape[2] - 1 + j]
                for i, j in ((0, 0), (0, 1), (1, 0), (1, 1))
            )
            inside = a >= 0.5
            ambiguous = (inside == (d >= 0.5)) & ((b >= 0.5) == (c >= 0.5)) & ((b >= 0.5) != inside)
            count += int(ambiguous.sum())
            for part in (a, b, c, d):
                part[ambiguous] = 1.0
        if not count:
            break


def topology(mesh):
    edges = Counter(tuple(sorted((f[i - 1], v))) for f in mesh["faces"] for i, v in enumerate(f))
    return dict(
        vertices=len(mesh["vertices"]),
        faces=len(mesh["faces"]),
        edges_without_two_faces=sum(n != 2 for n in edges.values()),
    )


def opposed_landmarks(plan, views, art):
    """Upper bound on the weakest point score from opposing orthographic views."""
    results = []
    for a, b in combinations(plan.panels, 2):
        va, vb = views[a], views[b]
        if (
            va.target != vb.target
            or va.width != vb.width
            or art[a].size != art[b].size
            or not np.allclose(va.axes(), vb.axes() * [[-1], [1]], atol=1e-12, rtol=0)
        ):
            continue
        for group in ("face", "accessories"):
            x, y = [getattr(plan.panels[k], group) for k in (a, b)]
            if not isinstance(x, quality.Landmarks) or not isinstance(y, quality.Landmarks):
                continue
            length = sum(float(np.linalg.norm(np.subtract(*g.baseline))) for g in (x, y))
            for key in sorted(x.points.keys() & y.points.keys()):
                u, v = y.points[key]
                mirrored = [art[b].width - u, v]
                distance = float(np.linalg.norm(np.subtract(x.points[key], mirrored)))
                bound = max(0.0, 1 - distance / length)
                results.append(
                    dict(
                        group=group,
                        landmark=key,
                        panels=[a, b],
                        first=x.points[key],
                        second=y.points[key],
                        width=art[b].width,
                        mirrored_second=mirrored,
                        distance_px=distance,
                        allowed_px=length * (1 - quality.POINT_TARGET),
                        upper_bound=bound,
                        conflict=bound + 1e-12 < quality.POINT_TARGET,
                    )
                )
    return results


def construct(subject, directions, base, masks, exposed, resolution):
    """Intersect orthographic cones in horizontal slices at a common spacing."""
    step = subject.span / resolution
    origin = np.array(subject.center) - subject.span / 2 - step / 2
    n = resolution + 2
    # Crop empty XY margins using all dressed views.
    xy = np.mgrid[1 : n - 1, 1 : n - 1].reshape(2, -1).T
    points = np.column_stack((origin[:2] + step * xy, np.zeros(len(xy))))
    columns, rows = {}, {}
    z = np.zeros((resolution, 3))
    z[:, 2] = origin[2] + step * np.arange(1, n - 1)
    for key, mask in masks.items():
        view = subject.views[key]
        columns[key] = np.floor(view.project(points, mask.shape[::-1])[:, 0]).astype(int)
        rows[key] = np.floor(view.project(z, mask.shape[::-1])[:, 1]).astype(int)
    # A fitted plate has gaps between limbs. Do not use it to prune dressed space.
    active = np.ones(len(points), bool)
    for key in directions:
        active &= np.isin(columns[key], np.where(masks[key].max(axis=0) > 0)[0])
    if not active.any():
        raise ValueError("No common working volume")
    lo, hi = xy[active].min(axis=0), xy[active].max(axis=0)
    shape = (*tuple(hi - lo + 3), n)
    coords = (xy[active] - lo + 1).T
    grid_origin = origin + step * np.r_[lo - 1, 0]
    shell = np.zeros(shape, np.float32)
    body = np.zeros_like(shell)
    skin = np.zeros(shape, bool)
    for key in columns:
        columns[key] = columns[key][active]
    for index in range(resolution):
        if any(not 0 <= rows[k][index] < m.shape[0] for k, m in masks.items()):
            continue
        idx = (*coords, index + 1)
        hull = np.ones(len(coords[0]), np.float32)
        votes = np.zeros(len(hull), int)
        for key in directions:
            sample = rows[key][index], columns[key]
            np.minimum(hull, masks[key][sample], out=hull)
            votes += exposed[key][sample] >= 128
        shell[idx] = hull
        skin[idx] = votes > len(directions) // 2
        body[idx] = np.minimum(hull, masks[base][rows[base][index], columns[base]])
    resolve_diagonals(shell)
    core = erode(shell)
    # Keep exposed hands and head. Else use the fitted plate inside the garment.
    body = np.where(skin, shell, np.minimum(body, core))
    clothes = np.where(skin, 0.0, np.minimum(shell, 1 - core))
    resolve_diagonals(body)
    resolve_diagonals(clothes)
    return [volume._surface(field, grid_origin, step) for field in (body, clothes)]


def combine(body, costume):
    offset = len(body["vertices"])
    return dict(
        version=body["version"],
        vertices=body["vertices"] + costume["vertices"],
        faces=body["faces"] + [[i + offset for i in face] for face in costume["faces"]],
    )


def undress(mesh, split):
    """Select the body vertex range without moving or repainting any vertex."""
    n, m = split
    if (
        not 0 < n < len(mesh["vertices"])
        or not 0 < m < len(mesh["faces"])
        or any(max(f) >= n for f in mesh["faces"][:m])
        or any(min(f) < n for f in mesh["faces"][m:])
    ):
        raise ValueError("The wardrobe must be a separate component")
    return dict(
        version=mesh["version"],
        vertices=mesh["vertices"][:n],
        faces=mesh["faces"][:m],
        colors_srgb=mesh["colors_srgb"][:n],
    )


def refine(mesh, views, art, rounds):
    """Split shared visible portrait quads, including edges on adjacent polygons."""
    vertices = np.asarray(mesh["vertices"])
    faces = mesh["faces"]
    portrait = np.zeros(len(vertices), bool)
    for key, view in views.items():
        if view.crop:
            w, h = art[key].size
            _, ids, _ = volume._visible(mesh, view, (256, round(256 * h / w)))
            portrait[ids.ravel()] = True
    for _ in range(rounds):
        selected = [i for i, f in enumerate(faces) if len(f) == 4 and all(portrait[f])]
        if not selected:
            break
        quads = np.array([faces[i] for i in selected])
        edges = np.sort(np.stack((quads, np.roll(quads, -1, axis=1)), axis=2), axis=2)
        unique, inverse = np.unique(edges.reshape(-1, 2), axis=0, return_inverse=True)
        midpoints = inverse.reshape(-1, 4) + len(vertices)
        edge_map = {tuple(e): i + len(vertices) for i, e in enumerate(unique)}
        centers = np.arange(len(quads)) + len(vertices) + len(unique)
        vertex_count = len(vertices) + len(unique) + len(quads)
        if vertex_count > 100000:
            raise ValueError("Portrait refinement exceeds mesh budget")
        vertices = np.vstack(
            (vertices, vertices[unique].mean(axis=1), vertices[quads].mean(axis=1))
        )
        portrait = np.r_[portrait, np.ones(len(unique) + len(quads), bool)]
        new_faces, seams = [], []
        previous = set(selected)
        for i, face in enumerate(faces):
            if i in previous:
                continue
            polygon = []
            for j, x in enumerate(face):
                edge = tuple(sorted((face[j - 1], x)))
                if edge in edge_map:
                    polygon.append(edge_map[edge])
                polygon.append(x)
            if len(polygon) == len(face):
                new_faces.append(polygon)
            else:
                center = len(vertices) + len(seams)
                seams.append(vertices[face].mean(axis=0))
                new_faces.extend([[polygon[i - 1], x, center] for i, x in enumerate(polygon)])
        if seams:
            vertices = np.vstack((vertices, seams))
            portrait = np.r_[portrait, np.zeros(len(seams), bool)]
        for j in range(4):
            new_faces.extend(
                np.column_stack(
                    (quads[:, j], midpoints[:, j], centers, midpoints[:, j - 1])
                ).tolist()
            )
        faces = new_faces
    return dict(mesh, vertices=vertices.tolist(), faces=faces)


def facial_targets(plan, views, art):
    """Triangulate shared landmarks and report residuals against every annotation."""
    measurements = {}
    for key, ref in plan.panels.items():
        if isinstance(ref.face, quality.Landmarks):
            for label, xy in ref.face.points.items():
                measurements.setdefault(label, {})[key] = xy
    targets = {}
    for label, observations in measurements.items():
        matrices, offsets = [], []
        for key, xy in observations.items():
            view = views[key]
            size = art[key].size
            matrices.extend(view.axes() * size[0] / view.width)
            offsets.extend(np.array(xy) - view.project(np.zeros(3), size))
        position, _, rank, _ = np.linalg.lstsq(matrices, offsets, rcond=None)
        if rank == 3:
            residuals = {
                k: float(np.linalg.norm(views[k].project(position, art[k].size) - p))
                for k, p in observations.items()
            }
            targets[label] = dict(position=position.tolist(), least_squares_error_px=residuals)
    return targets


def shape_face(body, targets):
    """Sculpt shared orbital recesses using triangulated eye separation and depth."""
    if not {"eye.L", "eye.R", "chin"} <= targets.keys():
        return body
    left, right, chin = [np.asarray(targets[key]["position"]) for key in ("eye.L", "eye.R", "chin")]
    center = (left + right) / 2
    width = np.linalg.norm(left - right)
    height = center[2] - chin[2]
    if width <= 0 or height <= 0:
        raise ValueError("Invalid measured face dimensions")
    vertices = np.asarray(body["vertices"])
    x, y, z = vertices.T
    lateral = np.abs(x - center[0]) / width
    vertical = (z - center[2]) / height
    # Recess the eye band, keeping the bridge proud and blending toward the jaw.
    orbit = np.exp(-(((lateral - 0.45) / 0.5) ** 4) - (vertical / 0.39) ** 4)
    depth = np.maximum(0, center[1] - y)
    bridge = 1 - np.exp(-((lateral / 0.175) ** 2))
    vertices[:, 1] += bridge * orbit * depth * 0.91
    return dict(body, vertices=vertices.tolist())


def diffuse(mesh, colors, start, unseen):
    """Suppress isolated garment color outliers and extend neighboring pigments inward."""
    edges = np.array([(face[j - 1], x) for face in mesh["faces"] for j, x in enumerate(face)])
    a, b = edges.T
    count = len(colors)
    for step in range(6):
        valid = ~unseen[b]
        gradient = np.linalg.norm(colors[a] - colors[b], axis=1)
        weight = valid * np.where(unseen[a], 1.0, 1 / (1 + (gradient / 105) ** 2))
        degree = np.bincount(a, weight, minlength=count)
        total = np.array(
            [np.bincount(a, weight * channel[b], minlength=count) for channel in colors.T]
        ).T
        amount = np.where(unseen, 1.0, 0.65 * ((np.arange(count) >= start) & (step < 5)))
        amount[degree == 0] = 0
        colors += amount[:, None] * (total / np.maximum(degree, 0.0001)[:, None] - colors)
        unseen[degree > 0] = False


def pigments(mesh, body, views, art, base, iterations):
    """Estimate a robust shared color at each vertex from observations across cameras."""
    count = len(mesh["vertices"])
    votes, confidence = [], []
    for key, view in views.items():
        sample = art[key].copy()
        sample.thumbnail((480, 750), Image.Resampling.LANCZOS)
        pix, ids, weights = volume._visible(body if key == base else mesh, view, sample.size)
        rgba = np.asarray(sample).reshape(-1, 4)[pix]
        weight = weights * (rgba[:, 3:4] / 255)
        mass = np.bincount(ids.ravel(), weight.ravel(), minlength=count)
        rgb = np.array(
            [
                np.bincount(ids.ravel(), (weight * rgba[:, c : c + 1]).ravel(), minlength=count)
                for c in range(3)
            ]
        ).T
        votes.append(rgb / np.maximum(mass, 0.001)[:, None])
        # Normalize sample density to compare physical support across crop scales.
        density = sample.width / view.width
        confidence.append(mass / density**1.20 * 100000)
    samples = np.stack(votes)
    mass = np.stack(confidence)
    unseen = mass.sum(axis=0) < 0.001
    weight = mass
    for _ in range(iterations):
        colors = (weight[:, :, None] * samples).sum(axis=0) / np.maximum(weight.sum(axis=0), 0.001)[
            :, None
        ]
        weight = mass / (1 + np.sum((samples - colors) ** 2, axis=2) / 24**2)
    colors[unseen] = 135
    diffuse(mesh, colors, len(body["vertices"]), unseen.copy())
    mesh["colors_srgb"] = np.rint(colors).astype(int).tolist()
    return int(unseen.sum())


def save_revision(out, state, actor, subject, mesh, settings):
    path = out / "layered.mesh.json"
    path.write_text(json.dumps(mesh, separators=(",", ":"), allow_nan=False))
    _mesh(path)
    write_once(out / "layers.json", settings)
    source = out / "model.json"
    part = dict(
        mesh=dict(file=path.name, sha256=sha256(path)),
        color=[135] * 3,
        views=subject.model_dump()["views"],
    )
    write_once(
        source,
        dict(
            version="astrally.reconstructed-assembly/1",
            pin=fingerprint(settings),
            board_sha256=state.digest,
            subjects={actor: part},
        ),
    )
    return source


def projected_points(mesh, settings, views, sizes, plan):
    """Nearest shared vertices are geometric proxies, not observed anatomical markers."""
    vertices = np.asarray(mesh["vertices"][: settings["split"][0]])
    points = {}
    for label, target in settings["triangulation"].items():
        vertex = int(np.argmin(np.linalg.norm(vertices - target["position"], axis=1)))
        point = vertices[vertex]
        rows = {}
        for key in target["least_squares_error_px"]:
            ref = plan.panels[key].face
            baseline = float(np.linalg.norm(np.subtract(*ref.baseline)))
            observed = views[key].project(point, sizes[key])
            delta = observed - ref.points[label]
            radial = float(np.linalg.norm(delta))
            rows[key] = dict(
                expected_xy=ref.points[label],
                projected_xy=observed.tolist(),
                delta_xy_px=delta.tolist(),
                baseline_px=baseline,
                axis_scores=np.maximum(0, 1 - np.abs(delta) / baseline).tolist(),
                score=max(0.0, 1 - radial / baseline),
            )
        points[label] = dict(vertex=vertex, position=point.tolist(), views=rows)
    return points


def masks_from_mesh(mesh, split, view, size):
    """Attribute the rasterizer's visible subpixels to the two disconnected layers."""
    pixels, ids, _ = volume._visible(mesh, view, size)
    body = ids[:, 0] < split[0]
    for name, samples in (("body", body), ("costume", ~body)):
        counts = np.bincount(pixels[samples], minlength=size[0] * size[1])
        yield name, np.rint(counts.reshape(size[::-1]) * 255 / 4).astype("uint8")


def audit_proxy(lock, source, settings, part, sizes, mesh):
    state = checked(lock)
    plan_path = state.board.quality.resolve(lock.parent)
    plan = quality.Plan.model_validate(read_json(plan_path))
    root = source.parent / "proxy"
    root.mkdir()
    # Keep proxy measurements out of the production observations file.
    pixels = quality.PixelChecks("cpu")
    result = dict(
        detail="proxy",
        board_sha256=state.digest,
        source_sha256=sha256(source),
        mesh_sha256=part.mesh.sha256,
        masks={},
        method="Visible mesh component IDs and nearest vertices to triangulated points",
        fitted_vertex_proxies=projected_points(mesh, settings, part.views, sizes, plan),
    )
    for key in settings["directions"]:
        row = {}
        combined = np.zeros(sizes[key][::-1], int)
        for name, actual in masks_from_mesh(mesh, settings["split"], part.views[key], sizes[key]):
            expected = quality.read_mask(
                getattr(plan.panels[key], name), plan_path.parent, sizes[key]
            )
            file = root / f"{key}-{name}.png"
            Image.fromarray(actual).save(file)
            combined += actual
            row[name] = dict(
                **pixels.overlap(expected, actual), file=file.name, sha256=sha256(file)
            )
        with Image.open(source.parent / "model.json.fit" / f"{key}.png") as im:
            if np.abs(combined - np.asarray(im.getchannel("A"))).max() > 1:
                raise ValueError("Component masks disagree with registered capture")
        result["masks"][key] = row
        print("projected masks", key, flush=True)
    part.mesh.resolve(source.parent)
    write_once(root / "diagnostic.json", result)


def capture(lock, source, actor, base, sizes):
    folder = source.parent
    revision = sha256(source)
    assembly = turnaround.Assembly.model_validate(read_json(source))
    settings = read_json(folder / "layers.json")
    if assembly.pin != fingerprint(settings) or base != settings["base"]:
        raise ValueError("Changed layer configuration")
    part = assembly.subjects[actor]
    mesh = read_json(part.mesh.resolve(folder))
    body = undress(mesh, settings["split"])
    captures = folder / "model.json.fit"
    captures.mkdir()
    for key, view in part.views.items():
        if key in settings["directions"]:
            continue
        image, _ = volume.render(body if key == base else mesh, view, sizes[key], part.color)
        meta = PngInfo()
        meta.add_text("mesh_sha256", part.mesh.sha256)
        meta.add_text("layers", "body" if key == base else "body+costume")
        image.save(captures / f"{key}.png", pnginfo=meta)
        print("captured", key, flush=True)
    review = folder / "turnaround"
    report = turnaround.verify_turnaround(lock, source, review)
    for key in settings["directions"]:
        # Preserve the exact independent CG captures from the production verifier.
        shutil.copyfile(review / actor / f"{key}.png", captures / f"{key}.png")
    part.mesh.resolve(folder)
    result = fit.measure(lock, source)
    audit_proxy(lock, source, settings, part, sizes, mesh)
    if sha256(source) != revision or fingerprint(read_json(folder / "layers.json")) != assembly.pin:
        raise ValueError("Saved assembly changed during diagnostic")
    print(
        json.dumps(
            dict(
                initial_fit=result["initial_fit"],
                exact=result["exact"],
                turnaround=report["passed"],
                quality=result["quality"]["passed"],
            )
        )
    )
    return result


def run(lock, cameras, out, resolution=200, iterations=5):
    if not 16 <= resolution <= 256 or not 1 <= iterations <= 32:
        raise ValueError("Expected 16–256 grid cells and 1–32 robust iterations")
    pins = {p: sha256(p) for p in (lock, cameras, lock.with_name("go.json"), Path(__file__))}
    state, actor, sheets, subject, directions, art, masks, exposed = inputs(lock, cameras)
    out.mkdir(parents=True, exist_ok=False)
    check = preflight.preflight(lock, cameras, out / "preflight")
    if check["conflicts"] or check["unmeasured"]:
        raise ValueError("Unresolved opposing silhouettes")
    base = sheets.body_base
    body, costume = construct(subject, directions, base, masks, exposed, resolution)
    plan = quality.Plan.model_validate(read_json(state.board.quality.resolve(lock.parent)))
    targets = facial_targets(plan, subject.views, art)
    body = shape_face(refine(body, subject.views, art, 2), targets)
    mesh = combine(body, costume)
    print("vertices", len(mesh["vertices"]), flush=True)
    missing = pigments(mesh, body, subject.views, art, base, iterations)
    settings = dict(
        topology=dict(body=topology(body), costume=topology(costume)),
        opposing_landmarks=opposed_landmarks(plan, subject.views, art),
        triangulation=targets,
        base=base,
        split=[len(body["vertices"]), len(body["faces"])],
        directions=directions,
        resolution=resolution,
        iterations=iterations,
        cameras_sha256=sha256(cameras),
        go_sha256=sha256(lock.with_name("go.json")),
        tool_sha256=sha256(Path(__file__)),
        unseen_vertices=missing,
        detail="proxy",
    )
    shutil.copyfile(__file__, out / "fit_layers.py")
    source = save_revision(out, state, actor, subject, mesh, settings)
    print("saved", source, flush=True)
    result = capture(lock, source, actor, base, {k: image.size for k, image in art.items()})
    if (
        any(sha256(p) != expected for p, expected in pins.items())
        or checked(lock).digest != state.digest
    ):
        raise ValueError("Diagnostic inputs changed during capture")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lock", "cameras", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--resolution", type=int, default=200)
    parser.add_argument("--iterations", type=int, default=5)
    receipt = run(**vars(parser.parse_args()))
    if not (receipt["initial_fit"]["passed"] and receipt["exact"] and receipt["quality"]["passed"]):
        raise SystemExit(1)
