"""Local artist review of a registered subject pass. Never modifies a take or board."""

from __future__ import annotations

import shutil
from html import escape
from pathlib import Path
from string import Template

from PIL import Image

from astrally.movie.project import read_json, sha256

from .board import checked, write_once

VERSION = "astrally.overlay/1"


def _reference(source: Path, panel_id: str | None) -> tuple[Path, dict, list[str]]:
    if panel_id is None:
        return source, {"reference_sha256": sha256(source)}, []
    state = checked(source)
    for panel in state.board.panels:
        if panel.id == panel_id:
            target = {
                "board_sha256": state.digest,
                "panel": panel.id,
                "reference_sha256": panel.image.sha256,
            }
            return panel.image.resolve(source.parent), target, panel.preserve
    raise ValueError(f"unknown board panel: {panel_id}")


def _still(path: Path, *, subject: bool = False) -> Image.Image:
    with Image.open(path, formats=("PNG", "JPEG", "WEBP")) as image:
        if getattr(image, "n_frames", 1) != 1 or image.width * image.height > 24_000_000:
            raise ValueError(f"{path.name}: expected one still up to 24 megapixels")
        if image.getexif().get(274, 1) != 1:
            raise ValueError(f"{path.name}: register upright pixels before comparison")
        if subject:
            if image.format != "PNG" or image.mode != "RGBA":
                raise ValueError(f"{path.name}: expected a transparent RGBA PNG")
            low, high = image.getchannel("A").getextrema()
            if low != 0 or high == 0:
                raise ValueError(f"{path.name}: need clear background and visible subject")
        pixels: Image.Image = image.convert("RGBA")
        return pixels


def _copy(source: Path, dest: Path, digest: str) -> None:
    with source.open("rb") as src, dest.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    if sha256(dest) != digest:
        raise ValueError(f"changed image: {source.name}")


def compare(
    source: Path,
    render: Path,
    out: Path,
    panel: str | None = None,
    previous: Path | None = None,
) -> dict:
    reference, target, preserve = _reference(source, panel)
    digest = sha256(render)
    if target["reference_sha256"] == digest:
        raise ValueError("the render cannot be its own reference")
    prior = None
    if previous is not None:
        receipt = read_json(previous / "review.json")
        if receipt.get("version") != VERSION or receipt.get("target") != target:
            raise ValueError("previous review has a different target")
        prior = sha256(previous / "render.png")
        if receipt.get("render_sha256") != prior:
            raise ValueError("previous render changed")

    art = _still(reference)
    cg = _still(render, subject=True)
    if art.size != cg.size:
        raise ValueError(f"registration requires equal pixel dimensions: {art.size} vs {cg.size}")
    if previous is not None and _still(previous / "render.png", subject=True).size != art.size:
        raise ValueError("previous render has different pixel dimensions")

    out.mkdir(parents=True)
    _copy(render, out / "render.png", digest)
    if previous is not None and prior is not None:
        _copy(previous / "render.png", out / "previous.png", prior)
    if sha256(reference) != target["reference_sha256"]:
        raise ValueError("reference changed during comparison")
    art.save(out / "reference.png")
    # Match source-over at half layer opacity, including partially covered hair tips.
    cg.putalpha(cg.getchannel("A").point(lambda a: (a + 1) // 2))
    Image.alpha_composite(art, cg).save(out / "overlay-50.png")

    template = Template(Path(__file__).with_name("overlay.html").read_text(encoding="utf-8"))
    page = template.substitute(
        title=escape(panel or reference.name),
        render=escape(render.name),
        width=art.width,
        height=art.height,
        preserve=escape(" · ".join(preserve)),
        previous="true" if previous else "false",
    )
    (out / "index.html").write_text(page, encoding="utf-8")
    result = {
        "version": VERSION,
        "target": target,
        "size": list(art.size),
        "render_sha256": digest,
        "previous_sha256": prior,
        "art_approved": False,
    }
    write_once(out / "review.json", result)
    return {**result, "viewer": str(out / "index.html")}
