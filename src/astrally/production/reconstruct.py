"""Initial multi-view modeling. All comparisons use reopened, editable geometry."""

from __future__ import annotations

import json
import shutil
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pydantic import Field

from astrally.direct.shot import Asset
from astrally.harness.contracts import Vec
from astrally.harness.runner import _mesh, locked
from astrally.movie.project import Name, Record, fingerprint, read_json, sha256
from astrally.repair_policy import REPAIR_MISSES, reconstruction_brief, stop_for_reconstruction

from . import appearance as looks
from .board import Board, TurnaroundBoard, checked, write_once
from .fit import INITIAL_TARGET, _compare, measure
from .overlay import _still
from .volume import EmptyVolumeError, View, calibrate, deform, foreground, fuse, render


class Subject(Record):
    views: dict[Name, View] = Field(min_length=2)
    span: float = Field(default=1, gt=0, le=10000)
    center: Vec = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    seed: Asset | None = None
    appearance: looks.Appearance = Field(default_factory=looks.Appearance)


class Setup(Record):
    version: Literal["astrally.reconstruct/1"]
    subjects: dict[Name, Subject] = Field(min_length=1)


def _validate(board, setup):
    if not isinstance(board, Board):
        raise ValueError("Reconstruction needs a locked version 2 or 3 board")
    if board.cast and setup.subjects.keys() != board.cast.keys():
        raise ValueError("Include all characters in the reconstruction")
    panels = {p.id: p for p in board.panels}
    used = set()
    for name, subject in setup.subjects.items():
        if board.cast and not set(board.cast[name].model_dump().values()) <= subject.views.keys():
            raise ValueError(f"{name}: register every required cast panel")
        if isinstance(board, TurnaroundBoard) and board.cast:
            from .turnaround import check_views

            check_views(name, board.cast[name], subject.views)
        full = [v.axes() for v in subject.views.values() if not v.crop]
        if not full or np.linalg.matrix_rank(np.vstack(full), tol=1e-5) < 3:
            raise ValueError(f"{name}: need nonparallel full views to constrain depth")
        for key in subject.views:
            if key not in panels or panels[key].role in ("shot", "lighting"):
                raise ValueError(f"Invalid shape panel: {key}")
            digest = panels[key].image.sha256
            if digest in used:
                raise ValueError("Use distinct artwork per registered camera")
            used.add(digest)
    return panels


def _targets(subject, panels, root):
    masks = {}
    colors = []
    artwork = {}
    for key, view in subject.views.items():
        art = _still(panels[key].image.resolve(root))
        if min(art.size) < 2:
            raise ValueError("Artwork is too small")
        mask = foreground(view, art)
        masks[key] = mask
        artwork[key] = art
        colors.append(np.median(np.asarray(art)[mask > 0.5, :3], axis=0))
    # Jaccard distance obeys the triangle inequality. Opposite cameras see
    # the same silhouette reflected horizontally when registered at equal scale.
    for left, right in combinations(masks, 2):
        a, b = subject.views[left], subject.views[right]
        if a.target != b.target or a.width != b.width or masks[left].shape != masks[right].shape:
            continue
        other = masks[right]
        if np.allclose(a.axes(), b.axes() * [[-1], [1]], rtol=0, atol=1e-12):
            other = other[:, ::-1]
        elif not np.allclose(a.axes(), b.axes(), rtol=0, atol=1e-12):
            continue
        overlap = np.minimum(masks[left], other).sum() / np.maximum(masks[left], other).sum()
        if overlap < 2 * INITIAL_TARGET - 1 - 1e-12:
            raise ValueError(f"Incompatible silhouettes {left}, {right}: cannot both reach 90%")
    return artwork, masks, np.rint(np.median(colors, axis=0)).astype(int).tolist()


def _rebuild(views, masks, center, span):
    """Sample the approved silhouettes at artwork scale without a seed or prior errors."""
    density = max(masks[k].shape[1] / v.width for k, v in views.items() if not v.crop)
    resolution = round(min(112, max(40, span * density)))
    mesh = fuse(views, masks, center, span, resolution, {})
    return mesh, f"independent volume {resolution}"


def _candidate(subject, masks, base, iteration, seed):
    if not base:
        if seed:
            _mesh(seed)
            return read_json(seed), "seed"
        for resolution in (20, 40, 80, 112):
            try:
                mesh = fuse(subject.views, masks, subject.center, subject.span, resolution, {})
            except EmptyVolumeError:
                if resolution == 112:
                    raise
            else:
                return mesh, f"initial volume {resolution}"

    model = read_json(base / "mesh.json")
    rendered = {}
    for key in subject.views:
        with Image.open(base / key / "coverage.png") as im:
            rendered[key] = np.asarray(im, dtype=float) / 255
    # Change topology at increasing resolutions. Alternate with local vertex fitting.
    if iteration % 2:
        gain, radius = (0.85, 1.0) if iteration == 1 else (0.45, 2.0)
        adjusted = deform(model, subject.views, masks, rendered, gain, radius)
        if adjusted["vertices"] != model["vertices"]:
            return adjusted, f"vertex update gain={gain} radius={radius}"
    corrections = {k: 0.45 * (masks[k] - rendered[k]) for k in masks}
    resolution = min(112, 24 + iteration * 8)
    return fuse(
        subject.views, masks, subject.center, subject.span, resolution, corrections
    ), f"remesh {resolution}"


