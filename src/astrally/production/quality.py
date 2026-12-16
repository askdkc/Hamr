"""Per-view performance checks. A reference plan and CG observations are separate inputs."""

from __future__ import annotations

import math
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

import numpy as np
from PIL import Image
from pydantic import Field, FiniteFloat

from astrally.direct.shot import Asset
from astrally.movie.project import Name, Record, Sha, Text, read_json, sha256
from astrally.scripts.compute import available, dispatch

from .board import TURNAROUND, TurnaroundBoard, checked, write_once
from .fit import _metal_score, visible_similarity
from .line_detail import measure_lines
from .overlay import _still

SHAPE_TARGET = 0.95
IMAGE_TARGET = 0.95
POINT_TARGET = 0.98
XY = Annotated[list[FiniteFloat], Field(min_length=2, max_length=2)]
Box = Annotated[list[int], Field(min_length=4, max_length=4)]


class Landmarks(Record):
    # Two reference pixels define a fixed anatomical or mount length.
    baseline: list[XY] = Field(min_length=2, max_length=2)
    points: dict[Text, XY] = Field(min_length=1)


class Hidden(Record):
    hidden: Text


class Reference(Record):
    silhouette: Asset | None = None
    body: Asset | None = None
    costume: Asset | None = None
    face: Landmarks | Hidden | None = None
    accessories: Landmarks | Hidden | None = None
    crops: dict[Name, Box] = Field(default_factory=dict)


class Plan(Record):
    version: Literal["astrally.quality-plan/1"]
    cameras_sha256: Sha
    lighting: Text
    display_transform: Text
    panels: dict[Name, Reference]


class Capture(Record):
    capture_sha256: Sha
    mesh_sha256: Sha
    silhouette: Asset | None = None
    body: Asset | None = None
    costume: Asset | None = None
    face: dict[Text, XY] = Field(default_factory=dict)
    accessories: dict[Text, XY] = Field(default_factory=dict)


class Observations(Record):
    version: Literal["astrally.quality-observations/1"]
    board_sha256: Sha
    source_sha256: Sha
    cameras_sha256: Sha
    lighting: Text
    display_transform: Text
    renderer: Text
    detail: Literal["production", "proxy"]
    panels: dict[Name, Capture]


def _views(board):
    if not isinstance(board, TurnaroundBoard) or not board.cast:
        raise ValueError("Character quality requires a version 3 board with a cast")
    return {
        getattr(sheets, direction): (actor, direction)
        for actor, sheets in board.cast.items()
        for direction in TURNAROUND
    }


def read_mask(asset, root, size):
    path = asset.resolve(root)
    with Image.open(path, formats=["PNG"]) as im:
        if (
            im.size != size
            or im.mode != "L"
            or getattr(im, "n_frames", 1) != 1
            or im.getexif().get(274, 1) != 1
        ):
            raise ValueError(f"{asset.file}: expected a registered grayscale PNG")
        result = np.asarray(im)
    asset.resolve(root)
    return result


def _inside(xy, size):
    return all(0 <= p < n for p, n in zip(xy, size, strict=True))


def _check_reference(key, ref, art, root, *, strict):
    if strict and not (ref.body and ref.costume and ref.face and ref.accessories and ref.crops):
        raise ValueError(f"{key}: require body, costume, face, accessories and appearance crops")
    if ref.body and ref.costume and ref.body.sha256 == ref.costume.sha256:
        raise ValueError(f"{key}: body and costume require distinct masks")
    for field in ("body", "costume", "silhouette"):
        asset = getattr(ref, field)
        if asset:
            mask = read_mask(asset, root, art.size)
            if mask.max() < 128 or mask.min() >= 128:
                raise ValueError(f"{key}.{field}: expected foreground and background")
    alpha = art.getchannel("A")
    if not ref.silhouette and (alpha.getextrema()[0] >= 128 or alpha.getextrema()[1] < 128):
        raise ValueError(f"{key}: supply a registered silhouette mask for opaque or empty art")
    for field in ("face", "accessories"):
        group = getattr(ref, field)
        if isinstance(group, Landmarks) and (
            not math.dist(*group.baseline)
            or any(not _inside(p, art.size) for p in [*group.baseline, *group.points.values()])
        ):
            raise ValueError(f"{key}.{field}: invalid reference points or baseline")
    for name, box in ref.crops.items():
        x, y, right, bottom = box
        if not (0 <= x < right <= art.width and 0 <= y < bottom <= art.height):
            raise ValueError(f"{key}.{name}: crop outside the reference")
        if not alpha.crop(box).getbbox():
            raise ValueError(f"{key}.{name}: empty appearance crop")


