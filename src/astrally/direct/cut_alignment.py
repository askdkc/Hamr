"""Fixed-grid art/geometry checks. Never fit, crop, or retime evidence here."""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from PIL import Image
from pydantic import Field, FiniteFloat, model_validator

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import Name, Record, Sha, Text, read_json, sha256

from .backends import Data, save
from .rife import _png

Positive = Annotated[FiniteFloat, Field(gt=0)]
Fraction = Annotated[FiniteFloat, Field(ge=0, le=1)]
Pair = Annotated[list[FiniteFloat], Field(min_length=2, max_length=2)]
Box = Annotated[list[int], Field(min_length=4, max_length=4)]
Bindings = Annotated[list["Binding"], Field(min_length=1)]


class Pin(Record):
    path: Text
    sha256: Sha


class Binding(Record):
    object: Text
    material: Text | None = None


class Landmark(Record):
    object: Text
    bone: Text | None = None
    vertex: int | None = Field(default=None, ge=0)
    topology_sha256: Sha | None = None

    @model_validator(mode="after")
    def selector(self):
        if (self.vertex is None) != (self.topology_sha256 is None) or (
            self.vertex is not None and self.bone is not None
        ):
            raise ValueError("Landmark needs one selector and a pin for evaluated vertex topology")
        return self


class Exaggeration(Record):
    artwork_sha256: Sha
    approved_by: Text
    reason: Text
    delta_px: Pair
    tolerance_px: Positive


class Target(Record):
    xy: Pair
    max_error_px: Positive
    max_surface_depth_error_bu: Positive = 0.001
    exaggeration: Exaggeration | None = None


class Limits(Record):
    min_iou: Annotated[Fraction, Field(gt=0)]
    max_boundary_p95_px: Positive
    max_boundary_px: Positive
    max_excess_fraction: Fraction
    max_missing_fraction: Fraction


class Part(Record):
    visibility: Literal["visible", "partial", "hidden", "not_applicable"] = "visible"
    mask: Pin | None = None
    limits: Limits | None = None
    roi: Box | None = None
    landmarks: dict[Name, Target] = Field(default_factory=dict)

    @model_validator(mode="after")
    def references(self):
        if self.visibility in ("visible", "partial"):
            if not self.mask or not self.limits:
                raise ValueError("Visible parts require a pinned art mask and all thresholds")
        elif self.mask or self.limits or self.roi or self.landmarks:
            raise ValueError("Hidden or non-applicable parts cannot carry visible targets")
        return self


class Order(Record):
    front: Name
    back: Name
    region: Pin
    min_front_fraction: Annotated[Fraction, Field(gt=0)]
    max_back_fraction: Fraction


class View(Record):
    role: Literal["production", "holdout", "required", "diagnostic"]
    camera: Text
    artwork: Pin
    parts: dict[Name, Part] = Field(min_length=1)
    order: dict[Name, Order] = Field(default_factory=dict)


class Alignment(Record):
    source: Pin
    scene: Text
    view_layer: Text
    character: Text
    frame: int = Field(ge=0)
    time: Literal["fixed", "phase"] = "fixed"
    blender_frame_offset: int
    subframe: Annotated[FiniteFloat, Field(ge=0, lt=1)] = 0.0
    canvas: Annotated[
        list[Annotated[int, Field(ge=16, le=4096)]], Field(min_length=2, max_length=2)
    ]
    min_angle_degrees: Annotated[FiniteFloat, Field(gt=0, lt=180)]
    min_perspective_baseline_bu: Positive = 0.01
    scale_px: Positive
    opaque_geometry: Literal[True]
    bindings: dict[Name, Bindings] = Field(min_length=1, max_length=128)
    landmarks: dict[Name, Landmark] = Field(default_factory=dict)
    views: dict[Name, View] = Field(min_length=2, max_length=16)

    @model_validator(mode="after")
    def coverage(self):
        roles = [view.role for view in self.views.values()]
        if roles.count("production") != 1 or "holdout" not in roles:
            raise ValueError("Alignment needs one production camera and an independent holdout")
        if len({view.camera for view in self.views.values()}) != len(self.views):
            raise ValueError("Repeated camera names in alignment")
        for view in self.views.values():
            if view.role != "diagnostic" and not any(
                part.visibility in ("visible", "partial") for part in view.parts.values()
            ):
                raise ValueError("A required view needs measured visible parts")
            if set(view.parts) != set(self.bindings):
                raise ValueError("Every view must declare visibility of every bound part")
            for part in view.parts.values():
                if set(part.landmarks) - set(self.landmarks):
                    raise ValueError("Unknown landmark in alignment view")
            for order in view.order.values():
                if order.front == order.back or {order.front, order.back} - self.bindings.keys():
                    raise ValueError("Depth order needs two distinct bound parts")
        return self