def _capture(stage, mesh, views, masks, color, panels, root):
    path = stage / "mesh.json"
    path.write_text(json.dumps(mesh, separators=(",", ":"), allow_nan=False))
    _mesh(path)
    digest = sha256(path)
    reopened = read_json(path)
    scores = {}
    for key, view in views.items():
        image, alpha = render(reopened, view, masks[key].shape[::-1], color)
        meta = PngInfo()
        meta.add_text("mesh_sha256", digest)
        capture = stage / f"{key}.png"
        image.save(capture, pnginfo=meta)
        row = _compare(root, panels[key], capture, stage / key)
        Image.fromarray(np.rint(alpha * 255).astype("uint8")).save(stage / key / "coverage.png")
        delta = masks[key] - alpha
        union = np.maximum(masks[key], alpha).sum()
        overlap = float(np.minimum(masks[key], alpha).sum() / union)
        scores[key] = dict(
            **row,
            overlap=overlap,
            score=min(row["similarity"], overlap),
            missing=float(np.maximum(delta, 0).sum()),
            excess=float(np.maximum(-delta, 0).sum()),
        )
    if sha256(path) != digest:
        raise ValueError("Mesh changed during capture")
    return scores, digest


def _improved(current, previous):
    if not previous:
        return True
    if any(previous[k] >= INITIAL_TARGET > current[k] for k in current):
        return False
    return sorted(current.values()) > sorted(previous.values())


def _solve(name, subject, panels, root, recipe, folder, pin):
    artwork, masks, color = _targets(subject, panels, root)
    seed = subject.seed.resolve(recipe.parent) if subject.seed else None
    closed = folder / "state.json"
    state = read_json(closed) if closed.exists() else dict(pin=pin, iteration=0, scores={})
    if state["pin"] != pin:
        raise ValueError("Different artwork or cameras: use a fresh reconstruction directory")
    resumed = bool(state["scores"])
    while True:
        if state["scores"]:
            base = folder / state["best"]
            if (
                base.parent != folder
                or base.is_symlink()
                or sha256(base / "mesh.json") != state["sha256"]
            ):
                raise ValueError("Reconstruction checkpoint changed")
            if resumed:
                # A cached score is never sufficient for a pass. Reproject the saved
                # model and check every registered view before trusting the journal.
                with TemporaryDirectory(dir=folder) as tmp:
                    rows, _ = _capture(
                        Path(tmp),
                        read_json(base / "mesh.json"),
                        subject.views,
                        masks,
                        color,
                        panels,
                        root,
                    )
                    if {k: r["score"] for k, r in rows.items()} != state["scores"]:
                        raise ValueError("Reconstruction checkpoint scores differ")
                    for key in rows:
                        for file in (f"{key}.png", f"{key}/coverage.png"):
                            if sha256(base / file) != sha256(Path(tmp) / file):
                                raise ValueError(f"Changed reconstruction evidence: {key}")
                resumed = False
            if min(state["scores"].values()) >= INITIAL_TARGET:
                return dict(
                    mesh=str(base / "mesh.json"),
                    sha256=state["sha256"],
                    scores=state["scores"],
                    revisions=state["iteration"],
                    color=color,
                )
        else:
            base = None
        i = state["iteration"]
        # r000000 is the baseline. Rebuild once after three measured repairs.
        if state.get("rebuilt"):
            brief = reconstruction_brief(
                "Fit every registered panel with one shared mesh.",
                subject=name,
                pin=pin,
                artwork_sha256={k: panels[k].image.sha256 for k in subject.views},
                required_score_per_panel=INITIAL_TARGET,
                scores=state["scores"],
                views={k: v.model_dump() for k, v in subject.views.items()},
            )
            stop_for_reconstruction(folder, brief)
        if i > REPAIR_MISSES:
            mesh, method = _rebuild(subject.views, masks, subject.center, subject.span)
            state["rebuilt"] = True
        else:
            mesh, method = _candidate(subject, masks, base, i, seed)
        if method != "seed":
            mesh = calibrate(mesh, subject.views, masks, artwork, color)
        with TemporaryDirectory(dir=folder) as temp:
            stage = Path(temp) / "trial"
            stage.mkdir()
            rows, digest = _capture(stage, mesh, subject.views, masks, color, panels, root)
            scores = {key: row["score"] for key, row in rows.items()}
            accepted = _improved(scores, state["scores"])
            report = dict(
                subject=name,
                pin=pin,
                method=method,
                mesh_sha256=digest,
                panel_scores=rows,
                color=color,
                accepted=accepted,
                previous=None if state.get("rebuilt") else state.get("best"),
                minimum=min(scores.values()),
                weakest=min(scores, key=scores.get),
                threshold=INITIAL_TARGET,
            )
            write_once(stage / "report.json", report)
            revision = folder / f"r{i:06d}"
            if revision.exists():
                if read_json(revision / "report.json") != report:
                    raise ValueError("Interrupted trial differs from its reconstruction")
            else:
                stage.rename(revision)
            if accepted:
                state.update(best=revision.name, sha256=digest, scores=scores)
            state["iteration"] = i + 1
            write_once(Path(temp) / "state.json", state)
            (Path(temp) / "state.json").replace(closed)