def check_plan(board, root, path):
    plan = Plan.model_validate(read_json(path))
    views = _views(board)
    if plan.panels.keys() != views.keys():
        raise ValueError("Quality plan must cover exactly the eight views of every actor")
    panels = {p.id: p for p in board.panels}
    for key, ref in plan.panels.items():
        art = _still(panels[key].image.resolve(root))
        _check_reference(key, ref, art, path.parent, strict=True)
    for actor, sheets in board.cast.items():
        for field in ("face", "accessories"):
            if not any(
                isinstance(getattr(plan.panels[getattr(sheets, d)], field), Landmarks)
                for d in TURNAROUND
            ):
                raise ValueError(f"{actor}: no observed {field} landmarks")
    return plan


def _score(value, target, **detail):
    return dict(status="pass" if value >= target else "fail", score=value, **detail)


def _missing(reason):
    return dict(status="unmeasured", reason=reason)


class PixelChecks:
    """Keep hardware usage outside the device-independent fit receipt."""

    def __init__(self, device):
        if device not in ("auto", "cpu", "metal"):
            raise ValueError("Expected auto, cpu or metal")
        if device == "metal" and not available():
            raise ValueError("Metal unavailable. Check Apple silicon, compiler and GPU access")
        self.device = device
        self.counts = {"metal": 0, "cpu": 0}

    def _gpu(self, pixels):
        return self.device == "metal" or (self.device == "auto" and pixels >= 65536 and available())

    def overlap(self, reference, actual):
        if (
            reference.dtype != np.uint8
            or actual.dtype != np.uint8
            or reference.shape != actual.shape
            or not 0 < reference.size <= 24_000_000
        ):
            raise ValueError("Expected matching 8-bit masks up to 24 megapixels")
        counts = None
        if self._gpu(reference.size):
            # Each lane sees at most 256 pixels plus up to three tail samples.
            threads = (reference.size + 255) // 256
            counts = dispatch(
                "quality_masks",
                reference,
                actual,
                struct.pack("2I", reference.size, threads),
                (threads, 4),
                np.uint16,
                threads,
                device=self.device,
            )
        if counts is None:
            self.counts["cpu"] += 1
            a, b = reference >= 128, actual >= 128
            left, right, shared = (int(np.count_nonzero(m)) for m in (a, b, a & b))
        else:
            self.counts["metal"] += 1
            left, right, shared, _ = map(int, counts.sum(axis=0, dtype=np.uint64))
        if left in (0, reference.size):
            return _missing("invalid_reference_foreground")
        return _score(
            shared / (left + right - shared),
            SHAPE_TARGET,
            missing_pixels=left - shared,
            excess_pixels=right - shared,
        )

    def appearance(self, art, cg, box):
        x, y, right, bottom = box
        value = None
        if self._gpu((right - x) * (bottom - y)):
            value = _metal_score(art, cg, box, self.device, structure_only=True)
        if value is None:
            self.counts["cpu"] += 1
            value = visible_similarity(art, cg, box)
        else:
            self.counts["metal"] += 1
        return _score(value, IMAGE_TARGET, box=box)


def _points(group, measured, size):
    if not group:
        return _missing("missing_reference_landmarks")
    if isinstance(group, Hidden):
        if measured:
            raise ValueError("Unexpected observations for hidden landmarks")
        return dict(status="hidden", reason=group.hidden)
    if measured.keys() - group.points.keys():
        raise ValueError("Unknown observed landmark")
    length = math.dist(*group.baseline)
    rows = {}
    for name, expected in group.points.items():
        observed = measured.get(name)
        if observed is None:
            rows[name] = _missing("missing_projected_point")
            continue
        if not _inside(observed, size):
            raise ValueError(f"{name}: observed point outside the capture")
        error = math.dist(expected, observed)
        rows[name] = _score(
            max(0.0, 1 - error / length),
            POINT_TARGET,
            reference=expected,
            observed=observed,
            distance_px=error,
        )
    return _group(rows, "points", baseline_px=length)


