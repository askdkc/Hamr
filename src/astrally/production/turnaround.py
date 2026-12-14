"""Reproject a single saved surface into every full-length design view."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import Field

from astrally.direct.shot import Asset
from astrally.harness.runner import _mesh
from astrally.movie.project import Name, Record, Sha, read_json, sha256

from .board import TURNAROUND, TurnaroundBoard, checked, write_once
from .fit import INITIAL_TARGET
from .overlay import _still
from .volume import View, foreground


class Part(Record):
    mesh: Asset
    color: list[int] = Field(min_length=3, max_length=3)
    views: dict[Name, View]


class Assembly(Record):
    version: Literal["astrally.reconstructed-assembly/1"]
    pin: Sha
    board_sha256: Sha
    subjects: dict[Name, Part]


def check_views(actor, sheets, views):
    for direction, expected in TURNAROUND.items():
        key = getattr(sheets, direction)
        view = views.get(key)
        if view is None:
            raise ValueError(f"{actor}: missing {direction} camera ({key})")
        distance = abs((view.azimuth - expected + 180) % 360 - 180)
        if view.crop or distance >= 22.5 or abs(view.elevation) >= 22.5:
            raise ValueError(f"{actor}.{direction}: expected a full view near {expected} degrees")


def full_mask(actor, panel, view, root):
    mask = foreground(view, _still(panel.image.resolve(root)))
    if any((edge > 0.5).any() for edge in (mask[0], mask[-1], mask[:, 0], mask[:, -1])):
        raise ValueError(f"{actor}.{panel.id}: expected a full silhouette with margin")
    return mask


def _silhouette(folder, reference):
    with Image.open(folder / "coverage.png") as coverage:
        actual = np.asarray(coverage, dtype=float) / 255
    colors = np.array([[81, 96, 111], [255, 127, 104], [75, 189, 254]])
    layers = np.stack(
        [
            np.minimum(reference, actual),
            np.maximum(reference - actual, 0),
            np.maximum(actual - reference, 0),
        ],
        axis=-1,
    )
    Image.fromarray(np.rint(layers @ colors).astype("uint8")).save(folder / "silhouette.png")


def _sheet(folder, actor, rows, panels, root):
    canvas = Image.new("RGB", (1040, 110 + 8 * 211), "#15191f")
    try:
        font = ImageFont.load_default(size=17)
    except TypeError:
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(canvas)
    draw.text((15, 16), actor + "  /  Eight-view comparison", font=font, fill="white")
    draw.text((605, 16), "Missing in CG", font=font, fill="#ff7f68")
    draw.text((821, 16), "Extra in CG", font=font, fill="#4bbdfe")
    for i, label in enumerate(("Artwork", "CG", "50% overlay", "Silhouette")):
        draw.text((271 + 216 * i, 70), label, anchor="mm", font=font, fill="#abbac9")
    for i, (direction, row) in enumerate(rows.items()):
        key = row["panel"]
        y = 96 + i * 211
        draw.line((12, y, 1028, y), fill="#3c444e")
        draw.text((15, y + 62), direction.replace("_", " ").title(), font=font, fill="white")
        draw.text((15, y + 87), f"{row['azimuth']:g} deg", font=font, fill="#abbac9")
        verdict = "PASS" if row["passed"] else "FAIL"
        draw.text(
            (15, y + 112),
            f"{row['score']:.2%}  {verdict}",
            font=font,
            fill="#70e1bf" if row["passed"] else "#ff9788",
        )
        for j, path in enumerate(
            (
                panels[key].image.resolve(root),
                folder / f"{key}.png",
                folder / key / "overlay-50.png",
                folder / key / "silhouette.png",
            )
        ):
            image = _still(path)
            scale = min(200 / image.width, 195 / image.height)
            size = tuple(max(1, round(n * scale)) for n in image.size)
            image = image.resize(size, Image.Resampling.LANCZOS)
            canvas.paste(
                image,
                (171 + 216 * j + (200 - image.width) // 2, y + (211 - image.height) // 2),
                image,
            )
    canvas.save(folder / "turnaround.png")


def _evaluate(actor, part, sheets, panels, root, assembly, folder):
    from .reconstruct import _capture

    check_views(actor, sheets, part.views)
    mesh = part.mesh.resolve(assembly.parent)
    _mesh(mesh)
    views = {getattr(sheets, d): part.views[getattr(sheets, d)] for d in TURNAROUND}
    masks = {key: full_mask(actor, panels[key], view, root) for key, view in views.items()}
    folder.mkdir()
    measured, _ = _capture(folder, read_json(mesh), views, masks, part.color, panels, root)
    part.mesh.resolve(assembly.parent)
    rows = {}
    for direction in TURNAROUND:
        key = getattr(sheets, direction)
        row = measured[key]
        _silhouette(folder / key, masks[key])
        rows[direction] = dict(
            panel=key,
            azimuth=views[key].azimuth,
            elevation=views[key].elevation,
            passed=row["score"] >= INITIAL_TARGET,
            **row,
        )
    _sheet(folder, actor, rows, panels, root)
    weakest = min(rows, key=lambda k: rows[k]["score"])
    return dict(
        mesh_sha256=part.mesh.sha256,
        views=rows,
        weakest=weakest,
        minimum=rows[weakest]["score"],
        below_target=[d for d, r in rows.items() if not r["passed"]],
        sheet=f"{actor}/turnaround.png",
    )


def verify_turnaround(lock: Path, source: Path, out: Path, *, reuse=False):
    state = checked(lock)
    design = state.board
    if not isinstance(design, TurnaroundBoard) or not design.cast:
        raise ValueError("Eight-view verification requires a version 3 board with a cast")
    digest = sha256(source)
    assembly = Assembly.model_validate(read_json(source))
    if assembly.board_sha256 != state.digest or assembly.subjects.keys() != design.cast.keys():
        raise ValueError("Turnaround requires the same locked artwork and complete cast")
    if out.is_symlink() or (out.exists() and not reuse):
        raise ValueError("Use a fresh turnaround output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    panels = {p.id: p for p in design.panels}
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        subjects = {
            name: _evaluate(
                name, assembly.subjects[name], sheets, panels, lock.parent, source, stage / name
            )
            for name, sheets in design.cast.items()
        }
        if sha256(source) != digest or checked(lock).digest != state.digest:
            raise ValueError("Turnaround inputs changed during verification")
        report = dict(
            version="astrally.turnaround/1",
            board_sha256=state.digest,
            source_sha256=digest,
            subjects=subjects,
            threshold=INITIAL_TARGET,
            passed=all(not s["below_target"] for s in subjects.values()),
            art_approved=False,
        )
        write_once(stage / "report.json", report)
        if out.exists():
            for file in stage.rglob("*"):
                if file.is_file() and sha256(file) != sha256(out / file.relative_to(stage)):
                    raise ValueError("Turnaround evidence changed")
        else:
            stage.rename(out)
    return dict(report, report=str(out / "report.json"))
