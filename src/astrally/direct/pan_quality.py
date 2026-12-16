"""Forward horizontal travel in a decoded background layer, in source pixels."""

from __future__ import annotations

from pathlib import Path
from statistics import median
from typing import Annotated, Literal

from pydantic import Field

from astrally.movie.project import Record, Sha, Text, sha256

from .backends import Data

Region = Annotated[list[int], Field(min_length=4, max_length=4)]
_GRID = [(x, y) for x in range(60, 631, 85) for y in range(25, 372, 57)]
_SIZE = (768, 432)


class Exclusion(Record):
    start: int
    end: int = Field(alias="endExclusive")
    reason: Text


class Pan(Record):
    file: Text
    sha256: Sha | None = None
    source_start: int = Field(default=0, ge=0)
    expected: Literal["left", "right"]
    roi: Region | None = None
    mirrored: bool = False
    exclude: list[Exclusion] = Field(default_factory=list)
    radius: int = Field(default=55, ge=1, le=60)
    min_contrast: float = Field(default=6, ge=0, le=255)
    min_score: float = Field(default=0.86, gt=0, lt=1)
    min_matches: int = Field(default=6, ge=1, le=len(_GRID))


def _pair(cv, previous, current, spec: Pan, scale: float) -> Data:
    offsets = []
    r = spec.radius
    for x, y in _GRID:
        target = previous[y : y + 45, x : x + 82]
        if target.std() <= spec.min_contrast:
            continue
        search = current[y - 12 : y + 57, x - r : x + 82 + r]
        scores = cv.matchTemplate(search, target, cv.TM_CCOEFF_NORMED)
        _, score, _, peak = cv.minMaxLoc(scores)
        if score <= spec.min_score:
            continue
        # Ignore neighbours on the same correlation peak. Only a spatially
        # separate peak in another direction makes the sign ambiguous.
        dx = peak[0] - r
        columns = scores.max(axis=0)
        columns[max(0, peak[0] - 1) : peak[0] + 2] = -1
        if dx > 0:
            columns[r + 1 :] = -1
        elif dx < 0:
            columns[:r] = -1
        if columns.max() >= score - 1e-5:
            continue
        offsets.append(dx)
    count = len(offsets)
    right = sum(x > 0 for x in offsets)
    left = sum(x < 0 for x in offsets)
    zero = count - left - right
    reason = None
    if count < spec.min_matches:
        reason = "insufficient_matches"
    elif max(left, right, zero) * 2 <= count:
        reason = "no_majority"
    dx_px = None if reason else median(offsets) * scale
    return dict(
        patches=len(_GRID),
        matches=count,
        right_fraction=right / count if count else None,
        dx_px=dx_px,
        reason=reason,
    )


def _summary(pairs: list[Data], expected: str) -> Data:
    measured = [p for p in pairs if p["reason"] != "excluded"]
    values = [p["dx_px"] for p in measured if p["dx_px"] is not None]
    wrong = [p["frame"] for p in measured if p["direction"] not in (expected, "unknown")]
    unknown = len(measured) - len(values)
    return dict(
        status="fail" if wrong else "unknown" if unknown or not values else "pass",
        pairs=len(pairs),
        excluded=len(pairs) - len(measured),
        right=sum(x > 0 for x in values),
        left=sum(x < 0 for x in values),
        zero=values.count(0),
        unknown=unknown,
        median_dx_px=median(values) if values else None,
        min_matches=min((p["matches"] for p in measured), default=None),
        mismatched_frames=wrong,
    )


def measure(root: Path, spec: Pan, start: int, end: int, fps: int) -> Data:
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Pan checks require the astrally[motion] OpenCV extra") from exc

    if end - start < 2:
        raise ValueError("Pan checks require at least two frames")
    skip = set()
    for span in spec.exclude:
        if not start <= span.start < span.end <= end:
            raise ValueError("Pan exclusion outside cut")
        skip.update(range(span.start, span.end))
    path = (root / spec.file).resolve(strict=True)
    digest = sha256(path)
    if spec.sha256 and digest != spec.sha256:
        raise ValueError(f"Changed background clip: {path}")
    capture = cv2.VideoCapture(str(path))
    pairs = []
    previous = None
    try:
        if not capture.isOpened() or not abs(capture.get(cv2.CAP_PROP_FPS) - fps) <= 1e-3:
            raise ValueError(f"Cannot decode at requested {fps} fps: {path}")
        if spec.source_start and not capture.set(cv2.CAP_PROP_POS_FRAMES, spec.source_start):
            raise ValueError(f"Cannot seek to frame {spec.source_start}: {path}")
        if capture.get(cv2.CAP_PROP_POS_FRAMES) != spec.source_start:
            raise ValueError(f"Unexpected source frame after seek: {path}")
        for frame in range(start, end):
            ok, pixels = capture.read()
            if not ok:
                raise ValueError(f"Missing frame {frame}: {path}")
            if frame == start:
                height, width = pixels.shape[:2]
                x, y, w, h = spec.roi or [0, 0, width, height]
                if min(x, y) < 0 or min(w, h) < 32 or x + w > width or y + h > height:
                    raise ValueError("Expected a pan ROI inside the frame, at least 32x32")
            elif pixels.shape[:2] != (height, width):
                raise ValueError("Background dimensions changed")
            roi = pixels[y : y + h, x : x + w]
            small = cv2.resize(roi, _SIZE, interpolation=cv2.INTER_AREA)
            current = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            if previous is not None:
                if frame in skip or frame - 1 in skip:
                    row = dict(reason="excluded", dx_px=None, matches=0, right_fraction=None)
                else:
                    row = _pair(cv2, previous, current, spec, w / _SIZE[0])
                dx = row["dx_px"]
                direction = "unknown"
                if dx is not None:
                    direction = "right" if dx > 0 else "left" if dx < 0 else "zero"
                pairs.append(
                    dict(
                        frame=frame,
                        source_frame=spec.source_start + frame - start,
                        direction=direction,
                        **row,
                    )
                )
            previous = current
    except cv2.error as exc:
        raise ValueError(f"Background decode or matching failed: {path}") from exc
    finally:
        capture.release()
    if sha256(path) != digest:
        raise ValueError(f"Background changed during analysis: {path}")
    return {
        **spec.model_dump(by_alias=True),
        "sha256": digest,
        "size": [width, height],
        "analysis_size": list(_SIZE),
        "opencv": cv2.__version__,
        "sign_convention": "previous to current, positive screen right, decoded pixels",
        "summary": _summary(pairs, spec.expected),
        "data": pairs,
    }