def _assembly(out, lock, setup, results, pin, state):
    """Bind all subjects' fitted meshes and registered cameras into one revision."""
    cast = state.board.cast
    manifest = dict(
        version="astrally.reconstructed-assembly/1",
        pin=pin,
        subjects={
            key: dict(
                mesh=dict(file=f"{key}.mesh.json", sha256=r["sha256"]),
                color=r["color"],
                views=setup.subjects[key].model_dump()["views"],
            )
            for key, r in results.items()
        },
    )
    if cast and isinstance(state.board, TurnaroundBoard):
        manifest["board_sha256"] = state.digest
    folder = out / ("assembly-" + fingerprint(manifest))
    path = folder / "model.json"
    if folder.exists():
        if read_json(path) != manifest:
            raise ValueError("Changed reconstruction assembly")
    else:
        with TemporaryDirectory(dir=out) as tmp:
            stage = Path(tmp) / "assembly"
            stage.mkdir()
            for name, part in results.items():
                shutil.copyfile(part["mesh"], stage / f"{name}.mesh.json")
            write_once(stage / "model.json", manifest)
            if cast:
                captures = stage / "model.json.fit"
                captures.mkdir()
                for name, panels in cast.items():
                    base = Path(results[name]["mesh"]).parent
                    for key in panels.model_dump().values():
                        shutil.copyfile(base / f"{key}.png", captures / f"{key}.png")
                result = measure(lock, stage / "model.json")
                if not result["initial_fit"]["passed"]:
                    raise ValueError("Assembly does not satisfy all registered views")
            stage.rename(folder)
    for part in manifest["subjects"].values():
        Asset.model_validate(part["mesh"]).resolve(folder)
    if cast:
        from .fit import _report

        report = _report(checked(lock), lock.parent, path)
        if read_json(folder / "model.json.fit" / "review" / "fit.json") != report:
            raise ValueError("Changed assembly captures")
    return str(path)


def reconstruct(lock: Path, recipe: Path | None, out: Path):
    state = checked(lock)
    out = out.absolute()
    if out.is_symlink():
        raise ValueError("Linked reconstruction output")
    out.mkdir(parents=True, exist_ok=True)
    with locked(out):
        registration = {}
        if recipe is None:
            from .registration import automatic

            recipe, evidence = automatic(state, lock.parent, out)
            registration = dict(cameras=str(recipe), registration=str(evidence))
        setup = Setup.model_validate(read_json(recipe))
        panels = _validate(state.board, setup)
        if isinstance(state.board, TurnaroundBoard) and state.board.cast:
            from .preflight import inspect_pairs

            pairs = inspect_pairs(state.board, lock.parent, setup.subjects)
            conflicts = [
                f"{' / '.join(row['panels'])} at most {row['weaker_iou_upper_bound']:.4%}"
                for row in pairs
                if row["status"] == "conflict"
            ]
            if conflicts:
                raise ValueError(
                    "Incompatible silhouettes for the initial fit. Run board preflight and "
                    "review the artwork and registration. " + ", ".join(conflicts)
                )
        geometry = setup.model_dump(exclude={"subjects": {"__all__": {"appearance"}}})
        pin = fingerprint([state.digest, geometry])
        results = {}
        for name, subject in setup.subjects.items():
            folder = out / name
            if folder.is_symlink():
                raise ValueError("Linked reconstruction directory")
            folder.mkdir(exist_ok=True)
            results[name] = _solve(name, subject, panels, lock.parent, recipe, folder, pin)
        if checked(lock).digest != state.digest or Setup.model_validate(read_json(recipe)) != setup:
            raise ValueError("Artwork or camera setup changed during reconstruction")
        assembly = _assembly(out, lock, setup, results, pin, state)
        if isinstance(state.board, TurnaroundBoard) and state.board.cast:
            from .turnaround import verify_turnaround

            report = verify_turnaround(
                lock, Path(assembly), Path(assembly).parent / "turnaround", reuse=True
            )
            if not report["passed"]:
                raise ValueError("Eight-view verification failed on the saved assembly")
            registration["turnaround"] = report
        for name, part in results.items():
            part["appearance"] = looks.build(
                out, name, part, setup.subjects[name], panels, lock.parent, pin, recipe
            )
        return dict(
            **registration,
            subjects=results,
            threshold=INITIAL_TARGET,
            initial_fit=True,
            art_approved=False,
            assembly=assembly,
        )