def _mask(path: Path, size: tuple[int, int]) -> np.ndarray:
    with Image.open(path) as image:
        if (
            image.format != "PNG"
            or image.n_frames != 1
            or image.size != size
            or image.mode not in ("1", "L")
        ):
            raise ValueError(f"Expected single full-frame grayscale binary PNG: {path}")
        pixels = np.asarray(image.convert("L"))
    if ((pixels != 0) & (pixels != 255)).any():
        raise ValueError(f"Mask must contain only binary 0/255 pixels: {path}")
    return pixels != 0


def _boundary(mask: np.ndarray) -> np.ndarray:
    padded = np.pad(mask, 1)
    inner = padded[1:-1, 1:-1]
    inside = inner & padded[2:, 1:-1] & padded[:-2, 1:-1]
    inside &= padded[1:-1, 2:] & padded[1:-1, :-2]
    return np.argwhere(inner & ~inside)


def _distances(origin: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Exact nearest boundary-pixel distances; bound intermediate allocations."""
    result = []
    for start in range(0, len(origin), 192):
        best = np.full(len(origin[start : start + 192]), np.iinfo(np.int32).max)
        coords = origin[start : start + 192]
        for offset in range(0, len(target), 2048):
            rows = target[offset : offset + 2048]
            dx = coords[:, None, 0] - rows[None, :, 0]
            dy = coords[:, None, 1] - rows[None, :, 1]
            best = np.minimum(best, (dx * dx + dy * dy).min(axis=1))
        result.extend(best)
    return np.sqrt(result)


def _edges(mask: np.ndarray) -> list[str]:
    return [
        side
        for side, line in (
            ("left", mask[:, 0]),
            ("right", mask[:, -1]),
            ("top", mask[0]),
            ("bottom", mask[-1]),
        )
        if line.any()
    ]


def _roi(mask: np.ndarray, box: Box | None) -> int:
    if box is None:
        return 0
    x, y, width, height = box
    rows, cols = mask.shape
    if min(x, y) < 0 or min(width, height) < 1 or x + width > cols or y + height > rows:
        raise ValueError("Alignment ROI must be a nonempty window inside the fixed canvas")
    return int(np.count_nonzero(mask) - np.count_nonzero(mask[y : y + height, x : x + width]))


def _geometry(art: np.ndarray, cg: np.ndarray, spec: Part, scale: float) -> Data:
    assert spec.limits is not None
    art_n, cg_n = int(art.sum()), int(cg.sum())
    excess, missing = int((cg & ~art).sum()), int((art & ~cg).sum())
    clipped = {"artwork": _edges(art), "candidate": _edges(cg)}
    outside = {"artwork": _roi(art, spec.roi), "candidate": _roi(cg, spec.roi)}
    result = dict(
        status="unverified" if not art_n else "fail",
        art_pixels=art_n,
        candidate_pixels=cg_n,
        missing_pixels=missing,
        excess_pixels=excess,
        clipped=clipped,
        outside_roi=outside,
    )
    if not art_n or not cg_n:
        return result
    a, b = _boundary(art), _boundary(cg)
    if np.array_equal(a, b):
        distances = reverse = np.zeros(len(a))
    else:
        if len(a) * len(b) > 300_000_000:
            return {**result, "status": "unverified", "reason": "boundary complexity limit"}
        distances, reverse = _distances(a, b), _distances(b, a)
    # Quantiles per direction prevent a fragmented side from being diluted by the other.
    p95 = float(max(np.percentile(distances, 95), np.percentile(reverse, 95)))
    maximum = float(max(distances.max(), reverse.max()))
    iou = float((art & cg).sum() / (art | cg).sum())
    limits = spec.limits
    excess_fraction, missing_fraction = excess / art_n, missing / art_n
    centroid_delta = (np.argwhere(cg).mean(axis=0) - np.argwhere(art).mean(axis=0))[::-1]
    gates = dict(
        iou=iou >= limits.min_iou,
        boundary_p95=p95 <= limits.max_boundary_p95_px,
        boundary_max=maximum <= limits.max_boundary_px,
        excess=excess_fraction <= limits.max_excess_fraction,
        missing=missing_fraction <= limits.max_missing_fraction,
        frame_edges=not any(clipped.values()),
        roi=not any(outside.values()),
    )
    result.update(
        status="pass" if all(gates.values()) else "fail",
        gates=gates,
        iou=iou,
        boundary_p95_px=p95,
        boundary_max_px=maximum,
        boundary_p95_scaled=p95 / scale,
        boundary_max_scaled=maximum / scale,
        centroid_delta_px=centroid_delta.tolist(),
        excess_fraction=excess_fraction,
        missing_fraction=missing_fraction,
    )
    return result


def _point(
    candidate: Data, target: Target, art_pin: Pin, size: tuple[int, int], scale: float, part_id: int
) -> Data:
    x, y = target.xy
    if not (0 <= x < size[0] and 0 <= y < size[1]):
        raise ValueError("Artwork landmark must be inside the fixed canvas")
    exception = target.exaggeration
    if exception and exception.artwork_sha256 != art_pin.sha256:
        raise ValueError("Exaggeration approval belongs to different artwork")
    if not candidate.get("in_frame"):
        return dict(status="fail", reason="projected point is clipped", projection=candidate)
    delta = np.asarray(candidate["xy"]) - target.xy
    error = float(np.linalg.norm(delta))
    row = dict(
        status="pass" if error <= target.max_error_px else "fail",
        projection=candidate,
        target=target.xy,
        delta_px=delta.tolist(),
        error_px=error,
        error_scaled=error / scale,
    )
    if exception:
        residual = float(np.linalg.norm(delta - exception.delta_px))
        row.update(
            status="pass" if residual <= exception.tolerance_px else "fail",
            standard_status=row["status"],
            exception=exception.model_dump(),
            exception_residual_px=residual,
        )
    hit = candidate["first_hit"]
    if not hit:
        row.update(status="unverified", reason="No first surface at projected landmark")
    elif hit["part_id"] != part_id:
        row.update(status="fail", reason="Different part occludes projected landmark")
    elif candidate["kind"] == "surface":
        depth_error = abs(hit["depth_bu"] - candidate["depth"])
        row["surface_depth_error_bu"] = depth_error
        if depth_error > target.max_surface_depth_error_bu:
            row.update(status="fail", reason="Landmark does not lie on the visible part surface")
    return row


def _preview(folder: Path, art: np.ndarray, cg: np.ndarray) -> Data:
    rgb = np.zeros((*art.shape, 3), dtype=np.uint8)
    rgb[art & cg] = (190, 190, 190)
    rgb[art & ~cg] = (255, 90, 120)
    rgb[cg & ~art] = (60, 220, 240)
    path = folder.with_suffix(".png")
    Image.fromarray(rgb).save(path)
    ys, xs = np.nonzero(art | cg)
    if len(xs):
        box = (
            max(0, int(xs.min()) - 4),
            max(0, int(ys.min()) - 4),
            min(art.shape[1], int(xs.max()) + 5),
            min(art.shape[0], int(ys.max()) + 5),
        )
        Image.fromarray(rgb).crop(box).save(folder.with_name(folder.name + "-crop.png"))
        return dict(overlay=path.name, crop=list(box))
    return dict(overlay=path.name, crop=None)


def _statuses(values: list[str]) -> str:
    if not values or "unverified" in values:
        return "unverified" if "fail" not in values else "fail"
    return "pass" if set(values) <= {"pass", "not_applicable"} else "fail"


def _view(
    spec: View,
    meta: Data,
    labels: np.ndarray,
    isolated: dict[str, np.ndarray],
    ids: dict[str, int],
    masks: dict[Path, np.ndarray],
    root: Path,
    out: Path,
    scale: float,
) -> Data:
    rows = {}
    for name, part in spec.parts.items():
        cg = labels == ids[name]
        if part.visibility == "not_applicable":
            rows[name] = dict(status="not_applicable", candidate_pixels=int(cg.sum()))
            continue
        if part.visibility == "hidden":
            # A genuinely hidden part occupies in-frame pixels when blockers are removed.
            n = int(isolated[name].sum())
            rows[name] = dict(
                status="fail" if cg.any() else "pass" if n else "unverified",
                visibility=part.visibility,
                isolated_pixels=n,
                candidate_pixels=int(cg.sum()),
            )
            continue
        assert part.mask is not None
        art = masks[(root / part.mask.path).resolve()]
        row = _geometry(art, cg, part, scale)
        if part.visibility == "partial":
            row["isolated_pixels"] = n = int(isolated[name].sum())
            if n <= row["candidate_pixels"]:
                row["status"] = "fail"
        row.update(visibility=part.visibility, artwork_mask=part.mask.model_dump())
        row["landmarks"] = points = {
            key: _point(
                meta["landmarks"][key],
                target,
                spec.artwork,
                tuple(art.shape[::-1]),
                scale,
                ids[name],
            )
            for key, target in part.landmarks.items()
        }
        row["status"] = _statuses([row["status"], *(p["status"] for p in points.values())])
        (out / name).mkdir()
        evidence = _preview(out / name / "overlay", art, cg)
        row.update(evidence, overlay=f"{name}/{evidence['overlay']}")
        rows[name] = row
    orders = {}
    for name, spec_order in spec.order.items():
        region = masks[(root / spec_order.region.path).resolve()]
        n = int(region.sum())
        front = int((region & (labels == ids[spec_order.front])).sum())
        back = int((region & (labels == ids[spec_order.back])).sum())
        overlap = int((region & isolated[spec_order.front] & isolated[spec_order.back]).sum())
        passed = n and (
            overlap == n
            and front / n >= spec_order.min_front_fraction
            and back / n <= spec_order.max_back_fraction
        )
        orders[name] = dict(
            status="pass" if passed else "fail" if n else "unverified",
            front_pixels=front,
            back_pixels=back,
            other_pixels=n - front - back,
            overlap_support_pixels=overlap,
            region=spec_order.region.model_dump(),
        )
    status = _statuses([r["status"] for r in [*rows.values(), *orders.values()]])
    return dict(
        status=status,
        role=spec.role,
        artwork=spec.artwork.model_dump(),
        camera=meta["camera"],
        parts=rows,
        depth_order=orders,
    )


def _pinned(root: Path, pin: Pin) -> Path:
    path = (root / pin.path).resolve(strict=True)
    if sha256(path) != pin.sha256:
        raise ValueError(f"Alignment pin mismatch: {pin.path}")
    return path


def _capture(src: Path, request: Data, out: Path) -> Data:
    work = out / "_capture"
    work.mkdir()
    save(work / "input.json", request)
    worker = Path(__file__).with_name("cut_alignment_blender.py")
    cmd = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        str(src),
        *blender_worker(worker, str(work / "input.json")),
    ]
    with (out / "blender.log").open("x") as log:
        proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=600, cwd=work)
    if proc.returncode:
        raise ValueError(
            "Blender alignment capture failed: " + (out / "blender.log").read_text()[-1800:]
        )
    return read_json(work / "capture.json")


def measure(
    root: Path,
    out: Path,
    spec: Alignment,
    *,
    fps: int,
    frame: int,
    phase: Data | None = None,
) -> Data:
    """Produce and consume evidence in one transaction; external masks cannot replace CG."""
    out.mkdir()
    src = _pinned(root, spec.source)
    if src.suffix.lower() != ".blend":
        raise ValueError("Alignment source must be a saved Blender file")
    pins = [spec.source]
    masks = {}
    canvas = tuple(spec.canvas)
    for view in spec.views.values():
        pins.append(view.artwork)
        _png(_pinned(root, view.artwork), canvas)
        refs = [p.mask for p in view.parts.values() if p.mask] + [
            o.region for o in view.order.values()
        ]
        for pin in refs:
            path = _pinned(root, pin)
            if path not in masks:
                masks[path] = _mask(path, canvas)
            pins.append(pin)
    request = spec.model_dump()
    request.update(frame=frame + spec.blender_frame_offset, fps=fps)
    meta = _capture(src, request, out)
    if (
        (meta["frame"], meta["fps"], meta["canvas"], meta["scene"])
        != (request["frame"], fps, spec.canvas, spec.scene)
        or not math.isclose(meta["subframe"], spec.subframe, abs_tol=1e-7)
        or meta["source_sha256"] != spec.source.sha256
        or set(meta["views"]) != set(spec.views)
    ):
        raise ValueError("Unexpected Blender capture identity/time")
    ids = {name: i for i, name in enumerate(sorted(spec.bindings), 1)}
    rows = {}
    masks_out = out / "_capture"
    for name, view in spec.views.items():
        info = meta["views"][name]
        if info["camera"]["name"] != view.camera:
            raise ValueError(f"Unexpected Blender camera in view {name}")
        path = masks_out / f"{name}.npz"
        if sha256(path) != info["mask_sha256"]:
            raise ValueError(f"Changed Blender candidate mask in {name}")
        with np.load(path, allow_pickle=False) as captured:
            labels = captured["labels"]
            if labels.shape != canvas[::-1] or labels.dtype != np.uint16 or labels.max() > len(ids):
                raise ValueError(f"Invalid Blender candidate mask in {name}")
            names = {
                p for p, part in view.parts.items() if part.visibility in {"hidden", "partial"}
            }
            for order in view.order.values():
                names.update((order.front, order.back))
            if set(captured.files) != {"labels", *(f"isolated_{p}" for p in names)}:
                raise ValueError(f"Missing or extra Blender isolated masks in {name}")
            isolated = {key: captured[f"isolated_{key}"] for key in names}
            if any(a.shape != labels.shape or a.dtype != np.bool_ for a in isolated.values()):
                raise ValueError(f"Invalid Blender isolated masks in {name}")
            folder = out / name
            folder.mkdir()
            rows[name] = _view(
                view, info, labels, isolated, ids, masks, root, folder, spec.scale_px
            )
            rows[name]["candidate_mask_sha256"] = info["mask_sha256"]
    for pin in pins:
        _pinned(root, pin)
    production = next(name for name, view in spec.views.items() if view.role == "production")
    prod_camera = meta["views"][production]["camera"]
    forward = np.asarray(prod_camera["forward"])
    center = np.asarray(prod_camera["center"])
    angles = {}
    baselines = {}
    required = []
    for name, view in spec.views.items():
        angle = float(
            np.degrees(
                np.arccos(
                    np.clip(
                        np.dot(forward, meta["views"][name]["camera"]["forward"]),
                        -1,
                        1,
                    )
                )
            )
        )
        angles[name] = angle
        camera = meta["views"][name]["camera"]
        baseline = baselines[name] = float(np.linalg.norm(center - camera["center"]))
        if view.role != "diagnostic":
            reason = None
            if name != production:
                if angle < spec.min_angle_degrees:
                    reason = "Required camera does not add a sufficiently distinct angle"
                elif "PERSP" in {camera["projection"], prod_camera["projection"]} and (
                    baseline < spec.min_perspective_baseline_bu
                ):
                    reason = "Required perspective view has no independent camera center"
            if reason:
                if rows[name]["status"] != "fail":
                    rows[name]["status"] = "unverified"
                rows[name]["camera_reason"] = reason
                required.append("unverified")
            required.append(rows[name]["status"])
    return dict(
        status=_statuses(required),
        frame=spec.frame,
        candidate_frame=frame,
        phase=phase,
        source=spec.source.model_dump(),
        scene=spec.scene,
        character=spec.character,
        capture={k: v for k, v in meta.items() if k != "views"},
        view_angle_degrees=angles,
        camera_baseline_bu=baselines,
        part_ids=ids,
        views=rows,
        director_approval="pending",
    )
