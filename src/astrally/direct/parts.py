"""Split a pinned character drawing into independently bound, editable RGBA layers."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import numpy as np
from PIL import Image, ImageDraw
from pydantic import Field

from astrally.movie.project import Approved, Name, Record, Text, read_json, sha256

from .backends import Data, save
from .pose import Frame, Point
from .rife import CharacterGuide, _png


class Part(Record):
    name: Name
    joint: Name
    pivot: Point
    polygon: list[Point] = Field(default_factory=list)
    # Only registered, approved hidden pixels. A proposal is never promoted by extraction.
    backing: Approved | None = None
    behind: list[Name] = Field(default_factory=list)


class Sheet(Record):
    guide: Text
    frame: Frame
    parts: list[Part] = Field(min_length=2, max_length=256)


def _ownership(sheet: Sheet, size: tuple[int, int]) -> np.ndarray:
    labels = Image.new("I", size)
    names = [p.name for p in sheet.parts]
    if "mergedimage" in names or len(set(names)) != len(names) or sheet.parts[0].polygon:
        raise ValueError("Use unique parts and a polygon-free base")
    for i, part in enumerate(sheet.parts):
        if i:
            if len(part.polygon) < 3:
                raise ValueError(f"Expected polygon for {part.name}")
            ImageDraw.Draw(labels).polygon([tuple(point) for point in part.polygon], fill=i)
        if set(part.behind) - set(names[i + 1 :]) or bool(part.behind) != bool(part.backing):
            raise ValueError(f"Name the foreground parts covering the backing for {part.name}")
    return np.asarray(labels)


def _export(sheet: Sheet, source: Image.Image, root: Path, work: Path, pins: dict) -> Data:
    labels = _ownership(sheet, source.size)
    pixels = np.asarray(source)
    active = pixels[:, :, 3] > 0
    assembly = Image.new("RGBA", source.size)
    layers = []
    bones = []
    tree = ET.Element("image", w=str(source.width), h=str(source.height), version="0.0.3")
    stack = ET.SubElement(tree, "stack")
    names = [p.name for p in sheet.parts]
    for i, part in enumerate(sheet.parts):
        visible = (labels == i) & active
        if not visible.any():
            raise ValueError(f"Empty part: {part.name}")
        layer = np.zeros_like(pixels)
        layer[visible] = pixels[visible]
        hidden = 0
        if part.backing:
            path = root / part.backing.path
            if pins.setdefault(path, part.backing.sha256) != part.backing.sha256:
                raise ValueError("Conflicting artwork pins")
            backing = _png(path, source.size)
            if backing.mode != "RGBA":
                raise ValueError("Use registered RGBA backings")
            values = np.asarray(backing)
            region = values[:, :, 3] > 0
            allowed = np.isin(labels, [names.index(n) for n in part.behind]) & active
            if not region.any() or (region & ~allowed).any():
                raise ValueError(f"Backing extends outside declared coverage: {part.name}")
            layer[region] = values[region]
            hidden = int(region.sum())
        im = Image.fromarray(layer)
        x, y, r, b = im.getbbox()
        tile = im.crop((x - 2, y - 2, r + 2, b + 2))
        x -= 2
        y -= 2
        path = work / (part.name + ".png")
        tile.save(path)
        loaded = _png(path)
        assembly.alpha_composite(loaded, (x, y))
        pivot = [part.pivot[0] - x, part.pivot[1] - y]
        layers.append(
            dict(
                name=part.name,
                xy=[x, y],
                size=tile.size,
                visible=int(visible.sum()),
                hidden=hidden,
                sha256=sha256(path),
                path=path.name,
            )
        )
        bones.append(
            dict(
                name=part.name,
                world_joint=part.joint,
                length=1,
                cels=[
                    dict(path=path.name, pivot=pivot, frame=sheet.frame, z=i, sha256=sha256(path))
                ],
            )
        )
        stack.insert(0, ET.Element("layer", name=part.name, src=path.name, x=str(x), y=str(y)))
    result = np.asarray(assembly)
    if not np.array_equal(result[:, :, 3], pixels[:, :, 3]) or not np.array_equal(
        result[active], pixels[active]
    ):
        raise ValueError("Backing changes visible bind pixels. Check partial alpha at the overlap")
    assembly.save(work / "mergedimage.png")
    with ZipFile(work / "layers.ora", "x") as archive:
        archive.writestr("mimetype", "image/openraster", compress_type=ZIP_STORED)
        archive.writestr("stack.xml", ET.tostring(tree, encoding="utf-8"))
        for name in [*(p["path"] for p in layers), "mergedimage.png"]:
            archive.write(work / name, name)
    save(work / "bindings.json", dict(bones=bones, review="pending"))
    return dict(layers=layers, visible_rgba_errors=0, alpha_errors=0, review="pending")


def command(args: argparse.Namespace) -> Data:
    out = args.out
    if out.exists() or out.is_symlink():
        raise FileExistsError("Use a fresh parts folder")
    root = args.recipe.parent
    pins = {args.recipe: sha256(args.recipe)}
    sheet = Sheet.model_validate(read_json(args.recipe))
    manifest = root / sheet.guide
    pins[manifest] = sha256(manifest)
    guide = CharacterGuide.model_validate(read_json(manifest))
    matches = [k for k in guide.ideals if k.frame == sheet.frame]
    if len(matches) != 1:
        raise ValueError("Select exactly one approved drawing")
    key = matches[0]
    path = manifest.parent / key.path
    pins[path] = key.sha256
    source = _png(path)
    if source.mode != "RGBA" or source.getchannel("A").getextrema()[0]:
        raise ValueError("Expected a transparent character drawing")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        report = _export(sheet, source, root, work, pins)
        for p, digest in pins.items():
            if p.is_symlink() or sha256(p) != digest:
                raise ValueError(f"Changed or linked artwork: {p}")
        save(
            work / "report.json",
            dict(
                **report,
                character=guide.character,
                source=key.model_dump(),
                size=source.size,
                recipe=sheet.model_dump(),
                guide_sha256=pins[manifest],
            ),
        )
        if out.exists() or out.is_symlink():
            raise FileExistsError("Use a fresh parts folder")
        os.rename(work, out)
    return dict(parts=len(sheet.parts), report=str(out / "report.json"), review="pending")
