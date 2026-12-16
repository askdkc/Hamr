"""Find incompatible full-body references before starting the mesh search."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from astrally.movie.project import read_json, sha256

from .board import TurnaroundBoard, checked, write_once
from .fit import INITIAL_TARGET
from .quality import SHAPE_TARGET, Plan, read_mask
from .turnaround import Assembly, check_views, full_mask

OPPOSITES = (
    ("front", "back"),
    ("front_left", "back_right"),
    ("front_right", "back_left"),
    ("left", "right"),
)


def _compare_pair(a, b, first, second, target, path=None):
    """Compare only coincident rays. Never resample, optimize or complete either drawing."""
    if not np.allclose(a.axes(), b.axes() * [[-1], [1]], atol=1e-12, rtol=0):
        return dict(status="unmeasured", reason="non_opposing_axes")
    if not np.isclose(first.shape[1] / a.width, second.shape[1] / b.width, rtol=1e-12, atol=0):
        return dict(status="unmeasured", reason="different_pixel_scales")

    # Reflect the second grid about its own image centre, then locate its
    # origin in the first grid using the registered camera targets.
    origin = np.zeros(3)
    left = a.project(origin, first.shape[::-1])
    right = b.project(origin, second.shape[::-1])
    right[0] = second.shape[1] - right[0]
    shift = left - right
    if not np.allclose(shift, np.rint(shift), atol=1e-8, rtol=0):
        return dict(status="unmeasured", reason="subpixel_offset")
    x, y = (int(round(v)) for v in shift)
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(first.shape[1], x + second.shape[1]), min(first.shape[0], y + second.shape[0])
    if x0 >= x1 or y0 >= y1:
        return dict(status="unmeasured", reason="disjoint_frames")
    u = first[y0:y1, x0:x1]
    v = second[:, ::-1][y0 - y : y1 - y, x0 - x : x1 - x]
    if not (u > 0.5).any() or not (v > 0.5).any():
        return dict(status="unmeasured", reason="subject_outside_common_frame")

    # Total absolute error E across both captures is at least the conflict
    # in their shared field. Their summed unions are at most reference area
    # A plus E. The weaker IoU is therefore at most 1 - E/(A+E).
    area = float(first.sum() + second.sum())
    conflict = float(np.abs(u - v).sum())
    ceiling = area / (area + conflict)
    row = dict(
        status="conflict" if ceiling < target - 1e-12 else "no_conflict_detected",
        first_box=[x0, y0, x1, y1],
        conflict_pixels=conflict,
        reference_area=area,
        weaker_iou_upper_bound=ceiling,
    )
    if path:
        common = np.minimum(u, v)
        rgb = np.stack((u - common, common * 0.65, v - common), axis=-1)
        Image.fromarray(np.rint(rgb * 255).astype("uint8")).save(path)
        row["map"] = path.name
    return row


def inspect_pairs(board: TurnaroundBoard, root, subjects, target=INITIAL_TARGET, folder=None):
    if subjects.keys() != board.cast.keys():
        raise ValueError("Preflight requires cameras for the entire cast")
    plan = None
    if board.quality:
        source = board.quality.resolve(root)
        plan = Plan.model_validate(read_json(source))
    panels = {p.id: p for p in board.panels}
    rows = []
    for actor, sheets in board.cast.items():
        views = subjects[actor].views
        check_views(actor, sheets, views)
        for first, second in OPPOSITES:
            keys = [getattr(sheets, direction) for direction in (first, second)]
            masks = [full_mask(actor, panels[k], views[k], root) for k in keys]
            path = folder / f"{actor}.{first}.png" if folder else None
            a, b = (views[k] for k in keys)
            coverage_target = INITIAL_TARGET if plan else target
            row = _compare_pair(a, b, *masks, coverage_target, path)
            info = dict(subject=actor, panels=keys, azimuths=[a.azimuth, b.azimuth])
            rows.append(dict(**info, metric="coverage", target=coverage_target, **row))
            if plan:
                for i, key in enumerate(keys):
                    asset = plan.panels[key].silhouette
                    if asset:
                        m = read_mask(asset, source.parent, masks[i].shape[::-1])
                        masks[i] = (m >= 128).astype(float)
                    else:
                        masks[i] = (masks[i] > 0.5).astype(float)
                path = folder / f"{actor}.{first}.binary.png" if folder else None
                threshold = max(target, SHAPE_TARGET)
                row = _compare_pair(a, b, *masks, threshold, path)
                rows.append(dict(**info, metric="binary", target=threshold, **row))
    return rows


def preflight(lock: Path, source: Path | None, out: Path, target=INITIAL_TARGET):
    from .reconstruct import Setup
    from .registration import automatic

    if not INITIAL_TARGET <= target <= 1:
        raise ValueError(f"Expected a silhouette target between {INITIAL_TARGET} and 1")
    state = checked(lock)
    if not isinstance(state.board, TurnaroundBoard) or not state.board.cast:
        raise ValueError("Preflight requires a version 3 board with a cast")
    if state.board.quality:
        target = max(target, SHAPE_TARGET)
    if out.exists() or out.is_symlink():
        raise ValueError("Use a fresh preflight output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        if source is None:
            source, _ = automatic(state, lock.parent, stage)
        digest = sha256(source)
        data = read_json(source)
        if data.get("version") == "astrally.reconstructed-assembly/1":
            setup = Assembly.model_validate(data)
            if setup.board_sha256 != state.digest:
                raise ValueError("Assembly cameras belong to another board")
        else:
            setup = Setup.model_validate(data)
        rows = inspect_pairs(state.board, lock.parent, setup.subjects, target, stage)
        if checked(lock).digest != state.digest or sha256(source) != digest:
            raise ValueError("Preflight inputs changed during inspection")
        report = dict(
            version="astrally.board-preflight/1",
            board_sha256=state.digest,
            source_sha256=digest,
            target=target,
            pairs=rows,
            conflicts=sum(r["status"] == "conflict" for r in rows),
            unmeasured=sum(r["status"] == "unmeasured" for r in rows),
            art_approved=False,
        )
        write_once(stage / "report.json", report)
        stage.rename(out)
    return report