def _group(rows, field, **detail):
    missing = [key for key, row in rows.items() if row["status"] == "unmeasured"]
    scored = [key for key in rows if key not in missing]
    weakest = min(scored, key=lambda k: rows[k]["score"]) if scored else None
    failed = [key for key in scored if rows[key]["status"] == "fail"]
    return dict(
        status="fail" if failed else "unmeasured" if missing else "pass",
        weakest=weakest,
        failed=failed,
        unmeasured=missing,
        **{field: rows},
        **detail,
    )


def _measure_view(art, cg, ref, obs, reference_root, folder, pixels):
    checks = {}
    for field in ("silhouette", "body", "costume"):
        expected = getattr(ref, field)
        actual = getattr(obs, field) if obs else None
        if field == "silhouette" and not expected:
            if actual:
                raise ValueError("An alpha silhouette must be compared to capture alpha")
            checks[field] = pixels.overlap(
                np.asarray(art.getchannel("A")), np.asarray(cg.getchannel("A"))
            )
        elif not expected or not actual:
            checks[field] = _missing(
                "missing_reference_mask" if not expected else "missing_cg_mask"
            )
        else:
            if expected.resolve(reference_root).samefile(actual.resolve(folder)):
                raise ValueError(f"{field}: CG mask must be independent of the reference")
            checks[field] = pixels.overlap(
                read_mask(expected, reference_root, art.size), read_mask(actual, folder, art.size)
            )
    for field in ("face", "accessories"):
        checks[field] = _points(getattr(ref, field), getattr(obs, field) if obs else {}, art.size)
    bounds = art.getchannel("A").getbbox()
    checks["appearance"] = (
        pixels.appearance(art, cg, list(bounds)) if bounds else _missing("empty_reference")
    )
    detail = measure_lines(art, cg, pixels.device)
    checks["line_detail"] = _score(
        detail["score"], IMAGE_TARGET, **{k: v for k, v in detail.items() if k != "score"}
    )

    def region(box):
        ssim = pixels.appearance(art, cg, box)["score"]
        lines = measure_lines(art.crop(box), cg.crop(box), pixels.device)
        return _score(
            min(ssim, lines["score"]), IMAGE_TARGET, box=box, ssim=ssim, line_detail=lines
        )

    checks["regions"] = (
        _group({k: region(b) for k, b in ref.crops.items()}, "crops")
        if ref.crops
        else _missing("missing_reference_crops")
    )
    return checks


