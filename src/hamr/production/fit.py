"""Exact registered character comparisons for one immutable production revision."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops

from hamr.movie.project import fingerprint, read_json, sha256

from .board import Board, Lock, Panel, checked, write_once
from .overlay import _still


def _compare(root: Path, panel: Panel, capture: Path, out: Path | None) -> dict:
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
    if out is not None:
        out.mkdir()
        mask.point(lambda x: 255 if x else 0).save(out / "difference.png")
        cg.putalpha(cg.getchannel("A").point(lambda x: (x + 1) // 2))
        Image.alpha_composite(art, cg).save(out / "overlay-50.png")
    return {
        "capture_sha256": digest,
        "different_pixels": count,
        "bounds": list(mask.getbbox()) if count else None,
    }


def _report(state: Lock, root: Path, source: Path, review: Path | None = None) -> dict:
    design = state.board
    if not isinstance(design, Board) or not design.cast:
        raise ValueError("character fit requires a version 2 board with a cast")
    revision = sha256(source)
    folder = source.with_name(source.name + ".fit")
    panels = {p.id: p for p in design.panels}
    results = {}
    for sheets in design.cast.values():
        for key in sheets.model_dump().values():
            results[key] = _compare(
                root, panels[key], folder / f"{key}.png", review / key if review else None
            )
    if sha256(source) != revision:
        raise ValueError("source changed during character fit")
    return {
        "version": "astrally.character-fit/1",
        "board_sha256": state.digest,
        "source_sha256": revision,
        "panels": results,
        "exact": all(row["different_pixels"] == 0 for row in results.values()),
        "art_approved": False,
    }


def measure(lock: Path, source: Path) -> dict:
    state = checked(lock)
    folder = source.with_name(source.name + ".fit")
    review = folder / "review"
    if review.exists():
        raise ValueError("review exists, capture the next revision in a fresh directory")
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        result = _report(state, lock.parent, source, stage)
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
    if not actual["exact"] or read_json(receipt) != actual:
        raise ValueError("character fit differs or is stale, repair and recapture all views")
    return {"character_fit_sha256": fingerprint(actual)}
