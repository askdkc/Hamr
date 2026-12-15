"""Validate independent review records. Only the reviewers can judge the artwork."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import Field, FiniteFloat

from astrally.direct.shot import Asset
from astrally.movie.project import Name, Record, Sha, Text, read_json, sha256

from .board import TURNAROUND, TurnaroundSheets, inspect_still


class Candidate(Record):
    front: Asset
    three_quarter: Asset
    critique: Text


class Master(Record):
    version: Literal["astrally.character-master/1"]
    actor: Name
    creator: Text
    director: Text
    candidates: dict[Name, Candidate] = Field(min_length=2)
    selected: Name
    identity: Text
    face_and_expression: Text
    silhouette_and_costume: Text
    line_and_color: Text
    decision: Literal["accept", "reject"]

    def images(self):
        for candidate in self.candidates.values():
            yield candidate.front
            yield candidate.three_quarter

    def check(self, root: Path):
        if self.decision != "accept" or self.selected not in self.candidates:
            raise ValueError("no approved master, discard the design and restart")
        if self.creator.casefold() == self.director.casefold():
            raise ValueError("art director must be independent of the creator")
        seen = set()
        for image in self.images():
            inspect_still(image, root, self.actor, seen=seen)


class Projection(Record):
    image: Asset
    model_sha256: Sha
    pose: Text
    projection: Literal["orthographic"]
    azimuth: FiniteFloat
    elevation: Literal[0]
    roll: Literal[0]
    scale: FiniteFloat = Field(gt=0)
    target: list[FiniteFloat] = Field(min_length=3, max_length=3)


class Sheet(Record):
    version: Literal["astrally.character-sheet/1"]
    master: Asset
    model: Asset
    views: dict[Name, Projection]
    studies: dict[Name, Asset]
    reviewer: Text
    decision: Literal["accept", "reject"]
    identity_and_appeal: Text
    face_consistency: Text
    hair_construction: Text
    garment_construction: Text
    body_alignment: Text
    editability: Text
    native_detail: Text

    def images(self):
        return {**{k: v.image for k, v in self.views.items()}, **self.studies}

    def check(self, root: Path) -> Master:
        path = self.master.resolve(root)
        master = Master.model_validate(read_json(path))
        master.check(path.parent)
        if self.decision != "accept":
            raise ValueError("character sheet failed visual review")
        if self.reviewer.casefold() in {master.creator.casefold(), master.director.casefold()}:
            raise ValueError("visual QA must be independent of creator and director")
        source = self.model.resolve(root)
        if not source.stat().st_size or source.suffix.lower() in Image.registered_extensions():
            raise ValueError("expected a saved editable character model")
        if self.views.keys() != TURNAROUND.keys():
            raise ValueError("expected all eight named directions")
        if self.studies.keys() != TurnaroundSheets.model_fields.keys() - TURNAROUND.keys():
            raise ValueError("expected body_base and all four feature studies")
        images = self.images()
        seen = set()
        sizes = {key: inspect_still(image, root, key, seen=seen) for key, image in images.items()}
        front = self.views["front"]
        for key, view in self.views.items():
            if view.model_sha256 != self.model.sha256:
                raise ValueError(f"{key}: different model revision")
            if view.azimuth % 360 != TURNAROUND[key] % 360:
                raise ValueError(f"{key}: expected {TURNAROUND[key] % 360} degrees")
            if (view.pose, view.scale, view.target, sizes[key]) != (
                front.pose,
                front.scale,
                front.target,
                sizes["front"],
            ):
                raise ValueError(f"{key}: changed pose, scale, target or canvas")
        return master


def check_file(path: Path) -> dict:
    raw = read_json(path)
    if raw.get("version") == "astrally.character-master/1":
        master = Master.model_validate(raw)
        master.check(path.parent)
    else:
        master = Sheet.model_validate(raw).check(path.parent)
    return dict(
        actor=master.actor,
        selected=master.selected,
        review_sha256=sha256(path),
        evidence_valid=True,
        art_approved=False,
    )


def check_cast(board, root: Path) -> None:
    if board.character_art.keys() != board.cast.keys():
        raise ValueError("character_art must cover exactly the cast")
    panels = {p.id: p.image.sha256 for p in board.panels}
    for actor, ref in board.character_art.items():
        path = ref.resolve(root)
        sheet = Sheet.model_validate(read_json(path))
        master = sheet.check(path.parent)
        if master.actor != actor:
            raise ValueError(f"{actor}: wrong character master")
        for key, image in sheet.images().items():
            if image.sha256 != panels[getattr(board.cast[actor], key)]:
                raise ValueError(f"{actor}.{key}: panel differs from visual review")


def dependencies(ref: Asset, root: Path):
    """Walk review pins for a portable project archive."""
    yield ref, root
    path = ref.resolve(root)
    sheet = Sheet.model_validate(read_json(path))
    for asset in (sheet.master, sheet.model, *sheet.images().values()):
        yield asset, path.parent
    master = sheet.master.resolve(path.parent)
    for image in Master.model_validate(read_json(master)).images():
        yield image, master.parent
