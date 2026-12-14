"""An offline working copy of a verified light table and its chosen screening."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from astrally.movie.project import read_json, sha256

from . import runner, studio
from .contracts import World

_README = """Astrally Studio   /   {title}

Open Screening/index.html to watch the film, or play Screening/preview.mp4.
Open Light table/index.html to compare lighting and hear the same mix.
The frame strip is a set of samples. The film has the full motion.

The editable Blender scene is World.blend. The mix is Light table/deck/soundtrack.wav.
Keep each world.json beside its assets folder. For a new version, copy
Light table/deck to a fresh folder, edit world.json and directions.json there,
then run the installed Astrally CLI with Cycles Metal and FFmpeg.

    astrally world studio proof my-copy/world.json my-copy/directions.json study
    astrally world studio take study new-cut --look {look}
    astrally world studio verify new-cut

This is a technical preview. No production approval is included.
The original audit cache stays on the workstation. The ZIP includes the artist's
notes and authored assets. Check permissions before sharing.
"""


def _archive(files: dict[str, Path], target: Path, description: str) -> str:
    """Finish and check the archive before exposing it to Finder."""
    if target.suffix.lower() != ".zip":
        raise ValueError("the project archive must end in .zip")
    if os.path.lexists(target):
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp) / "project.zip"
        with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=5) as archive:
            archive.writestr("Read me.txt", description)
            for name, source in sorted(files.items()):
                if Path(name).is_absolute() or ".." in Path(name).parts or "\\" in name:
                    raise ValueError("invalid archive path")
                archive.write(runner._file(source), name)
        with ZipFile(path) as check:
            if check.testzip() is not None:
                raise ValueError("invalid project archive")
        digest = sha256(path)
        os.link(path, target)
        return digest


def pack(table: Path, take: Path, target: Path) -> dict[str, object]:
    """Ship only the editable inputs, proof files and named delivery files."""
    choice, d, selected = studio._read_table(table, None, take / "choice.json")
    if World.model_validate(read_json(take / "world.json")) != selected:
        raise ValueError("the screening does not use the chosen world")
    recorded, cut = studio._verified_cut(take)
    if choice != recorded or sha256(Path(cut["audio_master"])) != sha256(
        table / "deck" / "soundtrack.wav"
    ):
        raise ValueError("the light table and screening do not match")
    files = {
        "World.blend": Path(cut["editable_scene"]),
        "Light table/table.json": table / "table.json",
    }
    for name in read_json(table / "table.json")["files"]:
        if selected.original_video and name == selected.original_video.file:
            continue
        files["Light table/deck/" + name] = table / "deck" / name
    for name in (
        "index.html",
        "preview.mp4",
        "frames.png",
        "poster.png",
        "choice.json",
        "world.json",
        "screening.json",
    ):
        files["Screening/" + name] = take / name
    if "repair" in cut:
        files["Screening/world.json"] = Path(cut["repair"]["revision"])
    for record in selected.models.values():
        if record.mesh:
            files["Screening/" + record.mesh.file] = record.mesh.resolve(take)
    for material in selected.materials.values():
        if material.albedo:
            files["Screening/" + material.albedo.file] = material.albedo.resolve(take)
    with TemporaryDirectory() as temp:
        # Rebuild the local viewer from typed data. Ignore stray HTML on the workstation.
        folder = Path(temp)
        summary = studio._summary(studio._proof_world(selected, d), d)
        report = dict(
            **summary, digest=choice.table_sha256, waveform=studio._soundtrack(selected, folder)
        )
        page = folder / "index.html"
        studio._page(page, report)
        files["Light table/index.html"] = page
        description = _README.format(title=d.title, look=choice.look)
        if selected.original_video:
            description += (
                f"\nRestore the private original at {selected.original_video.file} under both "
                "Light table/deck and Screening before rebuilding or verifying.\n"
            )
        digest = _archive(files, target, description)
    return dict(archive=str(target), sha256=digest, technical_only=True, files=len(files) + 1)
