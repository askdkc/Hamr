"""Prepare a separate, frame-accurate Japanimation exposure take for review."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from astrally.movie import media
from astrally.movie.project import read_json, sha256

from .backends import Data, save
from .encode import picture_sequence
from .shutter import expose


def read_edit(
    path: Path, project: Path, start: int, end: int, *, include_cast: bool = False
) -> Data:
    plan = read_json(path)
    camera_path = project / plan["camera"]
    camera = read_json(camera_path)
    pin = plan["original_video"]
    if pin != camera["original_video"] or sha256(project / pin["file"]) != pin["sha256"]:
        raise ValueError("Original video or camera pin changed")
    if (plan["start"], plan["endExclusive"]) != (start, end) or len(camera["frames"]) < end:
        raise ValueError("Sequence and edit ranges differ")
    cuts = []
    cast = {}
    previous = None
    for frame in range(start, end):
        view = camera["frames"][frame]
        if view["frame"] != frame:
            raise ValueError(f"Camera out of sync at {frame}")
        if frame != start and view["shot"] != previous:
            cuts.append(frame)
        if include_cast and "castByShot" in plan:
            shot = str(view["shot"])
            cast[shot] = plan["castByShot"][shot]
        previous = view["shot"]
    return dict(
        fps=plan["fps"],
        cuts=cuts,
        original_video=pin,
        camera_sha256=sha256(camera_path),
        edit_sha256=sha256(path),
        **({"castByShot": cast} if cast else {}),
    )


def command(args: argparse.Namespace) -> Data:
    paths = sorted(args.frames.glob("frame-*.png"))
    if not paths or not all(re.fullmatch(r"frame-\d{6}\.png", p.name) for p in paths):
        raise ValueError("Expected frame-NNNNNN.png composites")
    start = int(paths[0].stem[6:])
    if any(p.name != f"frame-{i:06d}.png" for i, p in enumerate(paths, start)):
        raise ValueError("Missing frames in sequence")
    end = start + len(paths)
    edit = read_edit(args.edit, args.project, start, end) if args.edit else {}
    fps = edit.get("fps", args.fps)
    if type(fps) is not int or not 24 <= fps <= 120:
        raise ValueError("Use a Japanimation drawing rate of 24–120 fps")
    cuts = tuple(sorted(set(args.cut + edit.get("cuts", []))))
    if args.out.exists() or args.out.is_symlink():
        raise FileExistsError("Use a new take directory")
    with Image.open(paths[0], formats=["PNG"]) as image:
        width, height = image.size
    if width % 2 or height % 2:
        raise ValueError("Expected even dimensions for the review movie")
    if args.audio:
        media._master(args.audio, len(paths), fps)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp).resolve()
        report = expose(
            paths,
            work / "frames",
            (width, height),
            args.shutter,
            start=start,
            cuts=cuts,
            protect=args.protect,
            backend=args.shutter_backend,
        )
        picture = work / "picture.mov"
        picture_sequence(work / "frames", picture, ".png", fps, start)
        video = dict(fps=fps, width=width, height=height)
        if args.audio:
            movie = work / "master.mov"
            playback = media.assemble([picture], args.audio, movie, counts=[len(paths)], **video)
        else:
            movie = picture
            playback = media.inspect_clip(movie, frames=len(paths), **video)
        if args.edit and read_edit(args.edit, args.project, start, end) != edit:
            raise ValueError("Edit changed during exposure")
        report.update(
            edit=edit,
            cuts=list(cuts),
            start=start,
            endExclusive=end,
            playback=playback,
            movie_sha256=sha256(movie),
            review="pending",
        )
        save(work / "report.json", report)
        # Publish the complete take together. Avoid replacing an existing directory.
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("Use a new take directory")
        os.rename(work, args.out)
    return dict(
        movie=str(args.out / movie.name),
        execution=report["execution"],
        report=str(args.out / "report.json"),
        frames=len(paths),
        fps=fps,
        cuts=list(cuts),
        review="pending",
    )