def evaluate(state, root, source, captures=None, *, diagnostic=None, device="auto", stats=None):
    pixels = PixelChecks(device)
    board = state.board
    views = _views(board)
    revision = sha256(source)
    folder = source.with_name(source.name + ".fit")
    if board.quality and diagnostic:
        raise ValueError("Cannot replace a locked quality plan")
    path = board.quality.resolve(root) if board.quality else diagnostic
    digest = sha256(path) if path else None
    # checked() already validated every pinned plan panel. Validate diagnostic
    # regions against the decoded art in the scoring loop to avoid a second decode.
    plan = Plan.model_validate(read_json(path)) if path else None
    if plan and plan.panels.keys() - views.keys():
        raise ValueError("Unexpected quality panel")
    evidence = folder / "observations.json"
    if folder.is_symlink() or evidence.is_symlink():
        raise ValueError("Linked quality evidence")
    pin = sha256(evidence) if evidence.exists() else None
    observations = Observations.model_validate(read_json(evidence)) if pin else None
    blockers = []
    if not board.quality:
        blockers.append("unlocked_quality_plan")
    if not observations:
        blockers.append("missing_observations")
    else:
        if observations.board_sha256 != state.digest or observations.source_sha256 != revision:
            raise ValueError("Observations belong to a different board or source revision")
        if plan and any(
            getattr(plan, f) != getattr(observations, f)
            for f in ("cameras_sha256", "lighting", "display_transform")
        ):
            raise ValueError("Camera, lighting or display transform differs from the plan")
        if observations.detail != "production":
            blockers.append("proxy_only")
        if observations.panels.keys() - views.keys():
            raise ValueError("Unexpected panel in observations")

    panels = {p.id: p for p in board.panels}
    rows, meshes = {}, {}
    failed, unmeasured = [], []
    for key, (actor, direction) in views.items():
        ref = plan.panels.get(key, Reference()) if plan else Reference()
        obs = observations.panels.get(key) if observations else None
        if obs and meshes.setdefault(actor, obs.mesh_sha256) != obs.mesh_sha256:
            raise ValueError(f"{actor}: mixed mesh revisions across directions")
        capture = folder / f"{key}.png"
        row = rows[key] = dict(actor=actor, direction=direction)
        art = _still(panels[key].image.resolve(root))
        if diagnostic and key in plan.panels:
            _check_reference(key, ref, art, path.parent, strict=False)
        if capture.is_symlink():
            raise ValueError(f"{key}: linked CG capture")
        if not capture.exists() and not obs and captures is None:
            row["status"] = "unmeasured"
            unmeasured.append(f"{key}.capture")
            continue
        image_pin = sha256(capture)
        if (
            image_pin == panels[key].image.sha256
            or (obs and image_pin != obs.capture_sha256)
            or (captures is not None and image_pin != captures[key]["capture_sha256"])
        ):
            raise ValueError(f"{key}: stale or reused capture")
        with Image.open(capture, formats=["PNG"]) as image:
            if image.mode != "RGBA" or image.size != art.size:
                raise ValueError(f"{key}: expected a registered RGBA PNG")
        cg = _still(capture)
        checks = _measure_view(art, cg, ref, obs, path.parent if path else root, folder, pixels)
        if not obs:
            checks["observations"] = _missing("missing_panel_observations")
        statuses = {r["status"] for r in checks.values()}
        status = (
            "fail" if "fail" in statuses else "unmeasured" if "unmeasured" in statuses else "pass"
        )
        row.update(status=status, capture_sha256=image_pin, checks=checks)
        for name, check in checks.items():
            if check["status"] == "fail":
                failed.append(f"{key}.{name}")
            if check["status"] == "unmeasured" or check.get("unmeasured"):
                unmeasured.append(f"{key}.{name}")
    if (
        sha256(source) != revision
        or (path and sha256(path) != digest)
        or (sha256(evidence) if evidence.exists() else None) != pin
    ):
        raise ValueError("Quality inputs changed during scoring")
    # Revalidate bytes, including early panels, without decoding the PNGs again.
    for panel in board.panels:
        panel.image.resolve(root)
    for key, row in rows.items():
        if "capture_sha256" in row:
            Asset(file=f"{key}.png", sha256=row["capture_sha256"]).resolve(folder)
    for packet, base in ((plan, path.parent if path else root), (observations, folder)):
        if packet:
            for panel in packet.panels.values():
                for asset in (panel.silhouette, panel.body, panel.costume):
                    if asset:
                        asset.resolve(base)
    if stats is not None:
        stats.update(pixels.counts)
    return dict(
        version="astrally.character-quality/1",
        board_sha256=state.digest,
        source_sha256=revision,
        plan_sha256=digest,
        observations_sha256=pin,
        registration=observations.model_dump(exclude={"panels"}) if observations else None,
        meshes=meshes,
        thresholds=dict(
            iou=SHAPE_TARGET, landmark=POINT_TARGET, ssim=IMAGE_TARGET, alpha_cutoff=128
        ),
        panels=rows,
        failed=failed,
        unmeasured=unmeasured,
        blockers=blockers,
        passed=not (failed or unmeasured or blockers),
        art_approved=False,
    )


def review(lock: Path, source: Path, out: Path, diagnostic: Path | None = None, *, device="auto"):
    if out.exists() or out.is_symlink():
        raise ValueError("Use a fresh quality output directory")
    board_pin = sha256(lock)
    state = checked(lock)
    stats = {}
    report = evaluate(state, lock.parent, source, diagnostic=diagnostic, device=device, stats=stats)
    report["pixel_checks"] = stats
    if sha256(lock) != board_pin:
        raise ValueError("Board changed during quality review")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        write_once(stage / "quality.json", report)
        stage.rename(out)
    return report
