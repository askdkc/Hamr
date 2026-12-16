"""Exact registered character comparisons for one immutable production revision."""

import struct
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageChops, ImageStat

from astrally.harness.comparison import similarity, similarity_from_moments
from astrally.movie.project import fingerprint, read_json, sha256
from astrally.scripts.compute import available, dispatch

from .board import TURNAROUND, Board, Lock, Panel, TurnaroundBoard, checked, write_once
from .line_detail import measure_lines
from .overlay import _still

INITIAL_TARGET = 0.90


def _metal_score(art, cg, bounds, device, *, structure_only=False):
    left, top, right, bottom = bounds
    w = right - left
    columns = (w + 7) // 8
    # Batch complete rows of 1024x256 tiles, retaining the receipt reduction order.
    stripe = max(1, 16384 // w) * 256
    total = 0.0
    blocks = overlap = coverage = 0
    for y in range(top, bottom, stripe):
        h = min(stripe, bottom - y)
        box = left, y, right, y + h
        count = columns * ((h + 7) // 8)
        a, b = (np.asarray(im if im.size == (w, h) else im.crop(box)) for im in (art, cg))
        data = dispatch(
            "fit_moments",
            a,
            b,
            struct.pack("2I", w, h),
            (count * 17,),
            np.uint32,
            count,
            device=device,
        )
        if data is None:
            return None
        if not structure_only:
            alpha = data[count * 15 :]
            overlap += int(alpha[::2].sum())
            coverage += int(alpha[1::2].sum())
        sums = data[: count * 15].reshape(-1, columns, 5, 3)
        for row in range(0, len(sums), 32):
            for col in range(0, columns, 128):
                tile = sums[row : row + 32, col : col + 128].reshape(-1, 5, 3)
                total += similarity_from_moments(tile) * len(tile)
        blocks += count
    if structure_only:
        return total / blocks
    return min(overlap / coverage, total / blocks)


def _initial_score(art: Image.Image, cg: Image.Image, *, device="auto") -> float:
    """Use the weaker of silhouette overlap and visible RGB structure."""
    if device not in ("auto", "cpu", "metal"):
        raise ValueError("Expected auto, cpu or metal")
    if art.size != cg.size:
        raise ValueError("Registration requires equal pixel dimensions")
    a, b = art.getchannel("A"), cg.getchannel("A")
    union = ImageChops.lighter(a, b)
    bounds = union.getbbox()
    if not bounds:
        raise ValueError("Empty reference and capture cannot establish a model fit")
    left, top, right, bottom = bounds
    area = (right - left) * (bottom - top)
    supported = art.mode == cg.mode == "RGBA" and area <= 24_000_000
    if device == "metal" and not supported:
        raise ValueError("Metal fit requires RGBA images up to 24 megapixels")
    if device == "metal" or (device == "auto" and supported and area >= 65536 and available()):
        score = _metal_score(art, cg, bounds, device)
        if score is not None:
            return score
    overlap = ImageStat.Stat(ImageChops.darker(a, b)).sum[0] / ImageStat.Stat(union).sum[0]
    return min(overlap, visible_similarity(art, cg, bounds))


def visible_similarity(art, cg, bounds):
    """SSIM of composited pixels on black, with a shared crop and bounded memory."""
    left, top, right, bottom = bounds
    total = 0.0
    blocks = 0
    for y in range(top, bottom, 256):
        for x in range(left, right, 1024):
            box = (x, y, min(x + 1024, right), min(y + 256, bottom))
            pair = []
            for image in (art, cg):
                tile = image.crop(box)
                visible = Image.new("RGB", tile.size)
                visible.paste(tile, mask=tile.getchannel("A"))
                pair.append(visible)
            count = ((pair[0].width + 7) // 8) * ((pair[0].height + 7) // 8)
            total += similarity(*pair, device="cpu") * count
            blocks += count
    return total / blocks


def _compare(root: Path, panel: Panel, capture: Path, out: Path | None, *, device="auto") -> dict:
    art = _still(panel.image.resolve(root))
    digest = sha256(capture)
    if digest == panel.image.sha256 or capture.is_symlink():
        raise ValueError(f"{panel.id}: supply an independent CG capture")
    with Image.open(capture) as image:
        if image.format != "PNG" or image.mode != "RGBA":
            raise ValueError(f"{panel.id}: expected an RGBA PNG")
    cg = _still(capture)
    if sha256(capture) != digest:
        raise ValueError(f"{panel.id}: capture changed during comparison")
    if art.size != cg.size:
        raise ValueError(f"{panel.id}: registration requires equal pixel dimensions")
    # RGBA.getbbox() defaults to alpha only. Count changes in any of the four channels.
    delta = ImageChops.difference(art, cg)
    mask = delta.getchannel(0)
    for channel in range(1, 4):
        mask = ImageChops.lighter(mask, delta.getchannel(channel))
    count = sum(mask.histogram()[1:])
    score = _initial_score(art, cg, device=device)
    detail = measure_lines(art, cg, device)
    if out is not None:
        out.mkdir()
        mask.point(lambda x: 255 if x else 0).save(out / "difference.png")
        cg.putalpha(cg.getchannel("A").point(lambda x: (x + 1) // 2))
        Image.alpha_composite(art, cg).save(out / "overlay-50.png")
    return {
        "similarity": score,
        "line_detail": detail,
        "capture_sha256": digest,
        "different_pixels": count,
        "bounds": list(mask.getbbox()) if count else None,
    }


def _report(
    state: Lock, root: Path, source: Path, review: Path | None = None, *, device="auto"
) -> dict:
    design = state.board
    if not isinstance(design, Board) or not design.cast:
        raise ValueError("character fit requires a version 2 or 3 board with a cast")
    revision = sha256(source)
    folder = source.with_name(source.name + ".fit")
    panels = {p.id: p for p in design.panels}
    results = {}
    for sheets in design.cast.values():
        for key in sheets.model_dump().values():
            results[key] = _compare(
                root,
                panels[key],
                folder / f"{key}.png",
                review / key if review else None,
                device=device,
            )
    if sha256(source) != revision:
        raise ValueError("source changed during character fit")
    scores = {
        key: min(row["similarity"], row["line_detail"]["score"]) for key, row in results.items()
    }
    extra = {}
    if isinstance(design, TurnaroundBoard):
        for actor, sheets in design.cast.items():
            for direction in TURNAROUND:
                results[getattr(sheets, direction)].update(actor=actor, direction=direction)
        if design.quality:
            from .quality import evaluate

            extra["quality"] = evaluate(state, root, source, results, device=device)
            if extra["quality"]["source_sha256"] != revision:
                raise ValueError("source changed during character quality checks")
            for key, row in extra["quality"]["panels"].items():
                crops = row["checks"]["regions"].get("crops", {})
                for crop in crops.values():
                    scores[key] = min(scores[key], crop["score"])
    ordered = sorted(scores, key=scores.get)
    below = [key for key in ordered if scores[key] < INITIAL_TARGET]
    return {
        **extra,
        "initial_fit": dict(
            threshold=INITIAL_TARGET,
            minimum=scores[ordered[0]],
            weakest=ordered[0],
            below_target=below,
            passed=not below,
        ),
        "version": "astrally.character-fit/1",
        "board_sha256": state.digest,
        "source_sha256": revision,
        "panels": results,
        "exact": all(row["different_pixels"] == 0 for row in results.values()),
        "art_approved": False,
    }


def measure(lock: Path, source: Path, *, device="auto") -> dict:
    state = checked(lock)
    folder = source.with_name(source.name + ".fit")
    review = folder / "review"
    if review.exists():
        raise ValueError("review exists, capture the next revision in a fresh directory")
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        result = _report(state, lock.parent, source, stage, device=device)
        write_once(stage / "fit.json", result)
        stage.rename(review)
    return result


def require_fit(state: Lock, root: Path, source: Path) -> dict:
    if not isinstance(state.board, Board) or not state.board.cast:
        return {}
    receipt = source.with_name(source.name + ".fit") / "review" / "fit.json"
    if not receipt.is_file():
        raise ValueError(f"missing character fit, run astrally board fit for {source.name}")
    actual = _report(state, root, source)
    stored = read_json(receipt)
    # Keep existing exact-fit receipts and their review hashes valid.
    if all("line_detail" not in p for p in stored["panels"].values()):
        for row in actual["panels"].values():
            row.pop("line_detail")
        for row in actual.get("quality", {}).get("panels", {}).values():
            row["checks"].pop("line_detail", None)
            for crop in row["checks"]["regions"].get("crops", {}).values():
                crop.pop("line_detail", None)
                crop.pop("ssim", None)
    if "initial_fit" not in stored:
        actual.pop("initial_fit")
        for row in actual["panels"].values():
            row.pop("similarity")
    if not actual["exact"] or stored != actual:
        raise ValueError("character fit differs or is stale, repair and recapture all views")
    if "quality" in actual and not actual["quality"]["passed"]:
        raise ValueError(
            "character quality failed or is incomplete, repair and recapture all views"
        )
    return {"character_fit_sha256": fingerprint(actual)}
